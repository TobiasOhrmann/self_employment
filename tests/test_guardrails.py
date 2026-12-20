import unittest

from scripts import guardrails
from scripts.codex_worker import WorkerError
from tests.test_economics import BASE


def review(s, b, c):
    label = "direct" if b >= 9 else "credible" if b >= 7 else "payer"
    return {"business": label, "competition": "assessed", "economics": BASE if b >= 7 else None}


class GuardrailTests(unittest.TestCase):
    def test_conflicts_exclusions_and_gaps_are_distinct(self):
        for scores, changes in [
            ((8, 6, 0), {"business": "excluded"}),
            ((8, 6, 0), {"competition": "skipped"}),
            ((8, 6, 0), {"business": "credible"}),
            ((8, 7, 5), {"business": "payer"}),
            ((8, 7, 7), {"competition": "barrier"}),
            ((8, 7, 6), {"competition": "inconclusive"}),
            ((8, 9, 6), {"business": "credible"}),
            ((8, 9, 6), {"competition": ["assessed"]}),
            ((8, 5, None), {}),
            ((1, False, 6), {}),
            ((2, 1, 11), {}),
        ]:
            with self.subTest(scores=scores, changes=changes), self.assertRaises(WorkerError):
                guardrails.check(scores, review(*scores) | changes)
        for scores, changes in [
            ((8, 0, 0), {"business": "excluded"}),
            ((4, 6, 8), {}),
            ((8, 5, 0), {}),
            ((8, 7, 6), {"competition": "barrier"}),
            ((8, 7, 5), {"competition": "inconclusive"}),
        ]:
            with self.subTest(scores=scores):
                guardrails.check(scores, review(*scores) | changes)

    def test_economics_is_an_estimate_and_the_benchmark_is_not_a_cutoff(self):
        for business, assumptions in [
            (7, None),
            (7, BASE | {"price_eur": True}),
            (7, BASE | {"price_eur": 300}),
            (9, BASE | {"downside_units": 80}),
            (9, BASE | {"downside_units": 10}),
        ]:
            scores = (8, business, 5)
            with self.subTest(assumptions=assumptions), self.assertRaises(WorkerError):
                guardrails.check(scores, review(*scores) | {"economics": assumptions})

        scores = (8, 7, 4)
        numbers = guardrails.check(scores, review(*scores) | {"economics": BASE | {"units": 79}})
        self.assertFalse(numbers["target_met"])
        self.assertEqual(numbers["minimum_units"], 80)
