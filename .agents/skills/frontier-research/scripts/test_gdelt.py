import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from collect_news import collect
from gdelt_news import Client, discover, parse_articles
from prepare_review import pending

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
QUERY = {"id": "gdelt-test", "query": '"data center" (campus OR capacity)'}
ARTICLE = {
    "url": "https://example.org/article?utm_medium=feed",
    "title": "Campus update",
    "domain": "example.org",
    "language": "French",
    "sourcecountry": "France",
    "seendate": "20261211T104500Z",
    "socialimage": "https://example.org/excluded.jpg",
}
RSS = b"<rss><channel><item><title>Campus update</title><link>https://example.org/article</link><pubDate>Fri, 11 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"


class Clock:
    now = 0

    def tick(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class GdeltTests(unittest.TestCase):
    def test_response_contract(self):
        self.assertEqual(parse_articles(b'{"articles": []}'), [])
        for raw in (b'<html>blocked</html>', b'{"error":"bad query"}', b'{"articles":[3]}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_articles(raw)

    def test_pacing_and_retry_after(self):
        clock = Clock()
        requests = []

        def fetch(url):
            requests.append(clock.now)
            if len(requests) == 1:
                raise HTTPError(url, 429, "rate limit", {"Retry-After": "22"}, None)
            return b'{"articles":[]}'

        client = Client(fetch, clock=clock.tick, sleep=clock.sleep)
        for _ in range(2):
            client.articles(QUERY["query"], NOW - timedelta(hours=12), NOW, 250)
        self.assertEqual(requests, [0, 22, 28])

    def test_persistent_rate_limit_pauses_other_queries(self):
        for header, expected in [("120", [0]), ("12", [0, 12])]:
            with self.subTest(header=header):
                requests = []
                clock = Clock()

                def fetch(url):
                    requests.append(clock.now)
                    raise HTTPError(url, 429, "rate limit", {"Retry-After": header}, None)

                client = Client(fetch, clock=clock.tick, sleep=clock.sleep)
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, "HTTP 429"):
                        client.articles(QUERY["query"], NOW - timedelta(hours=12), NOW, 250)
                self.assertEqual(requests, expected)

    def test_saturation_splits_and_preserves_partial_results(self):
        class Fixture:
            def __init__(self, recover):
                self.recover = recover

            def articles(self, query, start, end, cap):
                if end - start < timedelta(hours=12) and self.recover:
                    return [ARTICLE] if end == NOW else []
                return [ARTICLE, {**ARTICLE, "url": "https://example.org/other"}]

        rows, success = discover(Fixture(True), QUERY["query"], NOW, None, cap=2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(success["coverage"], "complete")
        self.assertTrue(success["windows"][0]["saturated"])
        self.assertEqual(len(success["windows"]), 3)
        _, partial = discover(Fixture(False), QUERY["query"], NOW, None, cap=2)
        self.assertEqual(partial["coverage"], "partial")
        self.assertIsNone(partial["covered_through"])
        _, gap = discover(Fixture(True), QUERY["query"], NOW, (NOW - timedelta(days=4)).isoformat(), cap=250)
        self.assertEqual(gap["gap_before"], (NOW - timedelta(days=2)).isoformat())

    def test_overlap_dedup_partial_failure_archive_and_review(self):
        clock = Clock()
        calls = []

        def fetch(url):
            if url.startswith("https://example.org"):
                return RSS
            args = parse_qs(urlsplit(url).query)
            calls.append(args)
            if args["query"] == ["Nscale Monarch"]:
                return b"Service temporarily unavailable"
            return json.dumps({"articles": [ARTICLE]}).encode()

        feed = {"id": "publisher", "url": "https://example.org/rss"}
        failed = {"id": "gdelt-other", "query": "Nscale Monarch"}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            client = Client(fetch, clock=clock.tick, sleep=clock.sleep)
            self.assertTrue(collect(root, [feed], fetch, NOW.isoformat(),
                                    queries=[QUERY, failed], gdelt_client=client))
            later = NOW + timedelta(hours=6)
            self.assertTrue(collect(root, [feed], fetch, later.isoformat(),
                                    queries=[QUERY, failed], gdelt_client=client))
            index = json.loads((root / "index.json").read_text())
            self.assertEqual(index["days"], {"2026-12-11": 1})
            self.assertEqual(index["feeds"]["gdelt-other"]["coverage"], "failed")
            self.assertEqual(calls[3]["startdatetime"], calls[1]["startdatetime"])
            self.assertLess(calls[2]["startdatetime"], calls[0]["enddatetime"])
            self.assertEqual(len(list((root / "runs").glob("*.json"))), 2)
            ledger = root / "decisions.json"
            row, = pending(root, ledger, "2026-12-12")
            self.assertEqual([s["kind"] for s in row["sources"]], ["gdelt", "rss"])
            self.assertEqual(row["sources"][0]["language"], "French")
            self.assertEqual(row["published_raw"], "Fri, 11 Dec 2026 10:00:00 GMT")
            self.assertNotIn("socialimage", row)
            ledger.write_text(json.dumps({"decisions": {row["id"]: {"outcome": "duplicate"}}}))
            self.assertEqual(list(pending(root, ledger, "2026-12-12")), [])
