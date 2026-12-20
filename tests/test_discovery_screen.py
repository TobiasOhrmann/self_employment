import csv
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import discovery_screen as cli
from scripts import discovery_store as store
from scripts import execution, ideas, opportunities, policy, storage
from scripts.codex_worker import WorkerError
from tests.research_fixture import CARGO, MOBILE, OFFER, Research
from tests.workspace import workspace


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.folder = workspace(self)
        self.path = self.folder / "data.sqlite"
        self.db = storage.connect(self.path, create=True)
        self.addCleanup(self.db.close)

    def start(self, scope=CARGO, **kwargs):
        self.number = cli.new_run(self.db, scope, "EU", **kwargs)
        return self.number

    def run_research(self, worker, *, retry=False, control=None, expected=0):
        status = cli.process(
            self.db,
            store.get_run(self.db, self.number),
            execution.RunOptions(retry_failed=retry),
            emit=lambda msg: None,
            worker=worker,
            control=control,
            lookup=lambda *a, **k: {},
            delays=(),
        )
        self.assertEqual(status, expected, store.snapshot(self.db, self.number)["jobs"])
        return store.snapshot(self.db, self.number)

    def test_graph_rank_cache_and_fresh_review(self):
        for i in range(3):
            self.start(refresh=i == 2)
            worker = Research(2)
            data = self.run_research(worker)
            self.assertEqual(data["run"]["phase"], "complete")
            self.assertEqual(bool(data["run"]["reused"]), i == 1)
            self.assertEqual(len(data["candidates"]), 8)
            self.assertEqual(len(data["top"]), 3)
            self.assertTrue(all(c["review"] for c in data["top"]))
            self.assertEqual(data["top"][0]["product"], 8 * 6 * 8)
            self.assertTrue(all(c["b"] == 6 and c["c"] for c in data["candidates"]))
            self.assertTrue(data["sensitivity"])
            self.assertEqual(
                len(list(csv.DictReader(io.StringIO(store.csv_bytes(data).decode("utf-8-sig"))))), 8
            )
            self.assertEqual(len(data["evidence"]), 2)
            self.assertEqual(len([s for s, _, _ in worker.calls if s == "assessment"]), 2)
            self.assertEqual(len([s for s, _, _ in worker.calls if s == "selection"]), 1)
            for phase, payload, live in worker.calls:
                self.assertEqual(live, phase in ("assessment", "discovery"))
                self.assertEqual("profile" in payload, phase in ("ideas", "assessment", "review"))
                self.assertEqual("match_criteria" in payload, phase in ("assessment", "review"))
                if phase in ("discovery", "selection", "consequences"):
                    self.assertNotIn("catalogue", payload)
                    self.assertNotIn("requirements", payload)
                    self.assertNotIn("Record of market", json.dumps(payload))
        files = store.export(self.db, self.number, self.folder)
        self.assertEqual(json.loads(files[1].read_text(encoding="utf-8"))["top"], data["top"])

    def test_exact_type_preserves_unproven_offer_through_review(self):
        self.start(CARGO, budget=2, idea_path=OFFER)
        source = Research()
        assumption = "Assumes a cancelled flight frees capacity for a same-day cargo trip."
        prompts = {}

        def worker(prompt, **kwargs):
            result, searches = source(prompt, **kwargs)
            stage = kwargs["schema"].stem
            if stage in ("ideas", "assessment", "review"):
                prompts[stage] = prompt.split("\nInput\n")[0]
            if stage == "ideas":
                first, second = result["items"]
                offer = first["ideas"][0]
                first["ideas"] = [
                    dict(offer, reason=assumption),
                    dict(offer, offer="Night flights", policy="unresolved", reason="Noise risk unclear"),
                ]
                second["ideas"] = [
                    dict(second["ideas"][0], policy="excluded", reason="Unsustainable fuel use")
                ]
            if stage == "assessment":
                for row in result["items"]:
                    row["business_ids"] = []
                    row["validation"].update(demand="unknown", market_check="No purchase history")
            return result, searches

        data = self.run_research(worker)
        inputs = {stage: payload for stage, payload, _ in source.calls}
        self.assertIn(policy.skill("generate-business-ideas"), prompts["ideas"])
        self.assertNotIn(policy.skill("assess-business-potential"), prompts["ideas"])
        self.assertEqual(inputs["ideas"]["catalogue"]["requested"], ideas.resolve(OFFER))
        self.assertNotIn("catalogue", inputs["assessment"])
        self.assertIsNone(inputs["assessment"]["items"][0]["b"])
        self.assertIsNone(inputs["assessment"]["items"][0]["c"])
        for stage in ("assessment", "review"):
            self.assertIn(policy.skill("assess-business-potential"), prompts[stage])
            (case,) = inputs[stage]["items"]
            self.assertEqual(case["reason"], assumption)
            self.assertEqual(case["idea_match"]["path"], ideas.resolve(OFFER))
            self.assertEqual(case["opportunity_id"], inputs["ideas"]["items"][0]["id"])
            for field, library in (("idea_match", ideas), ("opportunity_match", opportunities)):
                category = case[field]["path"].split(" / ")[0]
                tests = inputs[stage]["match_criteria"][field]
                self.assertEqual(list(tests), [category])
                for key in ("inclusion_test", "boundary"):
                    self.assertEqual(tests[category][key], library.category_info(category)[key])
        self.assertEqual([r["status"] for r in data["candidates"]], ["assessed", "excluded", "excluded"])
        (leader,) = data["top"]
        self.assertEqual(leader["validation"]["demand"], "unknown")
        self.assertEqual(leader["validation"]["action"], "Hold")
        self.assertTrue(leader["review"])

    def test_field_workload_synthetic(self):
        # Simulate the field budget while keeping every worker in the same fixture niche.
        field = CARGO.rsplit(" / ", 2)[0]
        self.start(CARGO, budget=cli.default_budget(field))
        data = self.run_research(Research(12))
        self.assertEqual(len(data["candidates"]), 32)
        self.assertEqual(sum(r["decision"] == "reserve" for r in data["signals"]), 4)

    def test_review_can_replace_a_leader(self):
        self.start()
        source = Research()

        def worker(*a, **kw):
            result, n = source(*a, **kw)
            if kw["schema"].stem == "review" and len(result["items"]) > 1:
                row = result["items"][0]
                candidate = next(c for c in source.calls[-1][1]["items"] if c["id"] == row["id"])
                from tests.research_fixture import assessment

                row["correction"] = dict(
                    assessment(row["id"]),
                    competition_ids=candidate["competition_ids"],
                    business_ids=candidate["business_ids"],
                    c=0,
                )
            return result, n

        data = self.run_research(worker)
        self.assertEqual(len(data["top"]), 3)
        self.assertTrue(all(r["review"] for r in data["candidates"]))
        self.assertEqual(data["candidates"][0]["review"]["original"]["c"], 8)
        self.assertEqual(data["candidates"][0]["product"], 0)

    def test_empty_and_cancelled(self):
        self.start(MOBILE)
        empty = self.run_research(Research(0))
        self.assertEqual(empty["top"], [])
        self.assertEqual(empty["run"]["phase"], "complete")
        self.start(MOBILE)
        control = execution.RunControl()
        control.cancel()
        data = self.run_research(Research(), control=control, expected=130)
        self.assertTrue(data["run"]["cancelled"])
        with self.assertRaisesRegex(ValueError, "cancelled"):
            self.run_research(Research())

    def test_recover_orphan_and_failed_worker(self):
        self.start()
        store.start_job(self.db, self.number, "discovery", "technical")
        worker = Research()

        def fail(*a, **kw):
            if kw["schema"].stem == "assessment":
                raise WorkerError("interrupted")
            return worker(*a, **kw)

        data = self.run_research(fail, expected=1)
        self.assertEqual(data["run"]["phase"], "assessment")
        self.assertFalse(data["top"])
        self.assertEqual(data["jobs"][-1]["status"], "failed")
        retry = Research()
        done = self.run_research(retry, retry=True)
        self.assertEqual([x[0] for x in retry.calls], ["assessment", "review"])
        self.assertTrue(done["top"])

    def test_fingerprints_and_pause(self):
        self.start()
        control = execution.RunControl()
        control.pause()
        self.assertFalse(self.run_research(Research(), control=control, expected=130)["top"])
        old = cli.neutral_hash()
        with patch("scripts.policy.founder", return_value={"changed": True}):
            self.assertEqual(cli.neutral_hash(), old)
            with self.assertRaisesRegex(ValueError, "instructions changed"):
                self.run_research(Research())

    def test_preview_all_levels_is_offline(self):
        path = self.folder / "absent.sqlite"
        with (
            patch("scripts.source_connectors.lookup", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ):
            for i, level in enumerate(cli.LEVELS, 1):
                scope = " / ".join(CARGO.split(" / ")[:i])
                self.assertEqual(cli.default_budget(scope), [10, 8, 5, 2][i - 1])
                self.assertEqual(
                    cli.main(
                        ["run", "--scope", level, "--branch", scope, "--dry-run", "--limit", "2"],
                        db_path=path,
                    ),
                    0,
                )
            self.assertEqual(
                cli.main(["run", "--scope", "all", "--dry-run", "--limit", "2"], db_path=path), 0
            )
        self.assertFalse(path.exists())
