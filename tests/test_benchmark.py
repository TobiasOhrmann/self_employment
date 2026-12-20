import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from scripts import benchmark
from scripts.codex_worker import WorkerError
from tests.workspace import workspace


def selection(s=7, confidence=6):
    return {
        "signals": [
            {
                "observation": "Mobile access rose.",
                "rationale": "Private first pass",
                "ids": ["e1"],
                "score": s,
                "confidence": confidence,
            }
        ]
    }


def offer(c=7):
    return {
        "mechanism": "Local cash collection avoids journeys",
        "offer": "Money transfers",
        "rival": "Loans",
        "founder_reason": "No channel evidence",
        "owner_path": "uncertain",
        "ids": ["e2"],
        "b": 5,
        "c": c,
    }


class HistoricalTests(unittest.TestCase):
    def test_blind_packets_share_dated_evidence_and_hide_outcomes(self):
        cases = benchmark.episodes(2)
        self.assertEqual(len(cases), 3)
        self.assertEqual(len({case["niche"] for case in cases}), 2)
        for case in cases:
            for variant in benchmark.VARIANTS:
                first, _ = benchmark.request(case, variant)
                second, _ = benchmark.request(case, variant, selection())
                for prompt in (first, second):
                    for fact in case["evidence"]:
                        self.assertIn(fact["observation"], prompt)
                    self.assertNotIn("https:", prompt)
                    self.assertNotIn(case["holdout"]["outcome"], prompt)
                self.assertNotIn("financial_goal", first)
                self.assertIn("financial_goal", second)
                self.assertNotIn("Private first pass", second)

    def test_cutoff_protection(self):
        cases = benchmark.episodes(1)
        cases[0]["evidence"][0]["date"] = "2010"
        path = workspace(self) / "malformed.json"
        path.write_text(json.dumps(cases), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "cutoff"):
            benchmark.episodes(1, path)

    def test_paired_model_calls_never_search_and_can_be_regraded(self):
        cases = benchmark.episodes(1)
        worker = Mock(
            side_effect=[
                (selection(), 0),
                ({"offers": [offer(None)]}, 0),
                (selection(), 0),
                ({"offers": [offer(), offer() | {"offer": "Cash services"}]}, 0),
                (selection(4), 0),
                (selection(4), 0),
                ({"offers": []}, 0),
            ]
        )
        outputs = benchmark.run(cases, worker)
        self.assertEqual(worker.call_count, 7)
        self.assertTrue(all(not call.kwargs["live"] for call in worker.call_args_list))
        report = benchmark.compare(cases, outputs)
        self.assertTrue(report["a"]["previous"]["mechanism_terms"])
        self.assertEqual(report["a"]["discovery"]["distinct_offer_labels"], 2)
        self.assertEqual(report["b"]["previous"]["distinct_offer_labels"], 0)
        source = workspace(self) / "responses.json"
        source.write_text(json.dumps(outputs), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as text:
            benchmark.main(["--responses", str(source), "--limit", "1"])
        self.assertEqual(json.loads(text.getvalue()), report)

    def test_bad_evidence_and_missing_or_extra_scores(self):
        case = benchmark.episodes(1)[0]
        answer = selection() | {"offers": [offer() | {"ids": ["later"]}]}
        result = benchmark.grade(case, "discovery", answer)
        self.assertFalse(result["mechanism_terms"])
        self.assertEqual(result["missing_or_unknown_citations"], 1)
        with self.assertRaises(ValueError):
            benchmark.grade(case, "previous", answer)
        with self.assertRaises(ValueError):
            benchmark.grade(case, "discovery", answer | {"offers": [offer(None)]})
        with self.assertRaises(WorkerError):
            benchmark.grade(case, "previous", answer | {"offers": [offer(None), offer(None)]})

    def test_preview_has_no_worker_calls_or_writes_outside_explicit_directory(self):
        folder = workspace(self)
        with redirect_stdout(io.StringIO()), patch.object(benchmark, "run") as worker:
            benchmark.main(["--limit", "2", "--output-dir", str(folder)])
            worker.assert_not_called()
        self.assertEqual([p.name for p in folder.iterdir()], ["packets.json"])
        self.assertNotIn("holdout", (folder / "packets.json").read_text(encoding="utf-8"))
