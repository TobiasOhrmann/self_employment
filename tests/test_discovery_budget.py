import io
import time
import unittest
from contextlib import redirect_stdout

from scripts import discovery_budget, discovery_screen, discovery_store, execution, storage
from tests.research_fixture import MOBILE, Research
from tests.workspace import workspace


class BudgetTests(unittest.TestCase):
    def test_parallelism_overlaps_retries_and_pauses(self):
        def attempt(start, seconds):
            return {
                "started": f"2026-01-01T10:00:{start:02}+00:00",
                "elapsed_ms": seconds * 1000,
                "stage": "discovery",
            }

        rows = [attempt(9, 6), attempt(3, 5), attempt(0, 10), {}, attempt(50, 2)]
        self.assertEqual(discovery_budget.active_seconds(rows), {"discovery": 17})

    def test_elapsed_time_and_replay_stay_separate(self):
        folder = workspace(self)
        db = storage.connect(folder / "test.sqlite", create=True)
        self.addCleanup(db.close)
        for warm in (False, True):
            number = discovery_screen.new_run(db, MOBILE, "EU", 2)
            discovery_screen.process(
                db,
                discovery_store.get_run(db, number),
                execution.RunOptions(),
                worker=Research(),
                lookup=lambda *args, **kw: {},
                emit=lambda msg: None,
            )
            discovery_budget.record(folder, number, time.monotonic() - (1 if warm else 20), "run")
        data = discovery_store.snapshot(db, number)
        with redirect_stdout(io.StringIO()) as out:
            discovery_budget.report(data, folder, db)
        self.assertIn("cold n=1", out.getvalue())
        self.assertIn("warm n=1", out.getvalue())
        self.assertIn("insufficient sample", out.getvalue())
        self.assertIn("Worker seconds", out.getvalue())
        self.assertIn("Active seconds per stage", out.getvalue())
