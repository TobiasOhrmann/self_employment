import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from scripts import discovery_screen, execution, storage
from scripts import discovery_store as store
from tests.research_fixture import MOBILE
from tests.workspace import workspace


def signal(title):
    return {
        "title": title,
        "observation": "Observed in October 2026",
        "consequence": "A shorter window",
        "affected": "Operators",
        "horizon": "Two years",
        "opportunity": "Avoid losses",
        "uncertainty": "Temporary change",
        "sources": ["https://example.org/observation"],
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = workspace(self)
        self.path = self.folder / "data.sqlite"
        self.db = storage.connect(self.path, create=True)
        self.addCleanup(self.db.close)

    def test_prior_database_and_backup_survive_upgrade(self):
        self.db.executescript("""
        CREATE TABLE batches(id INTEGER PRIMARY KEY);
        INSERT INTO batches(id) VALUES(14);
        CREATE TABLE discovery_runs(id INTEGER PRIMARY KEY, phase TEXT, cancelled INTEGER, created TEXT,
            scope TEXT, market TEXT, budget INTEGER, fingerprint TEXT);
        CREATE TABLE discovery_jobs(sequence INTEGER PRIMARY KEY, run_id INTEGER, phase TEXT, id TEXT,
            status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, error TEXT, result TEXT);
        INSERT INTO discovery_runs VALUES(9,'complete',0,'2026-01-01','Air transport','EU',1,'old');
        """)
        stage = {"finding": "A finding", "reason": "A reason", "sources": []}
        jobs = [
            ("discovery", "structural", [signal("=FORMULA")]),
            ("selection", "selection", [{"id": "S1-1", "decision": "selected", "reason": "Observed"}]),
            (
                "assessment",
                "S1-1",
                {
                    "scores": {"trend": 8, "business": 6, "competition": 0},
                    "details": {"trend": stage, "business": stage, "competition": None},
                },
            ),
        ]
        with self.db:
            for phase, key, result in jobs:
                self.db.execute(
                    """INSERT INTO discovery_jobs(run_id,phase,id,status,result)
                                   VALUES(9,?,?,'completed',?)""",
                    (phase, key, json.dumps(result)),
                )
        before = store.snapshot(self.db, 9)
        self.assertEqual(len(before["top"]), 1)
        self.assertEqual(store.source_history(self.db, MOBILE, "EU"), [])
        self.assertEqual(discovery_screen.new_run(self.db, MOBILE, "EU"), 10)
        after = store.snapshot(self.db, 9)
        self.assertEqual(after["top"], before["top"])
        rows = list(csv.DictReader(io.StringIO(store.csv_bytes(after).decode("utf-8-sig"))))
        self.assertEqual(rows[0]["Title"], "'=FORMULA")
        self.assertEqual(rows[0]["Competition"], "")
        with self.assertRaisesRegex(ValueError, "read-only"):
            discovery_screen.process(self.db, after["run"], execution.RunOptions())
        backups = list(self.folder.glob("*.before-discovery-v2.sqlite"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute("SELECT id FROM batches").fetchone()[0], 14)
            self.assertEqual(backup.execute("SELECT count(*) FROM discovery_runs").fetchone()[0], 1)
        self.assertEqual(store.history(self.db)[0]["version"], 2)
        self.assertEqual(self.db.execute("SELECT id FROM batches").fetchone()[0], 14)
        discovery_screen.new_run(self.db, MOBILE, "EU")
        self.assertEqual(len(list(self.folder.glob("*before*"))), 1)

    def test_lock_and_atomic_advance(self):
        with (
            storage.coordinator_lock(self.path),
            self.assertRaises(RuntimeError),
            storage.coordinator_lock(self.path),
        ):
            self.fail("Lock acquired twice")
        number = discovery_screen.new_run(self.db, MOBILE, "EU")
        self.assertFalse(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='batches'").fetchone())
        for key in ("technical", "behavioral", "structural"):
            store.start_job(self.db, number, "discovery", key)
            if key != "structural":
                store.finish_job(self.db, number, "discovery", key, {"signals": []})
        with patch.object(store, "_next", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            store.finish_job(self.db, number, "discovery", "structural", {"signals": []})
        self.assertEqual(store.jobs(self.db, number, "discovery")[0]["status"], "running")
        store.recover(self.db, number)
        self.assertEqual(store.jobs(self.db, number, "discovery")[0]["status"], "pending")

    def test_equivalent_wording_keeps_distinct_signal_and_opportunity_cases(self):
        offer = {"payer": "A", "offer": "B", "trigger": "C", "benefit": "D", "status": "pending"}
        cases = [
            offer | {"id": key, "opportunity_id": path}
            for key, path in zip("abcd", ("S1-O1", "S2-O1", "S2-O2", "S2-O2"), strict=True)
        ]
        store._equivalent(cases)
        self.assertEqual([r["status"] for r in cases], ["pending"] * 3 + ["excluded"])

    def test_equivalence_uses_strongest_surviving_case_after_review(self):
        def case(key, b, same, demand="proxy"):
            return {
                "id": key,
                "s": 8,
                "b": b,
                "c": 5,
                "status": "assessed",
                "validation": {"demand": demand},
                "review": {"duplicate_of": same},
            }

        for b, demand in [(0, "proxy"), (8, "negative"), (4, "proxy")]:
            rows = {
                r["id"]: r
                for r in (
                    case("a", b, None, demand),
                    case("b", 6, "a"),
                    case("c", 7, "b"),
                )
            }
            store._reviewed_equivalents(rows)
            self.assertEqual([r["id"] for r in store.ranking.ranked(rows.values())], ["c"])
            self.assertIsNone(rows["c"]["review"]["duplicate_of"])
            self.assertEqual(rows["c"]["review"]["reported_duplicate_of"], "b")
            self.assertEqual(rows["b"]["review"]["duplicate_of"], "c")

    def test_duplicate_exclusion_precedes_later_corrections(self):
        a = {"id": "a", "payer": "A", "offer": "B", "trigger": "C", "benefit": "D", "status": "pending"}
        a["opportunity_id"] = "O"
        b = a | {"id": "b"}
        run = {"source_plan": {}, "phase": "complete", "reused_evidence": [], "market_evidence": []}

        def job(phase, payload):
            return {"phase": phase, "result": json.dumps({"items": [payload]})}

        records = [
            job("opportunities", {"id": "S1-1", "opportunities": [{"id": "O"}], "reason": "Selected"}),
            job("ideas", {"id": "O", "ideas": [a, b], "reason": "Suitable"}),
            job("assessment", {"id": "a", "status": "excluded"}),
        ]
        records.insert(
            0,
            {
                "id": "technical",
                "phase": "discovery",
                "status": "completed",
                "result": json.dumps({"signals": [{}]}),
            },
        )
        data = store._project(run, records)
        self.assertEqual([r["status"] for r in data["candidates"]], ["excluded", "excluded"])
