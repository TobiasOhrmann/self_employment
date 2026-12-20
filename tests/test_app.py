"""Offline Streamlit and coordinator checks with research disabled."""

import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.runs import DiscoveryRunner, history, snapshot
from scripts import discovery_screen, discovery_store, storage
from tests.workspace import workspace

APP = Path(__file__).resolve().parents[1] / "app/main.py"
SCOPE = "Finance and insurance / Payments and transfers / Money transfers / Mobile money transfers"


def _idle(runner):
    deadline = time.monotonic() + 10
    while runner.current is not None:
        if time.monotonic() > deadline:
            raise AssertionError("The test coordinator did not stop.")
        time.sleep(0.02)


def _empty(db, record, options, *, control, emit):
    number = record["id"]
    for job in discovery_store.jobs(db, number, "discovery"):
        discovery_store.start_job(db, number, "discovery", job["id"])
        discovery_store.finish_job(
            db, number, "discovery", job["id"], {"signals": [], "evidence": [], "coverage": []}
        )
    emit("Empty scan.")


class AppCase(unittest.TestCase):
    def setUp(self):
        self.db = workspace(self) / "screenings.sqlite"
        self.enterContext(patch.object(storage, "DEFAULT_DB", self.db))
        self.runner = DiscoveryRunner(self.db)
        self.enterContext(patch("app.discovery.runner_for", return_value=self.runner))
        self.process = self.enterContext(patch.object(discovery_screen, "process", side_effect=_empty))

    def test_pause_resume_and_cancel(self):
        entered = threading.Event()

        def wait(db, record, options, *, control, emit):
            entered.set()
            control.stop.wait(10)
            emit("Stopped")

        self.process.side_effect = wait
        runner = DiscoveryRunner(self.db)
        number = runner.start(SCOPE, market="Kenya", budget=2)
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(runner.current, number)
            self.assertGreaterEqual(runner.active_seconds(number), 0)
            self.assertIsNone(runner.active_seconds(number + 1))
            self.assertIn(number, history(self.db))
            for active in (runner, DiscoveryRunner(self.db)):
                with self.assertRaises(RuntimeError):
                    active.start(SCOPE, market="Kenya", budget=2)
        finally:
            runner.pause(number)
            _idle(runner)
        self.assertIn("Stopped", snapshot(self.db, number).log)
        self.assertIsNone(runner.active_seconds(number))
        other = DiscoveryRunner(self.db)
        entered.clear()
        other.resume(number)
        self.assertTrue(entered.wait(5))
        other.cancel(number)
        _idle(other)
        self.assertTrue(snapshot(self.db, number).data["run"]["cancelled"])
        with self.assertRaisesRegex(ValueError, "cancelled"):
            runner.resume(number)

    def test_failed_scout_can_be_cancelled_after_restart(self):
        def fail(db, record, options, *, control, emit):
            number = record["id"]
            discovery_store.start_job(db, number, "discovery", "structural")
            discovery_store.fail_job(db, number, "discovery", "structural", "Offline test failure")

        self.process.side_effect = fail
        runner = DiscoveryRunner(self.db)
        number = runner.start(SCOPE, market="Kenya", budget=2)
        _idle(runner)
        page = AppTest.from_file(str(APP), default_timeout=15).run()
        self.assertFalse(page.exception)
        self.assertIn("Retry failed", [button.label for button in page.button])
        self.assertTrue(any("Offline test failure" in item.value for item in page.text))
        page.button(key=f"cancel_discovery_{number}").click().run()
        self.assertFalse(page.exception)
        self.assertTrue(snapshot(self.db, number).data["run"]["cancelled"])
        self.assertNotIn("Retry failed", [button.label for button in page.button])

    def test_incompatible_resume_preserves_saved_run(self):
        self.process.side_effect = None
        number = self.runner.start(SCOPE, market="Kenya", budget=2)
        _idle(self.runner)
        original = snapshot(self.db, number)
        with (
            patch.object(discovery_screen, "fingerprint", return_value="new"),
            self.assertRaisesRegex(ValueError, "instructions changed"),
        ):
            self.runner.resume(number)
        self.assertEqual(original, snapshot(self.db, number))
        self.process.assert_called_once()

    def test_discovery_default_optional_filters_and_preview_do_not_start_research(self):
        page = AppTest.from_file(str(APP), default_timeout=15).run()
        self.assertFalse(page.exception)
        self.assertEqual(page.title[0].value, "Discovery")
        self.assertTrue(page.button[0].disabled)
        page.get("segmented_control")[0].set_value(discovery_screen.ALL_INDUSTRIES).run()
        self.assertFalse(page.exception)
        self.assertFalse(page.button[0].disabled)
        self.assertTrue(any(panel.label == "Source plan" for panel in page.expander))
        before = [table.value.to_dict() for table in page.dataframe]
        for kind, choice in (("opportunity", "Early positioning"), ("idea", "Processes and methods")):
            page.selectbox(key=f"filter_discovery_{kind}_Category").select(choice).run()
        self.assertFalse(page.exception)
        self.assertEqual([table.value.to_dict() for table in page.dataframe], before)
        self.assertEqual(
            page.selectbox(key="filter_discovery_opportunity_Category").value, "Early positioning"
        )
        page.text_input(key="filter_discovery_market").set_value("  ").run()
        self.assertTrue(page.button[0].disabled)
        self.assertFalse(self.db.exists())
        self.process.assert_not_called()

    def test_niche_controls_saved_settings_empty_run_and_downloads(self):
        page = AppTest.from_file(str(APP), default_timeout=15).run()
        page.get("segmented_control")[0].set_value("Niche").run()
        for level, label in zip(("Section", "Field", "Subfield", "Niche"), SCOPE.split(" / ")):
            page.selectbox(key=f"filter_discovery_{level}").select(label).run()
        page.text_input(key="filter_discovery_market").set_value("Kenya")
        page.number_input(key="filter_discovery_lookback").set_value(90)
        page.number_input(key="filter_discovery_horizon").set_value(18)
        page.number_input(key="filter_discovery_budget").set_value(2)
        page.checkbox(key="filter_discovery_refresh").check().run()
        self.assertFalse(page.exception)
        self.assertFalse(page.button[0].disabled)
        self.assertIn("8 possible offers", " ".join(item.value for item in page.caption))
        self.assertFalse(self.db.exists())
        page.button[0].click().run()
        self.assertFalse(page.exception)
        self.assertIn(1, history(self.db))
        _idle(self.runner)
        page.run()
        self.assertFalse(page.exception)
        self.assertIn("No eligible", " ".join(item.value for item in page.info))
        self.assertEqual(len(page.get("download_button")), 2)
        self.assertIn("Source coverage", [tab.label for tab in page.tabs])
        self.assertIn("Empty scan.", page.code[0].value)
        view = snapshot(self.db, 1)
        run = view.data["run"]
        self.assertEqual(run["scope"], SCOPE)
        self.assertEqual(run["market"], "Kenya")
        self.assertEqual((run["budget"], run["lookback_days"], run["horizon_months"]), (2, 90, 18))
        self.assertTrue(run["refresh"])
        self.assertEqual(run["phase"], "complete")
        self.assertEqual(view.csv, (self.db.parent / "discovery-1.csv").read_bytes())
        payload = json.loads((self.db.parent / "discovery-1.json").read_text(encoding="utf-8"))
        self.assertEqual(view.data, payload)
        times = json.loads((self.db.parent / "discovery-times.jsonl").read_text(encoding="utf-8"))
        self.assertEqual((times["run_id"], times["action"]), (1, "run"))
        page.selectbox(key="filter_discovery_Section").select("Transport and logistics").run()
        self.assertIsNone(page.selectbox(key="filter_discovery_Field").value)
        self.assertTrue(page.button[0].disabled)
        self.process.assert_called_once()
