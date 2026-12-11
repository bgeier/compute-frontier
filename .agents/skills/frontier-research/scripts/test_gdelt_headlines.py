import contextlib
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError

from collect_news import collect
from gdelt_headlines import discover

NOW = datetime(2026, 12, 11, 13, 15, tzinfo=timezone.utc)
CONFIG = {"id": "gdelt-headlines", "title_pattern": r"data cent(?:er|re)|rechenzentrum", "lookback_minutes": 2}
HEADLINE = {"ID": 1, "title": "Rechenzentrum opens", "lang": "de",
            "date": "2026-12-11T12:59:00.000Z", "url": "https://example.net/article?utm_medium=gdelt",
            "img": "https://example.net/photo.jpg"}
RSS = b"""<rss><channel><item><title>Rechenzentrum opens</title>
<link>https://example.net/article</link><pubDate>Fri, 11 Dec 2026 12:30:00 GMT</pubDate>
</item></channel></rss>"""


def index(*rows):
    return gzip.compress("\n".join(json.dumps(row) for row in rows).encode())


def http_error(url, status):
    return HTTPError(url, status, "", {}, io.BytesIO())


class HeadlinesTests(unittest.TestCase):
    def test_sparse_minutes_dedup_rss_and_provenance(self):
        def fetch(url):
            if url.endswith("/rss"):
                return RSS
            if "20261211125800" in url:
                raise http_error(url, 404)
            return index(HEADLINE, {**HEADLINE, "title": "Weather forecast", "url": "https://example.net/weather"})

        feed = {"id": "rss", "url": "https://example.net/rss", "fallback": True}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            for now in (NOW, NOW + timedelta(minutes=1)):
                self.assertTrue(collect(root, [feed], fetch, now.isoformat(), headlines=CONFIG))
            health = json.loads((root / "index.json").read_text())
            self.assertEqual(health["days"], {"2026-12-11": 1})
            self.assertEqual(health["feeds"]["gdelt-headlines"]["new"], 0)
            first_run = json.loads(sorted((root / "runs").glob("*.json"))[0].read_text())
            self.assertEqual(first_run["gdelt-headlines"]["outcomes"], {"published": 1, "unpublished": 1})
            row, = json.loads((root / "days/2026-12-11.json").read_text())
            self.assertNotIn("img", row)
            self.assertEqual(row["published_raw"], "Fri, 11 Dec 2026 12:30:00 GMT")
            self.assertEqual(row["sources"][0], {
                "id": "gdelt-headlines", "kind": "gdelt-headlines", "language": "de", "seendate": HEADLINE["date"]
            })
            self.assertEqual(row["sources"][1], {"id": "rss", "kind": "rss"})

    def test_rate_limited_minutes_are_retried(self):
        calls = []

        def throttled(url):
            calls.append(url)
            raise http_error(url, 429)

        rows, health = discover(throttled, NOW, {}, CONFIG["title_pattern"], lookback_minutes=1)
        self.assertEqual(rows, [])
        self.assertEqual(health["outcomes"], {"HTTP 429": 1})
        self.assertEqual(len(health["retry_minutes"]), 1)
        recovered = []

        def fetch(url):
            recovered.append(url)
            return index(HEADLINE)
        rows, health = discover(fetch, NOW, health, CONFIG["title_pattern"], lookback_minutes=1)
        self.assertEqual(calls, recovered)
        self.assertEqual(rows, [HEADLINE])
        self.assertEqual(health["retry_minutes"], [])

    def test_invalid_index_does_not_block_rss(self):
        def fetch(url):
            return RSS if url.endswith("/rss") else b"not gzip"

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            self.assertTrue(collect(root, [{"id": "rss", "url": "https://example.net/rss"}],
                                    fetch, NOW.isoformat(), headlines=CONFIG))
            health = json.loads((root / "index.json").read_text())["feeds"]
            self.assertEqual(health["gdelt-headlines"]["coverage"], "failed")
            self.assertEqual(len(health["gdelt-headlines"]["retry_minutes"]), 2)
            self.assertEqual(health["rss"]["new"], 1)

    def test_budget_defers_without_network_requests(self):
        def fetch(url):
            self.fail("network request after budget expired")

        _, health = discover(fetch, NOW, {}, CONFIG["title_pattern"], lookback_minutes=2, budget_seconds=0)
        self.assertEqual(health["requested"], 0)
        self.assertEqual(health["outcomes"], {"deferred": 2})
        self.assertEqual(len(health["retry_minutes"]), 2)
