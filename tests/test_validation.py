"""A commercial decision can differ from the rank of the hypothesis."""

import unittest

from scripts import validation
from scripts.codex_worker import WorkerError

INFO = {
    "potential": 5,
    "confidence": 5,
    "attractiveness": 5,
    "demand": "proxy",
    "market_check": "Analogous service has buyers.",
    "alternative": "Do the task in-house.",
    "test": "Request intention to buy.",
    "decision_rule": "Continue on two commitments.",
}


class ValidationTests(unittest.TestCase):
    def test_decisions_across_thresholds_and_scored_zero(self):
        for b, c, potential, attractiveness, expected in [
            (1, 0, 3, 10, "Reject"),
            (4, 4, 8, 7, "Hold"),
            (4, 4, 7, 8, "Hold"),
            (4, 4, 8, 8, "Test demand"),
            (5, 4, 5, 5, "Test demand"),
            (5, 0, 5, 5, "Reject"),
            (6, None, 9, 9, "Incomplete"),
            (6, 4, 4, 9, "Hold"),
            (6, 4, 9, 4, "Hold"),
            (7, 0, 10, 10, "Reject"),
            (7, 3, 7, 5, "Validate commercially"),
            (8, 9, 9, 9, "Validate commercially"),
            (9, 6, 9, 9, "Validate commercially"),
            (9, 7, 9, 9, "Assess execution"),
            (10, 0, 10, 10, "Reject"),
        ]:
            with self.subTest(b=b, c=c):
                info = INFO | {
                    "potential": potential,
                    "attractiveness": attractiveness,
                    "demand": "direct",
                }
                validation.check(b, info, ["record"])
                actual = validation.decision(b, c, info, ["record"])
                self.assertEqual(actual["action"], expected)
                self.assertEqual(validation.columns(actual)["Next step"], expected)

    def test_unknown_and_negative_demand_remain_distinct(self):
        info = INFO | {"demand": "unknown"}
        validation.check(6, info, [])
        self.assertEqual(validation.decision(6, 6, info, [])["action"], "Hold")
        self.assertEqual(validation.decision(6, 6, info, ["fact"])["action"], "Test demand")
        info["demand"] = "negative"
        with self.assertRaises(WorkerError):
            validation.check(6, info, [])
        self.assertEqual(validation.decision(6, 6, info, ["fact"])["action"], "Reject")

    def test_missing_plan_is_allowed_only_for_weak_nonexceptional_offers(self):
        info = INFO | {"alternative": None, "test": None, "decision_rule": None}
        validation.check(4, info, ["fact"])
        with self.assertRaises(WorkerError):
            validation.check(4, info | {"potential": 8, "attractiveness": 8}, ["fact"])

    def test_inconsistent_diagnostics(self):
        for b, info in [
            (0, INFO),
            (6, None),
            (6, INFO | {"action": "Assess execution"}),
            (6, INFO | {"attractiveness": True}),
            (6, INFO | {"potential": 11}),
            (6, INFO | {"confidence": -1}),
            (6, INFO | {"demand": "unverified"}),
            (6, INFO | {"market_check": "  "}),
            (6, INFO | {"alternative": None}),
            (6, INFO | {"test": ""}),
            (6, INFO | {"decision_rule": None}),
            (7, INFO | {"demand": "negative"}),
            (9, INFO | {"demand": "proxy"}),
        ]:
            with self.subTest(info=info), self.assertRaises(WorkerError):
                validation.check(b, info, ["record"])
