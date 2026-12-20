import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import economics, policy

BASE = {
    "price_eur": 1400,
    "units": 80,
    "variable_eur": 200,
    "fixed_eur": 16000,
    "downside_units": 50,
}


class EconomicsTests(unittest.TestCase):
    def setUp(self):
        profile = policy.founder()
        profile["financial_goal"]["annual_income_reference_eur"] = 80000
        config = patch.object(policy, "_document", return_value=profile)
        self.document = config.start()
        self.addCleanup(config.stop)

    def test_income_at_benchmark_with_fixed_and_variable_costs(self):
        result = economics.assess(BASE)
        self.assertEqual(result["revenue_eur"], 112000)
        self.assertEqual(result["contribution_eur"], 1200)
        self.assertEqual(result["owner_income_eur"], result["target_eur"])
        self.assertTrue(result["target_met"])
        self.assertEqual(result["minimum_units"], 80)
        self.assertEqual(result["downside_income_eur"], 44000)

    def test_decimal_assumptions_follow_project_target_and_round_up_only_required_units(self):
        inputs = {
            "price_eur": 0.3,
            "variable_eur": 0.2,
            "fixed_eur": 0,
            "units": 3,
            "downside_units": 1.5,
        }
        goal = self.document.return_value["financial_goal"]
        goal["annual_income_reference_eur"] = 0.3
        result = economics.assess(inputs)
        self.assertTrue(result["target_met"])
        self.assertEqual(result["minimum_units"], 3)
        self.assertEqual(result["downside_income_eur"], 0.15)
        below = economics.assess(inputs | {"fixed_eur": 0.01})
        self.assertFalse(below["target_met"])
        self.assertEqual(below["minimum_units"], 4)
        del goal["annual_income_reference_eur"]
        with self.assertRaisesRegex(ValueError, "founder.md"):
            economics.assess(inputs)

    def test_unreachable_income(self):
        for price in (100, 200):
            result = economics.assess(BASE | {"price_eur": price})
            self.assertIsNone(result["minimum_units"])
            self.assertFalse(result["target_met"])
            self.assertLess(result["owner_income_eur"], 0)
            json.dumps(result, allow_nan=False)

    def test_invalid_assumptions(self):
        for inputs in [None, {}, BASE | {"extra": 0}, BASE | {"downside_units": 81}]:
            with self.assertRaises(ValueError):
                economics.assess(inputs)
        for value in (True, "100", None, -1, float("inf"), float("nan"), 1e308):
            with self.subTest(value=value), self.assertRaises(ValueError):
                economics.assess(BASE | {"price_eur": value})

    def test_cli_json_stdin(self):
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(BASE))), redirect_stdout(output):
            economics.main([])
        self.assertEqual(json.loads(output.getvalue()), economics.assess(BASE))

    def test_description_uses_saved_figures_and_distinguishes_revenue_from_income(self):
        estimate = {"assumptions": BASE, **economics.assess(BASE)}
        with patch.object(economics, "_income_target", side_effect=AssertionError):
            text = economics.describe(estimate)
        self.assertIn("annual revenue is €112,000.00", text)
        self.assertIn("owner income is €80,000.00", text)
        self.assertIn("At 50 units, owner income would be €44,000.00", text)
        self.assertIn("requires 80 units", text)
        self.assertIn("unreachable", economics.describe(estimate | {"minimum_units": None}))
        self.assertEqual(economics.describe(None), "")
