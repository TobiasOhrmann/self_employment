"""Industry, selected constraints and generated classifications are independent."""

import unittest
from unittest.mock import patch

from scripts import discovery, discovery_screen, filters, ideas, opportunities
from scripts.codex_worker import WorkerError
from tests.research_fixture import MOBILE, OFFER, PATTERN, match


class ResearchFilterTests(unittest.TestCase):
    def test_open_generation_contains_match_but_no_binding_path(self):
        for library, name in ((opportunities, PATTERN), (ideas, OFFER)):
            full = match(library, name)
            self.assertEqual(library.validate_match(full, None, required=True), full)
            parent = full["path"].rsplit(" / ", 1)[0]
            broader = full | {"path": parent, "proposed_type": "Hypothetical unlisted item"}
            self.assertEqual(library.validate_match(broader, None, required=True), broader)
            with self.assertRaises(WorkerError):
                library.validate_match(broader, full["path"], required=True)
            with self.assertRaises(WorkerError):
                library.validate_match(None, None, required=True)
            answer = filters.options(library, full["path"], "unrelated")
            self.assertEqual(answer["groups"], {parent: [name]})
            all_options = filters.options(library, None, name)
            self.assertIn(parent, all_options["groups"])
            self.assertIn(parent, all_options["suggestions"])

    def test_identical_neutral_inputs_and_late_containment(self):
        plan = discovery_screen.preview_sources(MOBILE, "Kenya")
        snapshot = {
            "run": {
                "scope": MOBILE,
                "market": "Kenya",
                "as_of": "2026-10-10",
                "lookback_days": 365,
                "horizon_months": 36,
                "budget": 2,
                **filters.resolve(),
            },
            "signals": [{"id": "S1", "evidence_ids": [], "opportunities": []}],
            "reused_evidence": [],
            "source_plan": plan,
            "evidence": [],
            "candidates": [],
        }
        selected = snapshot | {"run": snapshot["run"] | filters.resolve(OFFER, PATTERN)}
        with patch("scripts.policy.founder", side_effect=AssertionError):
            for phase in ("discovery", "selection", "consequences"):

                def payload(s, phase=phase):
                    return discovery.context(phase, "structural", ["S1"], s, {})

                self.assertEqual(payload(snapshot), payload(selected))
            terms = discovery.context("opportunities", "", ["S1"], selected, {})
            self.assertEqual(terms["catalogue"]["requested"], opportunities.resolve(PATTERN))
            self.assertNotIn("profile", terms)
            self.assertIn("requirements", terms)

    def test_offer_cannot_change_exact_selection(self):
        data = {"catalogue": {"requested": ideas.resolve(OFFER)}}
        with self.assertRaises(WorkerError):
            discovery._expand(
                "ideas",
                [{"id": "O", "ideas": [{"match": match(ideas, "Freight brokerage")}]}],
                {"O": {}},
                data,
            )
