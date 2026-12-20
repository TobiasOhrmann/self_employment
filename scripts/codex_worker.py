"""Run ephemeral research sessions without persisting transcripts or raw output."""

import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import telemetry
from .source_connectors import SECRET_NAMES

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = Path(__file__).with_name("discovery_output.json").resolve()


class WorkerError(Exception):
    def __init__(self, message, *, retryable=True):
        super().__init__(message)
        self.retryable = retryable


class PauseRun(WorkerError):
    def __init__(self, message):
        super().__init__(message, retryable=False)


class MissingSearch(WorkerError):
    """Codex finished the turn without completing a web search."""


def _worker_env():
    return {name: value for name, value in os.environ.items() if name.upper() not in SECRET_NAMES}


def _codex_executable() -> Path:
    """Resolve the project's mise installation even when started directly via uv."""
    try:
        location = subprocess.check_output(
            ["mise", "which", "codex"],
            cwd=ROOT,
            env=_worker_env(),
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise PauseRun(
            "Cannot locate project Codex. Check mise and run 'mise install' in the project."
        ) from None

    binary = Path(location.strip())
    if not binary.is_absolute() or not binary.is_file():
        raise PauseRun("Codex executable not found in the project installation. Run 'mise install'.")
    # A standalone CLI can complete a turn even when it cannot run the web search tool.
    host = "codex-code-mode-host.exe" if sys.platform == "win32" else "codex-code-mode-host"
    if not binary.with_name(host).is_file():
        raise PauseRun(
            f"Missing {host} beside Codex. Run 'mise install --force github:openai/codex' "
            "in the project, then retry."
        )
    return binary


def _start_codex(options):
    # Keep the native process handle so pause and cancel stop Codex itself.
    return subprocess.Popen(
        [str(_codex_executable()), *options],
        cwd=ROOT,
        env=_worker_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _failure(diagnostics):
    # Only return fixed messages. CLI diagnostics may contain sensitive input.
    text = diagnostics.lower().replace("_", " ")
    if any(
        s in text
        for s in (
            "usage limit",
            "quota",
            "out of credits",
            "no remaining credits",
            "billing limit",
        )
    ):
        raise PauseRun("Codex usage limit reached. Resume when capacity is available.")
    if re.search(r"\b(?:http|status|code)[\s:='\"]+401\b", text) or any(
        s in text
        for s in (
            "unauthorized",
            "authentication",
            "not logged in",
            "please log in",
            "codex login",
            "invalid api key",
            "refresh token",
            "token expired",
            "expired token",
            "token has expired",
        )
    ):
        raise PauseRun("Codex authentication failed. Check 'mise exec -- codex login status'.")
    if any(
        s in text
        for s in (
            "unexpected argument",
            "invalid schema",
            "invalid json schema",
            "error loading config",
            "model not found",
            "not supported when using codex",
            "web search is disabled",
        )
    ):
        raise PauseRun("Check the installed Codex CLI, model, and search configuration.")
    if any(s in text for s in ("reconnecting", "connection", "dns error", "sending request")):
        raise WorkerError("Codex connection failed.")
    raise WorkerError("Codex could not finish the stage.")


def _read_schema(schema):
    try:
        return json.loads(schema.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PauseRun("Cannot read the screening output schema.") from exc


def _result(stdout, stderr, returncode, *, schema=SCHEMA, initial_schema=None, live=True):
    seen = set()
    searches = 0
    completed = failed = False
    final = None
    errors = []
    for number, line in enumerate(stdout.splitlines()):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            if returncode:
                continue
            raise WorkerError("Malformed Codex event stream.") from None
        if not isinstance(event, dict):
            raise WorkerError("Invalid Codex event.")
        kind = event.get("type")
        if kind in ("error", "turn.failed"):
            errors.append(str(event))
            failed |= kind == "turn.failed"
        elif kind == "turn.completed":
            completed = True
            telemetry.record_usage(event.get("usage"))
        elif kind == "item.completed":
            item = event.get("item")
            if not isinstance(item, dict):
                raise WorkerError("Invalid Codex item.")
            if item.get("type") in (
                "command_execution",
                "file_change",
                "mcp_tool_call",
                "collab_tool_call",
            ):
                raise WorkerError("Unexpected external tool in a restricted research stage.")
            if item.get("type") == "web_search" and item.get("status", "completed") == "completed":
                # Count a completed search ID once. Older streams may omit IDs.
                item_id = item.get("id")
                search_id = item_id if isinstance(item_id, str) and item_id else number
                if search_id not in seen:
                    seen.add(search_id)
                    action = item.get("action")
                    # Legacy CLI releases omitted action. Opening or finding within
                    # a known page is useful evidence but not a fresh search.
                    is_search = action is None or (
                        isinstance(action, dict) and action.get("type") == "search"
                    )
                    searches += is_search
                    telemetry.record_web_action(item, is_search)
            elif item.get("type") == "agent_message":
                final = item.get("text")

    current_schema = _read_schema(schema)
    if initial_schema is not None and current_schema != initial_schema:
        raise PauseRun("Output schema changed during research. The branch remains pending.")
    if returncode or failed or not completed:
        _failure("\n".join(errors + [stderr.decode("utf-8", errors="replace")]))
    if not live and seen:
        raise WorkerError("Evidence-only session attempted external research.")
    if live and not searches:
        raise MissingSearch("No completed web search in the Codex response.")
    try:
        result = json.loads(final)
    except (ValueError, TypeError):
        raise WorkerError("Codex returned no valid JSON answer.") from None
    expected = current_schema["required"]
    if not isinstance(result, dict) or set(result) != set(expected):
        raise WorkerError("Codex returned unexpected screening fields.")
    return result, searches


def run_stage(prompt: str, *, stop: threading.Event, timeout: float) -> dict:
    result, _ = run_session(prompt, schema=SCHEMA, stop=stop, timeout=timeout)
    return result


def run_session(
    prompt: str, *, schema: Path, stop: threading.Event, timeout: float, live=True
) -> tuple[dict, int]:
    """Run one read-only CLI session. Send the prompt through stdin only once."""
    if stop.is_set():
        raise WorkerError("Stage cancelled.", retryable=False)
    initial_schema = _read_schema(schema)
    telemetry.record_prompt(prompt)
    options = [
        *(["--search"] if live else ["-c", 'web_search="disabled"']),
        "exec",
        "--sandbox",
        "read-only",
        "--no-subagents",
        "--ephemeral",
        "--skip-git-repo-check",
        "--json",
        "--output-schema",
        str(schema),
        "-",
    ]
    payload = prompt.encode("utf-8")
    try:
        proc = _start_codex(options)
    except FileNotFoundError:
        raise PauseRun("Codex CLI not found. Run 'mise install' and resume.") from None
    except PermissionError:
        raise PauseRun("Permission denied starting Codex. Check executable permissions.") from None
    except OSError:
        raise PauseRun("Could not start Codex. Check 'mise exec -- codex --version'.") from None

    deadline = time.monotonic() + timeout
    # On Windows, communicate() can block writing a full stdin pipe before its
    # own timeout starts to take effect. Keep cancellation independent of I/O.
    with proc, ThreadPoolExecutor(max_workers=1) as io:
        try:
            response = io.submit(proc.communicate, payload)
            while True:
                if stop.is_set():
                    raise WorkerError("Stage cancelled.", retryable=False)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WorkerError("Codex stage timed out.")
                try:
                    stdout, stderr = response.result(timeout=min(remaining, 0.25))
                    break
                except TimeoutError:
                    continue
                except OSError:
                    raise WorkerError("Could not communicate with Codex.") from None
        finally:
            if proc.poll() is None:
                proc.kill()
    return _result(
        stdout, stderr, proc.returncode, schema=schema, initial_schema=initial_schema, live=live
    )
