import io
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import codex_worker as worker
from scripts import telemetry
from tests.test_codex_worker import ANSWER, DONE, answer, stream
from tests.workspace import workspace


def action(number, kind, **kwargs):
    return {
        "type": "item.completed",
        "item": {"id": str(number), "type": "web_search", "action": {"type": kind}, **kwargs},
    }


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.folder = workspace(self)
        self.file = self.folder / telemetry.FILENAME

    def rows(self):
        return [json.loads(line) for line in self.file.read_bytes().splitlines()]

    def test_grouped_search_limits_count_individual_queries(self):
        with (
            telemetry.session("Time-critical air cargo", "EU", "discovery", folder=self.folder),
            telemetry.attempt("discovery"),
        ):
            telemetry.record_search_budget(1)
            grouped = {"type": "search", "queries": ["example one", "example two"]}
            telemetry.record_web_action({"action": grouped}, True)
        with redirect_stdout(io.StringIO()) as out:
            telemetry.report(self.folder)
        self.assertIn("above suggested search budget | 1 of 1", out.getvalue())
        self.assertNotIn("example", self.file.read_text(encoding="utf-8"))

    def test_search_proof_usage_privacy_and_token_coverage(self):
        url = "https://research.example.org/private?secret=1234"
        search = action(1, "search", query="private data", results=[{"url": url}])
        opened = action(2, "open_page", results=[{"url": "https://docs.example.org/private"}])
        opened["item"]["action"]["url"] = url
        find = action(3, "find_in_page")
        failed = action(4, "search", status="failed", results=[{"url": "https://example.net"}])
        unknown = action(5, "other")
        usage = {"input_tokens": 500, "cached_input_tokens": 400, "output_tokens": 60}
        data = stream(
            search,
            search,
            opened,
            find,
            failed,
            unknown,
            answer(json.dumps(ANSWER)),
            DONE | {"usage": usage | {"extra": "private text"}},
        )
        with (
            telemetry.session("Bread wheat", "EU", "adaptive", folder=self.folder, batch_id=7),
            telemetry.attempt("adaptive"),
            patch.object(worker, "_start_codex") as start,
        ):
            start.return_value.returncode = 0
            start.return_value.communicate.return_value = (data, b"private stderr")
            result, count = worker.run_session(
                "private prompt", schema=worker.SCHEMA, stop=threading.Event(), timeout=1
            )
            self.assertEqual((result, count), (ANSWER, 1))
            self.assertEqual(telemetry.observed_urls(), {url})
            telemetry.record_hints(2, 1)
            telemetry.record_result((8, 5, 0), "demand")
        self.assertEqual(telemetry.observed_urls(), set())
        (row,) = self.rows()
        self.assertEqual(row["prompt_chars"], len("private prompt"))
        self.assertEqual(row["usage"], usage)
        self.assertEqual(row["actions"], {"search": 1, "open": 1, "find": 1, "other": 1})
        self.assertEqual(row["domains"], ["docs.example.org", "research.example.org"])
        self.assertEqual(len(row["query_hashes"]), 1)
        self.assertEqual(row["reason"], "demand")
        self.assertEqual(row["scores"], [8, 5, 0])
        self.assertEqual((row["hints_offered"], row["hints_cited"]), (2, 1))
        self.assertGreaterEqual(row["elapsed_ms"], 0)
        raw = self.file.read_text()
        for secret in ("private", "secret", "Solar", "https:", "example.net"):
            self.assertNotIn(secret, raw)

    def test_retries_belong_to_stage_and_are_counted_in_report(self):
        with telemetry.session("Bread wheat", "EU", "staged", folder=self.folder, batch_id=8):
            with self.assertRaises(worker.WorkerError), telemetry.attempt("trend"):
                telemetry.record_web_action({"query": " Hello    WORLD "}, True)
                raise worker.WorkerError("private connection error")
            with telemetry.attempt("trend"):
                telemetry.record_web_action({"query": "hello world"}, True)
                telemetry.record_usage({"input_tokens": 500, "cached_input_tokens": False})
                telemetry.record_result(8)
            with telemetry.attempt("business"):
                telemetry.record_result(4, "private text should not be logged")
        with (
            telemetry.session("Bread wheat", "EU", "single", folder=self.folder),
            telemetry.attempt("single"),
        ):
            telemetry.record_usage({"input_tokens": 900})
        rows = self.rows()
        self.assertEqual([r["attempt"] for r in rows], [1, 2, 1, 1])
        self.assertEqual(rows[0]["outcome"], "connection")
        self.assertNotIn("scores", rows[0])
        self.assertNotIn("private", self.file.read_text())
        with self.file.open("ab") as out:
            out.write(b'{"truncated":')
        output = io.StringIO()
        with redirect_stdout(output):
            telemetry.report(self.folder, batch_id=8)
        for text in (
            "Dispatches 1 | attempts 3 | retries 1",
            "input_tokens 500 (1/3",
            "cached_input_tokens unknown",
            "Repeated queries 1/2",
            "connection 1",
        ):
            self.assertIn(text, output.getvalue())

    def test_thread_isolation_and_concurrent_jsonl_appends(self):
        def run(number):
            with (
                telemetry.session("Bread wheat", "EU", "single", folder=self.folder, batch_id=number),
                telemetry.attempt("single"),
            ):
                url = f"https://example.org/{number}"
                telemetry.record_web_action({"results": [{"url": url}]}, True)
                self.assertEqual(telemetry.observed_urls(), {url})
                telemetry.record_usage({"input_tokens": number})

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run, range(16)))
        rows = self.rows()
        self.assertEqual(len(rows), 16)
        self.assertEqual(len({r["session_id"] for r in rows}), 16)
        self.assertTrue(all(r["usage"]["input_tokens"] == r["batch_id"] for r in rows))

    def test_business_time_includes_earlier_stages_and_retries_and_excludes_skipped(self):
        events = [
            ("a", "adaptive", 100, []),
            ("a", "adaptive", 200, [8, 6, 0]),
            ("b", "identify-trends", 300, [9]),
            ("b", "assess-business-potential", 200, [5]),
            ("c", "adaptive", 100, [4, 0, 0]),
            ("d", "single", 100, [8, 8, 5]),
        ]
        with self.file.open("w", encoding="utf-8") as file:
            for name, stage, duration, scores in events:
                row = {
                    "session_id": name,
                    "stage": stage,
                    "elapsed_ms": duration,
                    "scores": scores,
                    "outcome": "ok" if scores else "search",
                    "attempt": 2 if name == "a" and scores else 1,
                    "usage": {"input_tokens": 25, "cached_input_tokens": 20},
                    "actions": {},
                    "query_hashes": [],
                    "domains": [],
                }
                print(json.dumps(row), file=file)
        with redirect_stdout(io.StringIO()) as out:
            telemetry.report(self.folder)
        self.assertIn("Business 5–6 | 2/3 assessed | 0.8s (80.0%", out.getvalue())
        self.assertIn("uncached input 30", out.getvalue())

    def test_unknown_web_fields_and_inaccessible_output_never_mask_real_result(self):
        with telemetry.attempt("single"):
            telemetry.record_result(8)
        self.assertFalse(self.file.exists())
        self.file.mkdir()
        with telemetry.session("Bread wheat", "EU", "single", folder=self.folder):
            with telemetry.attempt("single"):
                telemetry.record_web_action({"results": [{"url": "https://[bad"}]}, True)
                telemetry.record_usage({"input_tokens": [], "output_tokens": -1})
            with self.assertRaisesRegex(worker.WorkerError, "original"), telemetry.attempt("single"):
                raise worker.WorkerError("original")
