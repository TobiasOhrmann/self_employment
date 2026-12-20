"""Rendering tests use offline, synthetic snapshots and never start research."""

import unittest

from streamlit.testing.v1 import AppTest

from scripts import discovery_screen, discovery_store, execution, ranking, storage
from tests.research_fixture import CARGO, Research
from tests.workspace import workspace


def _snapshot():
    fact = {
        "id": "E1",
        "url": "https://example.org/study",
        "family": "science",
        "geography": "Kenya",
        "fact": "A documented change in usage.",
        "observed": "2006-06-30",
        "published": "2006-07-01",
        "checked": "2006-07-02T00:00:00+00:00",
        "baseline": "Prior quarter",
        "unit": "transactions",
        "event": "Study",
    }
    effect = {
        "id": "C1",
        "effect": "Fewer bank visits.",
        "affected": "Rural households.",
        "mechanism": "Nearby access.",
        "timing": "This year",
        "uncertainty": "Network availability.",
    }
    pattern = {
        "id": "O1",
        "consequence_id": "C1",
        "path": "Access and convenience",
        "proposed_type": "Shorter journeys",
        "reason": "Recipients otherwise lose working time.",
    }
    signal = {
        "id": "S1",
        "title": "Mobile money transfers",
        "observation": "Observed additional transfers.",
        "evidence_ids": ["E1"],
        "origin": {"family": "practitioners", "url": "https://example.org/practitioners"},
        "s": 8,
        "confidence": 6,
        "reach": 8,
        "persistence": 7,
        "magnitude": 8,
        "rationale": "Repeated transaction growth.",
        "decision": "selected",
        "reason": "Strong sustained change.",
        "consequences": [effect],
        "opportunities": [pattern],
    }
    plan = {
        "potential": 8,
        "confidence": 4,
        "attractiveness": 8,
        "demand": "proxy",
        "market_check": "Local alternatives charge a fee.",
        "alternative": "Sell cash collection.",
        "test": "Contact five shops.",
        "decision_rule": "Continue with two commitments.",
        "action": "Test demand",
    }
    offer = {
        "id": "A1",
        "signal_id": "S1",
        "opportunity_id": "O1",
        "consequence_id": "C1",
        "opportunity_match": pattern,
        "idea_match": {
            "path": "Money transfer services",
            "proposed_type": None,
            "reason": "Customers pay per transfer.",
        },
        "payer": "Sender",
        "trigger": "An accepted transfer.",
        "benefit": "Less travel time.",
        "offer": "Transfer to a nearby cash collection point.",
        "status": "assessed",
        "s": 8,
        "b": 6,
        "c": 5,
        "product": 240,
        "business": "volume",
        "business_reason": "Uncertain reachable volume.",
        "competition": "inconclusive",
        "competition_reason": "No local survey available.",
        "review": {"challenge": "Check for bundled fees.", "original": {"b": 7}},
        "validation": plan,
        "business_sources": [fact["url"]],
    }
    candidates = [
        offer,
        dict(offer, id="A2", status="excluded", b=0, product=0, offer="Ineligible offer"),
        dict(offer, id="A3", status="pending", b=None, c=None, product=None, offer="Other option"),
    ]
    return {
        "run": {"id": 1, "phase": "complete", "version": 2, "cancelled": False, "reused": 1},
        "signals": [signal],
        "evidence": [fact],
        "coverage": [],
        "candidates": candidates,
        "top": [offer],
        "sensitivity": ranking.sensitivity(candidates),
    }


class ResultTests(unittest.TestCase):
    def test_complete_research_roundtrip_including_coverage_and_downloads(self):
        path = workspace(self) / "research.sqlite"
        db = storage.connect(path, create=True)
        self.addCleanup(db.close)
        number = discovery_screen.new_run(db, CARGO, "European Union", 2)
        result = discovery_screen.process(
            db,
            discovery_store.get_run(db, number),
            execution.RunOptions(),
            worker=Research(2),
            lookup=lambda *a, **k: {},
            emit=lambda message: None,
            delays=(),
        )
        self.assertEqual(result, 0)
        page = AppTest.from_string(
            "import streamlit as st\n"
            "from app import discovery, runs\n"
            "view = runs.snapshot(st.session_state.path, 1)\n"
            "discovery._results(1, view)"
        )
        page.session_state.path = path
        page.run(timeout=10)
        self.assertFalse(page.exception)
        self.assertEqual(len(page.get("download_button")), 2)
        self.assertEqual(len([s for s in page.subheader if "points" in s.value]), 3)
        tables = [t.value for t in page.dataframe]
        self.assertTrue(any("Product" in frame and len(frame) == 8 for frame in tables))
        self.assertTrue(any("Source family" in frame and len(frame) >= 20 for frame in tables))

    def _render(self, data):
        page = AppTest.from_string(
            "import streamlit as st\n"
            "from app import results\n"
            "for view in (results.leaders, results.signals, results.candidates, results.evidence):\n"
            "    view(st.session_state.data)"
        )
        page.session_state.data = data
        page.run(timeout=10)
        self.assertFalse(page.exception)
        return page

    def test_leader_includes_review_caveats_and_trace_to_observations(self):
        data = _snapshot()
        data["signals"][0]["confidence"] = 4
        data["sensitivity"]["A1"]["unstable"] = True
        page = self._render(data)
        self.assertIn("#1  ·  240 points", [value.value for value in page.subheader])
        warnings = [value.value for value in page.warning]
        self.assertTrue(any("provisional" in value for value in warnings))
        self.assertTrue(any("one point" in value for value in warnings))
        self.assertTrue(any("Confidence 4/10" in value for value in warnings))
        content = [item.value for item in page.text]
        for field in (
            "Fewer bank visits.",
            "Nearby access.",
            "Transfer to a nearby cash collection point.",
            "A documented change in usage.",
            "Access and convenience / Shorter journeys (proposed type)",
            "Check for bundled fees.",
            "Contact five shops.",
        ):
            self.assertIn(field, content)
        self.assertTrue(any("direct sales" in c.value.lower() for c in page.caption))
        self.assertEqual(
            {item.proto.url for item in page.get("link_button")},
            {"https://example.org/study", "https://example.org/practitioners"},
        )
        self.assertEqual(page.dataframe[0].value.iloc[0]["Confidence"], 4)
        self.assertEqual(page.dataframe[1].value["Product"].fillna(-1).tolist(), [240, 0, -1])
        self.assertIn("Last checked", page.dataframe[2].value)
        page.selectbox(key="inspect_offer_1").select("A2").run()
        self.assertFalse(page.exception)

    def test_partial_run_does_not_present_provisional_leaders_as_final(self):
        data = _snapshot()
        data["run"]["phase"] = "assessment"
        page = self._render(data)
        self.assertTrue(any("incomplete" in i.value for i in page.info))
        self.assertFalse(page.subheader)
        self.assertTrue(page.dataframe)

    def test_completed_empty_run(self):
        page = self._render(dict(_snapshot(), top=[], signals=[], candidates=[], evidence=[]))
        self.assertFalse(page.dataframe)
        self.assertTrue(any("No eligible" in i.value for i in page.info))

    def test_legacy_report_includes_skipped_stage_and_original_ranking(self):
        detail = {"finding": "Reported change", "reason": "Sparse data", "sources": []}
        old = {
            "shortlisted": False,
            "scores": {"trend": 8, "business": 5, "competition": 0},
            "details": {"trend": detail, "business": detail, "competition": None},
        }
        row = dict(
            _snapshot()["signals"][0], report=old, place=1, product=None, lens="technical", sources=[]
        )
        page = AppTest.from_string(
            "import streamlit as st\nfrom app import legacy\nlegacy.show(1, st.session_state.data)"
        )
        page.session_state.data = {"signals": [row], "top": [row]}
        page.run()
        self.assertFalse(page.exception)
        self.assertEqual([metric.value for metric in page.metric], ["8 / 10", "5 / 10", "Skipped"])
        self.assertEqual(page.dataframe[0].value["Place"].tolist(), [1])
