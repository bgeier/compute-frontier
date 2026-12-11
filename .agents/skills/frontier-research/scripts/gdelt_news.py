"""Bounded, rate-limited GDELT DOC 2.0 ArticleList discovery."""
import json
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
from urllib.parse import urlencode

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
MIN_INTERVAL = 6
MAX_BACKOFF = 45
MAX_DEPTH = 2
MAX_RECORDS = 250


def parse_articles(raw):
    payload = json.loads(raw)
    # DOC may return HTTP 200 with an error string or HTML instead of its JSON schema.
    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise ValueError("expected GDELT ArticleList JSON with an articles array")
    rows = payload["articles"]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("invalid GDELT article")
    return rows


def retry_after(value, now):
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(value) - now).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


class Client:
    def __init__(self, fetch, *, sleep=time.sleep, clock=time.monotonic):
        self.fetch = fetch
        self.sleep = sleep
        self.clock = clock
        self.deadline = self.clock() + 285
        self.next_request = 0
        self.blocked = None

    def articles(self, query, start, end, cap):
        params = {
            "query": query, "mode": "artlist", "format": "json", "maxrecords": cap,
            "sort": "datedesc", "startdatetime": start.strftime("%Y%m%d%H%M%S"),
            "enddatetime": end.strftime("%Y%m%d%H%M%S"),
        }
        url = f"{ENDPOINT}?{urlencode(params)}"
        for attempt in range(2):
            if self.blocked:
                raise ValueError(self.blocked)
            now = self.clock()
            wait = max(0, self.next_request - now)
            if now + wait >= self.deadline:
                self.blocked = "GDELT request budget exhausted"
                raise ValueError(self.blocked)
            if wait:
                self.sleep(wait)
            self.next_request = self.clock() + MIN_INTERVAL
            try:
                return parse_articles(self.fetch(url))
            except HTTPError as error:
                if error.code not in {429, 500, 502, 503, 504}:
                    raise
                delay = max(12, retry_after(error.headers.get("Retry-After") if error.headers else None,
                                            datetime.now(timezone.utc)))
                if delay > MAX_BACKOFF or (error.code == 429 and attempt):
                    self.blocked = f"GDELT HTTP {error.code}; remaining requests skipped after rate limit/backoff"
                    raise ValueError(self.blocked) from error
                self.next_request = max(self.next_request, self.clock() + delay)
                if attempt:
                    raise
            except (TimeoutError, OSError):
                if attempt:
                    raise
                self.next_request = max(self.next_request, self.clock() + 12)


def discover(client, query, end, previous, cap=MAX_RECORDS, *, uncovered_since=None):
    """Retain capped results and try smaller windows; expose every unresolved window."""
    previous_end = datetime.fromisoformat(previous) if previous else None
    start = end - timedelta(hours=12)
    if previous_end and previous_end <= end:
        start = min(start, previous_end - timedelta(hours=1))
    if uncovered_since:
        start = min(start, datetime.fromisoformat(uncovered_since))
    earliest = end - timedelta(hours=48)
    gap = start < earliest
    start = max(start, earliest)
    windows = []
    rows_by_url = {}

    def scan(left, right, depth):
        report = {"start": left.isoformat(), "end": right.isoformat()}
        windows.append(report)
        try:
            rows = client.articles(query, left, right, cap)
        except (OSError, ValueError) as error:
            report["error"] = str(error)[:200]
            return False
        for row in rows:
            if isinstance(row.get("url"), str):
                rows_by_url[row["url"]] = row
        discarded = sum(not isinstance(row.get("url"), str) for row in rows)
        if discarded:
            report["discarded"] = discarded
        report["entries"] = len(rows)
        report["saturated"] = len(rows) >= cap
        if not report["saturated"]:
            return True
        if depth >= MAX_DEPTH or right - left < timedelta(hours=1):
            return False
        middle = left + (right - left) // 2
        first = scan(left, middle, depth + 1)
        second = scan(middle, right, depth + 1)
        return first and second

    complete = scan(start, end, 0)
    worked = any("entries" in window for window in windows)
    return list(rows_by_url.values()), {
        "ok": worked,
        "coverage": "complete" if complete and not gap else "partial" if worked else "failed",
        "windows": windows,
        "covered_through": end.isoformat() if complete else previous,
        "uncovered_since": None if complete else start.isoformat(),
        **({"gap_before": earliest.isoformat()} if gap else {}),
    }
