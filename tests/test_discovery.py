"""Neutral selection, evidence retention and commercial guardrails."""

import json
import threading
import unittest
from unittest.mock import Mock

from scripts import contracts, discovery
from scripts.codex_worker import WorkerError
from tests.research_fixture import assessment, fact


def rating(key, s, confidence, same=None):
    return {
        "id": key,
        "s": s,
        "confidence": confidence,
        "magnitude": 8,
        "persistence": 2,
        "reach": 5,
        "rationale": "An urgent shortfall in this region.",
        "duplicate_of": same,
    }


class SelectionTests(unittest.TestCase):
    def test_search_budget_uses_scope_and_facts_only(self):
        from tests.research_fixture import CARGO

        data = {"scope": CARGO, "evidence": []}
        cold, _ = discovery.search_budget("discovery", data)
        warm, guidance = discovery.search_budget("discovery", data | {"evidence": [fact()] * 3})
        broad, _ = discovery.search_budget("discovery", data | {"scope": CARGO.split(" / ")[0]})
        self.assertLess(warm, cold)
        self.assertLess(cold, broad)
        self.assertIn("skipped", guidance)
        self.assertEqual(discovery.search_budget("assessment", {"items": [1, 2]})[0], 6)

    def test_temporary_shocks_emerging_results_and_duplicates(self):
        rows = [
            rating("A", 8, 8),
            rating("B", 8, 5),
            rating("C", 8, 6, "A"),
            rating("D", 9, 2),
            rating("E", 10, 1),
            rating("F", 3, 10),
        ]
        chosen = discovery.select(rows, 2)
        self.assertEqual([x["id"] for x in chosen if x["decision"] == "selected"], ["D", "A"])
        self.assertEqual(
            [r["decision"] for r in rows],
            ["selected", "reserve", "duplicate", "selected", "rejected", "rejected"],
        )
        self.assertEqual(discovery.select([rating("A", 8, 5), rating("D", 9, 4)], 1)[0]["id"], "A")
        for refs in (["B", "A"], ["A", None], ["missing", None]):
            with self.assertRaises(WorkerError):
                discovery.select([rating("A", 9, 8, refs[0]), rating("B", 9, 8, refs[1])], 2)

    def test_worker_must_return_only_requested_ids_once(self):
        data = {"items": [{"id": "A"}, {"id": "B"}], "budget": 2, "evidence": []}
        good = rating("A", 7, 8)
        for items in ([good], [good, good], [good, rating("X", 7, 8)], [good, rating("B", True, 8)]):
            with self.assertRaises(WorkerError):
                discovery._validate("selection", {"items": items}, data)

    def test_retries_and_mode_separation(self):
        args = {"items": [{"id": "A"}], "budget": 2, "evidence": []}
        ok = {"items": [rating("A", 8, 8)]}
        worker = Mock(side_effect=[({"items": []}, 0), (ok, 0)])
        data = discovery.research("selection", args, threading.Event(), 60, worker=worker, delays=(0,))
        self.assertEqual(data["items"][0]["s"], 8)
        self.assertFalse(worker.call_args.kwargs["live"])
        self.assertIn("Recheck each ID", worker.call_args.args[0])
        with self.assertRaises(WorkerError):
            discovery.research(
                "selection", args, threading.Event(), 60, worker=Mock(return_value=(ok, 1)), delays=()
            )

    def test_reference_and_date_checks(self):
        data = {
            "evidence": [],
            "as_of": "2026-03-20",
            "lookback_days": 30,
            "families": ["operations"],
            "plan": {"assigned": [], "lookups": {}},
        }
        base = {
            "id": "a",
            "fact": "Older benchmark",
            "published": "2024-01-01",
            "observed": "2024-01-01",
        }
        before = fact() | base
        now = before | {"id": "b", "published": "2026-03-10", "observed": "2026-03-10"}
        change = {
            "origin": {"family": "operations", "url": None},
            "title": "Shortfall",
            "observation": "Decline",
            "affected": "Operators",
            "horizon": "Now",
            "uncertainty": "Transitory",
        }
        for ids, rows in [
            (["a"], [before]),
            (["a"], [before | {"published": "2026-03-19"}]),
            (["c"], [now]),
            ([], [now]),
            (["b"], [now | {"published": "2027-01-01"}]),
        ]:
            with self.assertRaises((ValueError, WorkerError)):
                discovery._validate(
                    "discovery",
                    {"signals": [change | {"evidence_ids": ids}], "coverage": [], "evidence": rows},
                    data,
                )
        result = discovery._validate(
            "discovery",
            {
                "signals": [change | {"evidence_ids": ["a", "b"]}],
                "coverage": [],
                "evidence": [before, now],
            },
            data,
        )
        self.assertEqual(len(result["signals"][0]["evidence_ids"]), 2)

    def test_inconclusive_is_not_missing_research(self):
        candidate = {"id": "A", "s": 8}
        row = assessment("A") | {"competition_ids": []}
        with self.assertRaises(WorkerError):
            discovery._assessment(row, candidate, {"market": "m"}, {"m": fact()})
        row = assessment("A") | {"competition_ids": [], "competition": "inconclusive", "c": 5}
        result = discovery._assessment(row, candidate, {"market": "m"}, {"m": fact()})
        self.assertEqual(result["product"], 240)
        self.assertEqual(result["validation"]["action"], "Test demand")

    def test_strict_contracts(self):
        for name, schema in contracts.SCHEMAS.items():
            obj = json.loads(json.dumps(schema))
            self.assertFalse(obj["additionalProperties"], name)
            self.assertEqual(set(obj["properties"]), set(obj["required"]))
