"""SQLite evidence checks use a frozen clock and public placeholders only."""

import sqlite3
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from scripts import evidence
from scripts.signal_sources import ALL_INDUSTRIES

FIELD = "Finance and insurance / Payments and transfers"
NICHE = FIELD + " / Money transfers / Mobile money transfers"
RUN = {
    "scope": NICHE,
    "market": "Kenya",
    "as_of": "2026-03-16",
    "lookback_days": 365,
    "refresh": False,
    "neutral_hash": "rules",
    "id": 8,
}
CHECKED = datetime(2026, 3, 16, 10, tzinfo=UTC)
FACT = {
    "id": "local-1",
    "url": "https://example.org/report#page=42",
    "family": "prices",
    "published": "2026-03-01",
    "observed": "2026-02-28",
    "geography": "Kenya",
    "fact": "Mobile money transfers cost 8.",
    "baseline": "10 in January",
    "unit": "KES",
    "event": "New tariff",
}


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.clock = self.enterContext(patch.object(evidence, "_now", return_value=CHECKED))
        self.enterContext(patch.dict("os.environ", {"OPENALEX_API_KEY": "very-secret-placeholder"}))
        evidence.setup(self.db)

    def test_validate_stable_ids_and_permitted_public_urls(self):
        normalized = evidence.normalize(FACT, RUN)
        self.assertEqual(normalized, evidence.normalize(FACT | {"id": "another"}, RUN))
        self.assertEqual(set(normalized), set(FACT))
        self.assertNotEqual(normalized["id"], evidence.normalize(FACT | {"unit": "EUR"}, RUN)["id"])
        for url in [
            "",
            None,
            100,
            "ftp://example.org/news",
            "http://127.0.0.1/",
            "https://user@example.com",
            "https://user:p@example.com/",
            "https://ex.org:invalid/",
            "http://[::1]",
            "https://localhost/",
            "https://YOUtuBe.Com./foo",
            "https://www.youtube.com/f",
            "https://youtu.be/watch",
            "https://youtube.googleapis.com",
            "https://old.reddit.com/forum",
            "https://www.tiktok.com/video",
            "https://public.example.org?signature=x",
            "https://public.example.org#access_token=x",
            "https://test.org?q=1&api%5Fkey=foo",
            "https://localhost\\@example.org",
            "https://public.example.org/path with spaces",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                evidence.normalize(FACT | {"url": url}, RUN)
        self.assertTrue(evidence.public_url("https://openalex.org/W123"))
        self.assertTrue(evidence.public_url("https://example.org/doc?q=foo#page=3"))

    def test_observation_schema_and_time_cutoff(self):
        for change in (
            {"payload": "extra"},
            {"event": "  "},
            {"unit": True},
            {"family": "unknown_family"},
            {"fact": "very-secret-placeholder"},
            {"observed": "2026-03-17"},
            {"observed": "2025-02-31"},
            {"published": "2026-03-17"},
            {"published": "20260101"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                evidence.normalize(FACT | change, RUN)

    def test_repeated_setup_is_additive_and_credited_once(self):
        evidence.save(self.db, RUN, [FACT, FACT])
        evidence.setup(self.db)
        (item,) = evidence.reuse(self.db, RUN)
        self.assertEqual(datetime.fromisoformat(item["checked"]), CHECKED)
        self.assertEqual(item["fact"], FACT["fact"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM discovery_text").fetchone()[0], 1)
        self.assertEqual(evidence.reuse(self.db, RUN | {"market": " Kenya "}), [item])
        for overrides in (
            {"refresh": True},
            {"market": "South Africa"},
            {"neutral_hash": "different"},
            {"lookback_days": 2},
            {"as_of": "2026-03-15"},
        ):
            self.assertFalse(evidence.reuse(self.db, RUN | overrides))

    def test_reuse_never_refreshes_a_timestamp(self):
        evidence.save(self.db, RUN, [FACT])
        cached = evidence.reuse(self.db, RUN)
        self.clock.return_value += timedelta(hours=23)
        self.assertEqual(evidence.reuse(self.db, RUN | {"as_of": "2026-03-17"}), cached)
        evidence.save(self.db, RUN, cached)
        self.clock.return_value += timedelta(hours=1)
        self.assertFalse(evidence.reuse(self.db, RUN | {"as_of": "2026-03-17"}))
        evidence.save(self.db, RUN, [FACT])
        evidence.save(self.db, RUN, cached)
        self.assertNotEqual(evidence.reuse(self.db, RUN | {"as_of": "2026-03-17"}), cached)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM discovery_checks").fetchone()[0], 1)

    def test_release_and_source_specific_expiries(self):
        self.assertEqual(
            [evidence.freshness_days(k) for k in ("prices", "procurement", "science", "statistics")],
            [1, 7, 30, 90],
        )
        evidence.save(self.db, RUN, [FACT | {"family": "statistics"}])
        self.clock.return_value += timedelta(hours=4)
        self.assertTrue(evidence.reuse(self.db, RUN))
        for rule in ({"next_release": "2026-03-16T13:00:00Z"}, {"freshness_days": 0.1}):
            with patch.dict(
                evidence.signal_sources._catalogue(), {"publication_schedules": {"example.org": rule}}
            ):
                self.assertFalse(evidence.reuse(self.db, RUN))

    def test_same_market_hierarchy_and_text_relevance(self):
        broader = RUN | {"scope": FIELD}
        evidence.save(self.db, broader, [FACT, FACT | {"fact": "Unrelated metric increased."}])
        self.assertEqual(len(evidence.reuse(self.db, broader)), 2)
        (matched,) = evidence.reuse(self.db, RUN)
        self.assertEqual(matched["fact"], FACT["fact"])
        unrelated = (
            "Transport and logistics / Air transport / Airline operations / Time-critical air cargo"
        )
        self.assertFalse(evidence.reuse(self.db, RUN | {"scope": unrelated}))
        revised = FACT | {"fact": "Mobile money transfers cost 12."}
        evidence.save(self.db, RUN, [revised])
        self.assertEqual(len(evidence.reuse(self.db, broader)), 3)
        self.assertEqual(len(evidence.reuse(self.db, RUN | {"scope": ALL_INDUSTRIES})), 3)
        self.assertEqual(len(evidence.reuse(self.db, RUN)), 2)

    def test_cache_rolls_back_with_the_callers_transaction(self):
        with self.assertRaises(ValueError), self.db:
            evidence.save(self.db, RUN, [FACT, FACT | {"published": "2030-01-01"}])
        self.assertFalse(evidence.reuse(self.db, RUN))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM discovery_text").fetchone()[0], 0)
