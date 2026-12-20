"""Verify Discovery connector isolation, request shapes and limits without network access."""

import io
import json
import os
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from scripts import source_connectors as c

SCOPE = "Energy and utilities / Electricity networks"
NOTICE = {
    "publication-number": "123-2025",
    "publication-date": "2025-11-20+01:00",
    "notice-title": {"fra": "Réseau", "eng": "Network"},
}
PAPER = {
    "id": "https://openalex.org/W123",
    "title": "A study",
    "publication_date": "2025-10-12",
    "doi": "https://doi.org/10.1000/test",
}


def response(data):
    return io.BytesIO(json.dumps(data).encode())


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, dict.fromkeys(c.SECRET_NAMES, "")))
        self.open = self.enterContext(patch.object(c, "urlopen"))
        self.stop = threading.Event()

    def lookup(self, *names, market="European Union"):
        return c.lookup(SCOPE, market, names, self.stop, as_of="2025-12-01")

    def test_preview_access_and_unavailable_sources(self):
        self.assertTrue(c.configured("ted"))
        self.assertTrue(c.configured("openalex"))
        self.assertFalse(c.configured("youtube"))
        self.assertEqual(len(c.eu_countries("EU")), 27)
        self.assertEqual(c.eu_countries("  Germany  "), ("DE",))
        self.assertEqual(c.eu_countries("fra"), ("FR",))
        self.assertTrue(c.ted_market("Czech Republic"))
        self.assertFalse(c.ted_market("United Kingdom"))
        results = self.lookup("ted", "youtube", market="United Kingdom")
        for result in results.values():
            self.assertEqual(result["status"], "restricted")
            self.assertEqual(result["leads"], [])
        self.assertEqual(self.lookup(), {})
        self.open.assert_not_called()

    def test_ted_public_notice_request_and_canonical_link(self):
        self.open.return_value = response({"notices": [NOTICE]})
        result = self.lookup("ted", "ted", market="DE")["ted"]
        self.assertEqual(result["status"], "found")
        self.assertEqual(
            result["leads"],
            [
                {
                    "url": "https://ted.europa.eu/en/notice/-/detail/123-2025",
                    "title": "Network",
                    "date": "2025-11-20",
                }
            ],
        )
        self.open.assert_called_once()
        request = self.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "https://api.ted.europa.eu/v3/notices/search")
        body = json.loads(request.data)
        self.assertEqual(body["limit"], 3)
        self.assertIn("Electricity networks", body["query"])
        self.assertIn("place-of-performance IN (DEU)", body["query"])
        self.assertIn("publication-date", body["query"])

    def test_openalex_global_anonymous_and_optional_key(self):
        self.open.return_value = response({"results": [PAPER]})
        result = self.lookup("openalex")["openalex"]
        self.assertEqual(result["leads"][0]["url"], PAPER["doi"])
        request = self.open.call_args.args[0]
        self.assertFalse(request.has_header("Authorization"))
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params["search"], ["Electricity networks"])
        self.assertNotIn("institutions.country_code", params["filter"][0])

        before = c.fingerprint()
        os.environ["OPENALEX_API_KEY"] = "mock-secret"
        self.assertEqual(c.fingerprint(), before)
        long_paper = PAPER | {"doi": PAPER["doi"] + "x" * 500, "title": "x" * 800}
        self.open.return_value = response({"results": [long_paper] * 8})
        result = self.lookup("openalex", market="France")["openalex"]
        self.assertEqual(len(result["leads"]), 3)
        self.assertEqual(result["leads"][0]["url"], PAPER["id"])
        self.assertLessEqual(len(result["leads"][0]["title"]), 180)
        request = self.open.call_args.args[0]
        self.assertNotIn(
            "institutions.country_code", parse_qs(urlsplit(request.full_url).query)["filter"][0]
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer mock-secret")
        self.assertNotIn("Authorization", request.headers)
        self.assertNotIn("mock-secret", request.full_url + str(result))

    def test_youtube_returns_only_public_video_links(self):
        os.environ["YOUTUBE_API_KEY"] = "mock-secret"
        self.open.return_value = response(
            {"items": [{"id": {"videoId": "./?unsafe"}}, {"id": {"videoId": "12345678-_9"}}]}
        )
        result = self.lookup("youtube", market="France")["youtube"]
        self.assertEqual(result["leads"], [{"url": "https://www.youtube.com/watch?v=12345678-_9"}])
        request = self.open.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"), "mock-secret")
        self.assertNotIn("mock-secret", request.full_url + str(result))
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params["regionCode"], ["FR"])
        self.assertEqual(params["fields"], ["items(id/videoId)"])

    def test_no_hits_are_distinct_from_failures_and_never_leak_secrets(self):
        os.environ["OPENALEX_API_KEY"] = "mock-secret"
        self.open.side_effect = [
            response({"results": []}),
            HTTPError("https://example.org", 429, "mock-secret", {}, None),
            TimeoutError("mock-secret"),
            response({"results": [PAPER | {"title": "mock-secret"}]}),
            response({"results": [PAPER | {"id": "bad", "doi": "file:///test"}]}),
            response({"results": "bad"}),
            io.BytesIO(b"{" + b"x" * 512_001),
        ]
        for status in ("empty", "restricted", *["unavailable"] * 5):
            result = self.lookup("openalex")["openalex"]
            self.assertEqual(result["status"], status)
            self.assertEqual(result["leads"], [])
            self.assertNotIn("mock-secret", str(result))

    def test_parallel_deadline_preserves_success_and_ignores_late_requests(self):
        barrier = threading.Barrier(2, timeout=1)
        release = threading.Event()

        def delayed(request, timeout):
            barrier.wait()
            if request.host == "api.ted.europa.eu":
                release.wait(timeout=2)
                return response({"notices": [NOTICE]})
            return response({"results": [PAPER]})

        self.open.side_effect = delayed
        try:
            with patch.object(c, "_BUDGET", 0.25):
                start = time.monotonic()
                results = self.lookup("ted", "openalex")
                self.assertLess(time.monotonic() - start, 1)
        finally:
            release.set()
        self.assertEqual(results["openalex"]["status"], "found")
        self.assertEqual(results["ted"]["status"], "unavailable")

    def test_cancel_before_and_during_lookup(self):
        self.stop.set()
        self.assertEqual(self.lookup("ted")["ted"]["status"], "unavailable")
        self.open.assert_not_called()
        self.stop.clear()
        release = threading.Event()

        def cancel(request, timeout):
            self.stop.set()
            release.wait(timeout=2)
            return response({"notices": []})

        self.open.side_effect = cancel
        try:
            start = time.monotonic()
            result = self.lookup("ted")["ted"]
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(result["status"], "unavailable")
        finally:
            release.set()

    def test_rss_and_atom_parse_different_dates_and_link_styles(self):
        rss = b"""<rss><channel>
            <item><title>Electricity grid news</title><link>https://example.org/a</link>
                <pubDate>2025-08-01 11:15:00</pubDate></item>
            <item><title>Networks</title><link>https://example.org/b</link>
                <pubDate>Mon, 25 Aug 2025 09:00:00 GMT</pubDate></item>
            <item><title>Electricity</title><link>https://example.org/c</link>
                <pubDate>2024-01-01</pubDate></item>
            <item><title>Electricity</title><link>https://example.org/d</link>
                <pubDate>2026-02-01</pubDate></item>
            <item><title>Unrelated</title><link>https://example.org/e</link>
                <pubDate>2025-09-11</pubDate></item></channel></rss>"""
        self.open.return_value = io.BytesIO(rss)
        result = self.lookup("feed:eurostat")["feed:eurostat"]
        self.assertEqual([x["date"] for x in result["leads"]], ["2025-08-25", "2025-08-01"])
        self.assertEqual(self.open.call_args.args[0].host, "ec.europa.eu")
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <title>Electricity</title><link rel="self" href="https://example.org/feed"/>
          <link rel="alternate" href="https://example.org/doc"/>
          <updated>2025-11-03T00:00:00Z</updated></entry></feed>"""
        self.open.return_value = io.BytesIO(atom)
        result = self.lookup("feed:eurlex")["feed:eurlex"]
        self.assertEqual(result["leads"][0]["url"], "https://example.org/doc")

    def test_invalid_feeds_are_not_recorded_as_success(self):
        for xml in (
            b"<html/>",
            b"<feed>",
            b'<!DOCTYPE foo [<!ENTITY x "test">]><rss/>',
            (
                b'<feed><entry><link href="file:///unsafe"/><title>Electricity</title>'
                b"<updated>2025-07-14</updated></entry></feed>"
            ),
        ):
            self.open.return_value = io.BytesIO(xml)
            result = self.lookup("feed:eurlex")["feed:eurlex"]
            self.assertEqual(result["status"], "unavailable")
            self.assertFalse(result["leads"])
        self.assertEqual(
            self.lookup("feed:eurostat", market="Kenya")["feed:eurostat"]["status"], "restricted"
        )
        with self.assertRaises(ValueError):
            self.lookup("feed:https://example.org")

    def test_lookback_and_regulatory_connector(self):
        self.open.return_value = response(
            {
                "results": [
                    {
                        "html_url": "https://www.federalregister.gov/doc/123",
                        "publication_date": "2025-11-30",
                        "title": "Rule",
                    }
                ]
            }
        )
        result = c.lookup(
            SCOPE, "US", ["federal_register"], self.stop, lookback_days=10, as_of="2025-12-01"
        )["federal_register"]
        self.assertEqual(result["status"], "found")
        request = self.open.call_args.args[0]
        self.assertEqual(request.host, "www.federalregister.gov")
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params["conditions[publication_date][gte]"], ["2025-11-21"])
        self.assertEqual(params["conditions[publication_date][lte]"], ["2025-12-01"])
        self.assertEqual(self.lookup("federal_register")["federal_register"]["status"], "restricted")
