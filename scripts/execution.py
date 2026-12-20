"""Shared worker scheduling. Only the coordinator calls the persistence callbacks."""

import argparse
import sys
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

from scripts.codex_worker import PauseRun, WorkerError

DEFAULT_TIMEOUT = 600


@dataclass(frozen=True)
class RunOptions:
    workers: int = 3
    timeout: int = DEFAULT_TIMEOUT
    retry_failed: bool = False


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return n


class RunControl:
    """Keep pause and cancel signals across all phases of a run."""

    def __init__(self):
        self.paused = threading.Event()
        self.cancelled = threading.Event()
        self.stop = threading.Event()

    def pause(self):
        self.paused.set()
        self.stop.set()

    def cancel(self):
        self.cancelled.set()
        self.stop.set()


def log(emit, message, *, error=False):
    if emit is None:
        print(message, file=sys.stderr if error else sys.stdout, flush=True)
    else:
        emit(message)


def dispatch(keys, workers, *, control, research, start, finish, fail, current, emit, report=None):
    """Run one phase. A normal phase boundary leaves the shared stop event clear."""
    queue = iter(keys)
    active = {}
    finished = 0
    outcome = 0
    stop = control.stop

    def save(future):
        nonlocal outcome, finished
        key = active.pop(future)
        try:
            result = future.result()
            if not current():
                raise PauseRun("Research instructions changed. Unfinished work remains pending.")
        except PauseRun as exc:
            if not stop.is_set():
                log(emit, f"Paused. {exc}", error=True)
                stop.set()
                outcome = 2
            return
        except WorkerError as exc:
            if stop.is_set():
                return
            fail(key, str(exc))
            log(emit, f"Failed {key} | {exc}", error=True)
            outcome = 1
        else:
            finish(key, result)
        finished += 1

    if report:
        report(0)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            while not stop.is_set():
                if not current():
                    log(emit, "Paused. Research instructions changed.", error=True)
                    stop.set()
                    outcome = 2
                    break
                while len(active) < workers and not stop.is_set():
                    key = next(queue, None)
                    if key is None:
                        break
                    start(key)
                    log(emit, f"Starting {key}")
                    if stop.is_set():
                        break
                    active[pool.submit(research, key)] = key
                if not active:
                    break
                done, _ = wait(active, timeout=30, return_when=FIRST_COMPLETED)
                for future in done:
                    save(future)
                if report:
                    report(finished)
        except KeyboardInterrupt:
            control.pause()
        finally:
            if active:
                stop.set()
                for future in list(active):
                    save(future)
    return 130 if control.paused.is_set() or control.cancelled.is_set() else outcome
