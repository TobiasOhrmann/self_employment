"""Local Discovery database, single-writer coordination and safe exports."""

import csv
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "results" / "screenings.sqlite"


@contextmanager
def coordinator_lock(path):
    """Keep the lock across commits. The OS releases it even after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another coordinator is active or the lock is unavailable.") from exc
        yield


def connect(path, *, create=False):
    if not create and not path.is_file():
        raise ValueError("No screenings database. Start Discovery first.")
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _cell(value):
    # Treat external text as text when the CSV is opened in a spreadsheet.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _write_rows(handle, columns, rows):
    writer = csv.writer(handle)
    writer.writerow(columns)
    writer.writerows([_cell(v) for v in values] for values in rows)


def write_csv(path, columns, rows):
    """Replace a spreadsheet-safe CSV only after all rows have been written."""
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False
        ) as handle:
            temp = Path(handle.name)
            _write_rows(handle, columns, rows)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path


def match_values(match):
    return [(match or {}).get(key) for key in ("path", "proposed_type", "reason")]
