import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from scripts import codex_worker as worker
from tests.workspace import workspace

ANSWER = {"signals": [], "coverage": [], "evidence": []}
SEARCH = {"type": "item.completed", "item": {"type": "web_search", "query": "solar"}}
DONE = {"type": "turn.completed"}


def answer(text):
    return {"type": "item.completed", "item": {"type": "agent_message", "text": text}}


def stream(*events):
    return b"\n".join(json.dumps(event).encode() for event in events)


class CodexWorkerTests(unittest.TestCase):
    def test_worker_command_and_utf8_stdin(self):
        binary = worker.ROOT / "mise tools" / "codex.exe"
        with (
            patch.object(worker, "_codex_executable", return_value=binary),
            patch.object(subprocess, "Popen") as start,
        ):
            proc = start.return_value
            proc.returncode = 0
            proc.communicate.return_value = (
                stream(SEARCH, answer("Progress"), answer(json.dumps(ANSWER)), DONE),
                b"",
            )
            prompt = "EU Märkte & spaces"
            result = worker.run_stage(prompt, stop=threading.Event(), timeout=20)
            self.assertEqual(result, ANSWER)
            (command,) = start.call_args.args
            self.assertEqual(command[:3], [str(binary), "--search", "exec"])
            self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
            for flag in ["--ephemeral", "--skip-git-repo-check", "--no-subagents", "--json"]:
                self.assertIn(flag, command)
            self.assertEqual(command[command.index("--output-schema") + 1], str(worker.SCHEMA))
            self.assertEqual(command[-1], "-")
            self.assertNotIn(prompt, command)
            self.assertEqual(start.call_args.kwargs["cwd"], worker.ROOT)
            self.assertFalse(start.call_args.kwargs.get("shell"))
            proc.communicate.assert_called_once_with(prompt.encode())
        schema = json.loads(worker.SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["required"]), set(ANSWER))
        self.assertFalse(schema["additionalProperties"])

    def test_unrelated_file_or_tool_access_invalidates_a_stage(self):
        for kind in ("command_execution", "file_change", "mcp_tool_call", "collab_tool_call"):
            item = {"type": "item.completed", "item": {"type": kind}}
            with self.subTest(kind=kind), self.assertRaisesRegex(worker.WorkerError, "external tool"):
                worker._result(stream(item, answer(json.dumps(ANSWER)), DONE), b"", 0, live=False)

    def test_missing_research(self):
        reply = answer(json.dumps(ANSWER))
        for invalid in [
            stream(reply, DONE),
            stream({**SEARCH, "type": "item.started"}, reply, DONE),
            stream(
                {"type": "item.completed", "item": {"type": "web_search", "status": "failed"}},
                reply,
                DONE,
            ),
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(worker.MissingSearch) as error:
                worker._result(invalid, b"", 0)
            self.assertTrue(error.exception.retryable)

    def test_changed_schema_pauses_instead_of_spending_quota_on_an_incompatible_retry(self):
        schema = workspace(self) / "output.json"
        schema.write_bytes(worker.SCHEMA.read_bytes())

        def finish(_):
            schema.write_bytes(b'{"required":[]}')
            return stream(SEARCH, answer(json.dumps(ANSWER)), DONE), b""

        with patch.object(worker, "_start_codex") as start:
            start.return_value.returncode = 0
            start.return_value.communicate.side_effect = finish
            with self.assertRaisesRegex(worker.PauseRun, "schema changed") as error:
                worker.run_session("input", schema=schema, stop=threading.Event(), timeout=5)
        self.assertFalse(error.exception.retryable)

    def test_only_completed_search_actions_qualify_for_scoring(self):
        def event(action, number):
            item = {"type": "web_search", "id": str(number), "action": {"type": action}}
            return {"type": "item.completed", "item": item}

        other = [event(kind, i) for i, kind in enumerate(("open_page", "find_in_page", "other"))]
        reply = answer(json.dumps(ANSWER))
        with self.assertRaises(worker.MissingSearch):
            worker._result(stream(*other, reply, DONE), b"", 0)
        query = event("search", 4)
        self.assertEqual(worker._result(stream(query, *other, query, reply, DONE), b"", 0), (ANSWER, 1))

    def test_windows_uses_complete_mise_package(self):
        install = workspace(self) / "mise tools"
        install.mkdir()
        (install / "codex-code-mode-host.exe").touch()
        native = install / "codex.exe"
        native.touch()
        with (
            patch.object(sys, "platform", "win32"),
            patch.dict(os.environ, {"YOUTUBE_API_KEY": "secret", "OPENALEX_API_KEY": "secret"}),
            patch.object(subprocess, "check_output", return_value=f"{native}\r\n") as lookup,
            patch.object(subprocess, "Popen") as start,
        ):
            worker._start_codex(["--version"])
        self.assertEqual(lookup.call_args.args[0], ["mise", "which", "codex"])
        self.assertEqual(lookup.call_args.kwargs["cwd"], worker.ROOT)
        self.assertEqual(start.call_args.args[0], [str(native), "--version"])
        for call in (lookup.call_args, start.call_args):
            self.assertNotIn("YOUTUBE_API_KEY", call.kwargs["env"])
            self.assertNotIn("OPENALEX_API_KEY", call.kwargs["env"])
        start.assert_called_once()

    def test_missing_host_pauses_before_spending_quota(self):
        install = workspace(self)
        for platform, name in [("win32", "codex.exe"), ("linux", "codex")]:
            binary = install / name
            binary.touch()
            with (
                self.subTest(platform=platform),
                patch.object(sys, "platform", platform),
                patch.object(subprocess, "check_output", return_value=str(binary)),
                patch.object(subprocess, "Popen") as start,
                self.assertRaisesRegex(worker.PauseRun, "codex-code-mode-host") as paused,
            ):
                worker.run_stage("input", stop=threading.Event(), timeout=5)
            self.assertFalse(paused.exception.retryable)
            start.assert_not_called()

    def test_mise_failure_never_launches_an_unpinned_codex(self):
        for outcome in (
            FileNotFoundError("private details"),
            subprocess.CalledProcessError(1, ["mise"]),
            subprocess.TimeoutExpired("mise", 10),
            "relative-path",
            str(workspace(self)),
        ):
            with (
                self.subTest(outcome=outcome),
                patch.object(subprocess, "check_output", side_effect=[outcome]),
                patch.object(subprocess, "Popen") as start,
                self.assertRaisesRegex(worker.PauseRun, "mise install") as paused,
            ):
                worker.run_stage("input", stop=threading.Event(), timeout=5)
            self.assertNotIn("private details", str(paused.exception))
            self.assertFalse(paused.exception.retryable)
            start.assert_not_called()

    def test_missing_cli_and_permission_denied_pause_without_retry(self):
        for error, message in [(FileNotFoundError, "not found"), (PermissionError, "Permission denied")]:
            with (
                self.subTest(error=error),
                patch.object(worker, "_codex_executable", return_value="fixture"),
                patch.object(subprocess, "Popen", side_effect=error("private details")) as start,
                self.assertRaisesRegex(worker.PauseRun, message) as paused,
            ):
                worker.run_stage("input", stop=threading.Event(), timeout=5)
            self.assertNotIn("private details", str(paused.exception))
            self.assertEqual(start.call_count, 1)

    def test_evidence_mode(self):
        reply = answer(json.dumps(ANSWER))
        self.assertEqual(worker._result(stream(reply, DONE), b"", 0, live=False), (ANSWER, 0))
        with self.assertRaises(worker.WorkerError):
            worker._result(stream(SEARCH, reply, DONE), b"", 0, live=False)

    def test_bad_answers(self):
        for invalid in [
            stream(SEARCH, answer(json.dumps(ANSWER))),
            stream(SEARCH, DONE),
            stream(SEARCH, answer("invalid text"), DONE),
            stream(SEARCH, answer("{}"), DONE),
            stream(SEARCH, answer(json.dumps(dict(ANSWER, extra=5))), DONE),
            b"not-json",
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(worker.WorkerError) as error:
                worker._result(invalid, b"", 0)
            self.assertTrue(error.exception.retryable)

    def test_pause_on_auth_quota_or_unavailable_cli(self):
        for reason in [
            "401 Unauthorized",
            "HTTP 401",
            "usage_limit_reached",
            "insufficient_quota",
            "token expired",
            "Your access token has expired. Please sign out and sign in again.",
            "Your account has no remaining credits",
        ]:
            events = stream({"type": "turn.failed", "error": {"message": reason + " private details"}})
            with self.subTest(reason=reason), self.assertRaises(worker.PauseRun) as error:
                worker._result(events, b"", 1)
            self.assertFalse(error.exception.retryable)
            self.assertNotIn("private details", str(error.exception))
        with self.assertRaises(worker.PauseRun):
            worker._result(b"", b"Please log in to Codex", 1)

    def test_transient_errors_do_not_leak_content(self):
        with self.assertRaises(worker.WorkerError) as error:
            worker._result(b"", b"503 unavailable id=401898 private content", 1)
        self.assertTrue(error.exception.retryable)
        self.assertNotIn("private content", str(error.exception))

    def test_cancellation_prevents_launch(self):
        stop = threading.Event()
        stop.set()
        with patch.object(subprocess, "Popen") as start, self.assertRaises(worker.WorkerError) as error:
            worker.run_stage("input", stop=stop, timeout=5)
        self.assertFalse(error.exception.retryable)
        start.assert_not_called()

    def test_timeout_and_stop_reap_process_with_blocked_stdin(self):
        popen = subprocess.Popen
        for cancel in [False, True]:
            stop = threading.Event()
            started = []

            def dummy_process(command, *, started=started, cancel=cancel, stop=stop, **kwargs):
                proc = popen([sys.executable, "-B", "-c", "import time; time.sleep(5)"], **kwargs)
                started.append(proc)
                if cancel:
                    threading.Timer(0.1, stop.set).start()
                return proc

            with (
                self.subTest(cancel=cancel),
                patch.object(worker, "_codex_executable", return_value=sys.executable),
                patch.object(subprocess, "Popen", dummy_process),
            ):
                before = time.monotonic()
                reason = "cancelled" if cancel else "timed out"
                with self.assertRaisesRegex(worker.WorkerError, reason) as error:
                    worker.run_stage("x" * 1_000_000, stop=stop, timeout=5 if cancel else 0.1)
                self.assertEqual(error.exception.retryable, not cancel)
                self.assertLess(time.monotonic() - before, 3)
                self.assertIsNotNone(started[0].poll())
