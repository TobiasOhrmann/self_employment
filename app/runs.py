"""Run Discovery outside the Streamlit thread, sharing one local coordinator."""

import threading
import time
from concurrent.futures import Future
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from scripts import discovery_budget, discovery_screen, discovery_store, execution, filters, storage


@dataclass(frozen=True)
class Snapshot:
    data: dict
    csv: bytes
    log: str


def _log_path(db_path, number):
    return db_path.parent / f"discovery-{number}.log"


def _append_log(db_path, number, message):
    with _log_path(db_path, number).open("a", encoding="utf-8") as log:
        print(f"{datetime.now():%H:%M:%S}  {message}", file=log)


def _log_tail(path):
    if not path.exists():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 32768))
        lines = stream.read().decode("utf-8", errors="replace").splitlines()
    return "\n".join(reversed(lines[-60:]))


def _history_label(run):
    labels = [f"#{run['id']}", run["scope"].rsplit(" / ", 1)[-1], run["market"]]
    for key in ("opportunity_path", "idea_path"):
        if run.get(key):
            labels.append(run[key].rsplit(" / ", 1)[-1])
    if run.get("version", 1) == 1:
        labels.append("Legacy")
    labels.append(f"{run['created'][:16]} UTC")
    return "  ·  ".join(labels)


def history(db_path):
    if not db_path.is_file():
        return {}
    with closing(storage.connect(db_path)) as db:
        return {r["id"]: _history_label(dict(r)) for r in discovery_store.history(db)}


def snapshot(db_path, number):
    """Use one committed revision for displayed counts, ranking and downloads."""
    with closing(storage.connect(db_path)) as db:
        db.execute("BEGIN")
        data = discovery_store.snapshot(db, number)
    return Snapshot(data, discovery_store.csv_bytes(data), _log_tail(_log_path(db_path, number)))


def _check_resumable(run):
    if run.get("version", 1) != discovery_store.VERSION:
        raise ValueError("This legacy run is read-only. Start a new Discovery run.")
    if run["cancelled"]:
        raise ValueError("This run was cancelled.")
    if run["phase"] == "complete":
        raise ValueError("This run is already complete.")


class DiscoveryRunner:
    """One local coordinator shared across pages and browser sessions."""

    def __init__(self, path: Path):
        self.path = path
        self._guard = threading.RLock()
        self._thread = None
        self._current = None
        self._control = None
        self._started = None

    @property
    def current(self):
        with self._guard:
            if self._thread and self._thread.is_alive():
                return self._current
            return None

    def active_seconds(self, number):
        """Time since this launch or resume, without adding previous saved intervals."""
        with self._guard:
            if self.current == number and self._started is not None:
                return time.monotonic() - self._started
            return None

    def start(self, scope, **options):
        return self._launch(None, scope, options)

    def resume(self, number):
        return self._launch(number, None, {})

    def _launch(self, number, scope, options):
        with self._guard:
            if current := self.current:
                raise RuntimeError(f"Discovery #{current} is already running.")
            # Wait only for lock acquisition and queue creation, never for research.
            ready = Future()
            self._current = None
            self._control = execution.RunControl()
            self._started = time.monotonic()
            self._thread = threading.Thread(
                target=self._work,
                args=(number, scope, options, ready, self._control),
                name="discovery-coordinator",
                daemon=True,
            )
            self._thread.start()
            self._current = ready.result()
            return self._current

    def _work(self, number, scope, options, ready, control):
        started = time.monotonic()
        action = "run" if number is None else "resume"

        def emit(message):
            _append_log(self.path, number, message)

        try:
            with (
                storage.coordinator_lock(self.path),
                closing(storage.connect(self.path, create=number is None)) as db,
            ):
                if number is None:
                    number = discovery_screen.new_run(db, scope, **options)
                record = discovery_store.get_run(db, number)
                _check_resumable(dict(record))
                if action == "resume" and record["fingerprint"] != discovery_screen.fingerprint(
                    **filters.paths(record)
                ):
                    raise ValueError("Research instructions changed. Restore them or start a new run.")
                ready.set_result(number)
                discovery_screen.process(
                    db, record, execution.RunOptions(retry_failed=True), control=control, emit=emit
                )
                try:
                    discovery_store.export(db, number, self.path.parent)
                    discovery_budget.record(self.path.parent, number, started, action)
                finally:
                    # Cancellation can coincide with exporting a paused run.
                    run = discovery_store.get_run(db, number)
                    if (
                        control.cancelled.is_set()
                        and not run["cancelled"]
                        and run["phase"] != "complete"
                    ):
                        self._cancel(db, number)
        except Exception as exc:  # noqa: BLE001 - unblock the caller across the thread boundary
            if not ready.done():
                ready.set_exception(exc)
            else:
                emit(f"Discovery error — {exc}")

    def pause(self, number):
        with self._guard:
            if self.current == number:
                self._control.pause()

    def _cancel(self, db, number):
        discovery_store.cancel_run(db, number)
        discovery_store.export(db, number, self.path.parent)
        _append_log(self.path, number, f"Cancelled discovery {number}.")

    def cancel(self, number):
        with self._guard:
            if self.current == number:
                self._control.cancel()
            else:
                with storage.coordinator_lock(self.path), closing(storage.connect(self.path)) as db:
                    _check_resumable(dict(discovery_store.get_run(db, number)))
                    self._cancel(db, number)
