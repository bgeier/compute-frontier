"""Read GDELT's public, gzip-compressed article indexes for discovery."""
import gzip
import io
import json
import re
import time
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from urllib.error import HTTPError

BASE = "https://data.gdeltproject.org/gdeltv5/weblegacy/ngrams"
INDEX_LIMIT = 16 * 1024 * 1024
MINUTE = timedelta(minutes=1)
# One day of minutes. The time budget still bounds each run; leftover minutes stay queued.
REQUEST_LIMIT = 1440


def matches(raw, pattern):
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        data = stream.read(INDEX_LIMIT + 1)
    if len(data) > INDEX_LIMIT:
        raise ValueError("GDELT headline index exceeds uncompressed limit")
    records, selected = 0, []
    for line in data.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("title"), str) or not isinstance(row.get("url"), str):
            raise ValueError("invalid GDELT headline record")
        records += 1
        if pattern.search(row["title"]):
            selected.append(row)
    return records, selected


def discover(fetch, end, previous, title_pattern, *, lookback_minutes=360, budget_seconds=330):
    """Scan recent minutes and keep a bounded retry queue for failed requests."""
    pattern = re.compile(title_pattern, re.IGNORECASE)
    # GDELT publishes in bursts. Give all minutes in a burst time to appear.
    stop = end.astimezone(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=15)
    horizon = stop - timedelta(hours=48)
    recent = stop - timedelta(minutes=lookback_minutes)
    since = datetime.fromisoformat(previous["next_minute"]) if previous.get("next_minute") else recent
    pending = {datetime.fromisoformat(stamp) for stamp in previous.get("retry_minutes", [])}
    expired = sum(minute < horizon for minute in pending)
    pending = {minute for minute in pending if minute >= horizon}
    minute = max(since, horizon)
    while minute < stop:
        pending.add(minute)
        minute += MINUTE

    # When catching up, scan the latest collection window before older gaps.
    eligible = sorted((minute for minute in pending if minute < stop),
                      key=lambda minute: (minute < recent, minute))
    batch = eligible[:REQUEST_LIMIT]
    rate_limited = Event()
    deadline = time.monotonic() + budget_seconds

    def scan(minute):
        if rate_limited.is_set() or time.monotonic() >= deadline:
            return ("deferred", 0, 0, [])
        stamp = minute.strftime("%Y%m%d%H%M00")
        try:
            raw = fetch(f"{BASE}/{stamp}.toc.json.gz")
            count, selected = matches(raw, pattern)
            return ("published", len(raw), count, selected)
        except HTTPError as error:
            status = error.code
            error.close()
            if status == 429:
                rate_limited.set()
            if status == 404:
                # Unpublished files are normal between GDELT's publishing bursts.
                return ("unpublished", 0, 0, [])
            return (f"HTTP {status}", 0, 0, [])
        except (OSError, ValueError, EOFError, zlib.error) as error:
            return (type(error).__name__, 0, 0, [])

    outcomes, rows = Counter(), []
    downloaded = documents = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for minute, (outcome, size, count, found) in zip(batch, pool.map(scan, batch)):
            outcomes[outcome] += 1
            downloaded += size
            documents += count
            rows.extend(found)
            if outcome in {"published", "unpublished"}:
                pending.remove(minute)

    worked = outcomes["published"] > 0
    coverage = "available" if worked else "empty" if batch and all(
        kind == "unpublished" for kind in outcomes
    ) else "failed" if batch else "standby"
    if worked and (pending or expired or since < horizon):
        coverage = "partial"

    return rows, {
        "ok": worked,
        "coverage": coverage,
        "requested": len(batch) - outcomes["deferred"],
        "outcomes": dict(outcomes),
        "documents": documents,
        "downloaded_bytes": downloaded,
        "next_minute": max(since, stop).isoformat(),
        "retry_minutes": [minute.isoformat() for minute in sorted(pending)],
        "expired_retry_minutes": expired,
        **({"gap_before": horizon.isoformat()} if since < horizon else {}),
    }
