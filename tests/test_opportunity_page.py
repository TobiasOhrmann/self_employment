"""Offline check of the read-only library page."""

import json
import unittest

from streamlit.testing.v1 import AppTest

from app.opportunities import ROOT


class OpportunityPageTests(unittest.TestCase):
    def test_starting_points(self):
        page = AppTest.from_string("from app.opportunities import show\nshow()").run()
        for query, category in (
            ("early entry", "Early positioning"),
            ("bottleneck", "Bottlenecks and scarce capacity"),
            ("zeitgeist", "Culture, identity and experience"),
        ):
            with self.subTest(query=query):
                page.text_input[0].set_value(query).run()
                self.assertFalse(page.exception)
                self.assertEqual(page.selectbox(key="opportunity_category").value, category)
                self.assertTrue(page.get("link_button"))

    def test_browse_and_find_case_across_categories(self):
        case_file = ROOT / "business_opportunity_cases.json"
        cases = json.loads(case_file.read_text(encoding="utf-8"))["cases"]
        page = AppTest.from_string("from app.opportunities import show\nshow()").run()
        self.assertFalse(page.exception)
        first = page.selectbox(key="opportunity_category").value
        case = next(item for item in cases if item["path"].split(" / ")[0] != first)
        page.text_input[0].set_value(case["name"].swapcase()).run()
        self.assertFalse(page.exception)
        self.assertIn(case["path"], [item.value for item in page.caption])
        details = [item.value for item in page.text]
        for field in ("observation", "hypothesis", "rival"):
            self.assertIn(case[field], details)
        self.assertTrue(page.get("link_button"))
        page.text_input[0].set_value("impossible-query-99831").run()
        self.assertTrue(page.info)
        self.assertFalse(page.exception)

    def test_illustrations_are_searchable_and_separate_from_historical_evidence(self):
        example = "Test equipment limits product release"
        page = AppTest.from_string("from app.opportunities import show\nshow()").run()
        page.text_input[0].set_value(example.swapcase()).run()
        self.assertTrue(page.info)
        page.toggle[0].set_value(True).run()
        self.assertFalse(page.exception)
        self.assertEqual(
            page.selectbox(key="opportunity_category").value, "Bottlenecks and scarce capacity"
        )
        self.assertIn("• One saturated step caps completion", [item.value for item in page.markdown])
        self.assertTrue(any(example in item.value for item in page.caption))
        self.assertFalse(page.get("link_button"))
        page.text_input[0].set_value("").run()
        page.selectbox(key="opportunity_evidence").select("documented").run()
        self.assertFalse(page.exception)
        self.assertFalse(page.toggle)
        self.assertFalse(any("**Illustrations**" in item.value for item in page.caption))
        self.assertTrue(page.get("link_button"))

    def test_outcome_filter_preserves_case_and_path_link(self):
        page = AppTest.from_string("from app.opportunities import show\nshow()").run()
        page.selectbox(key="opportunity_evidence").select("profit").run()
        self.assertFalse(page.exception)
        page.text_input[0].set_value("Dunedin").run()
        self.assertTrue(page.get("link_button"))
        self.assertTrue(any("Profit" in caption.value for caption in page.caption))
        page.selectbox(key="opportunity_evidence").select("setback").run()
        self.assertTrue(page.info)
        page.text_input[0].set_value("Norfolk").run()
        self.assertFalse(page.exception)
        self.assertTrue(page.get("link_button"))
        self.assertTrue(any("Setback" in caption.value for caption in page.caption))
