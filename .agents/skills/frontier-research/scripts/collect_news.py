"""Collect metadata into a separate Git branch. Article links are never fetched here."""
import argparse
import hashlib
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit, urlunsplit

import gdelt_headlines
import gdelt_news

LIMIT = 4 * 1024 * 1024
REGISTRY = Path(__file__).resolve().parents[1] / "references/source_registry.json"


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def canonical(url):
    try:
        url = url.strip()
        if any(c.isspace() or c == "\\" or ord(c) < 32 for c in url):
            return None
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username is not None:
            return None
        # Preserve the order and encoding of publisher-specific query parameters.
        tracking = {"fbclid", "gclid", "mc_cid", "mc_eid"}
        if p.hostname == "news.google.com":
            tracking.add("oc")
        query = []
        for param in p.query.split("&") if p.query else []:
            key = unquote_plus(param.partition("=")[0]).lower()
            if key not in tracking and not key.startswith("utm_"):
                query.append(param)
        return urlunsplit((p.scheme, p.netloc.lower(), p.path or "/", "&".join(query), ""))
    except (AttributeError, ValueError):
        return None


def metadata(url, title, publisher, published, source, now):
    url = canonical(url)
    title = title.strip() if isinstance(title, str) else ""
    if not url or not title:
        return None
    return {
        "id": hashlib.sha256(url.encode()).hexdigest(),
        "url": url,
        "title": title[:500],
        "publisher": publisher[:200] if isinstance(publisher, str) and publisher else source["id"],
        "published_raw": published[:100] if isinstance(published, str) and published else None,
        "first_seen": now,
        "feed": source["id"],
        "sources": [source],
    }


class FeedTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("DTD declarations prohibited")


def parse(raw, feed, now):
    root = ET.fromstring(raw, parser=ET.XMLParser(target=FeedTree()))

    def tag(element):
        return element.tag.rsplit("}", 1)[-1]

    if tag(root) not in {"rss", "feed", "RDF"}:
        raise ValueError("expected RSS or Atom")
    for node in root.iter():
        if tag(node) not in {"item", "entry"}:
            continue

        def get(*names):
            for name in names:
                for child in node:
                    if tag(child) == name and child.text:
                        return child.text.strip()
            return ""

        links = [c for c in node if tag(c) == "link" and c.get("rel", "alternate") == "alternate"]
        for link in links:
            row = metadata(link.get("href") or link.text, get("title"), get("source"),
                           get("pubDate", "published", "updated", "date"),
                           {"kind": "rss", "id": feed["id"]}, now)
            if row:
                yield row
                break


def gdelt_metadata(raw, query_id, now):
    # GDELT's seendate is indexing time, stored in source provenance only.
    source = {"kind": "gdelt", "id": query_id}
    for key in ("language", "sourcecountry", "seendate"):
        if isinstance(raw.get(key), str) and raw[key]:
            source[key] = raw[key][:100]
    return metadata(raw.get("url"), raw.get("title"), raw.get("domain"), None, source, now)


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = urlsplit(req.full_url), urlsplit(newurl)
        if (target.scheme, target.netloc) != (original.scheme, original.netloc):
            raise ValueError("feed redirected to a different origin; verify and update registry URL")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ComputeFrontierNews/1.0 (+https://github.com/bgeier/compute-frontier)"})
    with urllib.request.build_opener(SameHostRedirect()).open(request, timeout=15) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("feed exceeds metadata response limit")
    return data


def collect(store, feeds, fetcher=fetch, now=None, *, queries=(), headlines=None, gdelt_client=None):
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    day = now[:10]
    index = read(store / "index.json", {"schema": 1, "days": {}})
    if index["schema"] != 1:
        raise ValueError("unsupported archive schema")
    archive = {}
    by_id = {}
    for path in sorted((store / "days").glob("*.json")):
        archive[path.stem] = read(path, [])
        for row in archive[path.stem]:
            if row["id"] in by_id:
                raise ValueError(f"duplicate archived news ID: {row['id']}")
            by_id[row["id"]] = (path.stem, row)
    if index["days"].keys() - archive.keys():
        raise ValueError("indexed daily archive file is missing")
    changed = set()

    def archive_rows(rows):
        new = 0
        for row in rows:
            location = by_id.get(row["id"])
            if location is None:
                archive.setdefault(day, []).append(row)
                by_id[row["id"]] = (day, row)
                changed.add(day)
                new += 1
                continue
            old_day, old = location
            incoming = row["sources"][0]
            sources = old.get("sources", [{"kind": "rss", "id": old["feed"]}])
            if not any((s["kind"], s["id"]) == (incoming["kind"], incoming["id"]) for s in sources):
                old["sources"] = sources + [incoming]
                changed.add(old_day)
            if not old.get("published_raw") and row["published_raw"]:
                old["published_raw"] = row["published_raw"]
                changed.add(old_day)
        return new

    status = {}
    end = datetime.fromisoformat(now)
    previous = index.get("feeds", {})
    if headlines:
        source_id = headlines["id"]
        rows, health = gdelt_headlines.discover(
            fetcher, end, previous.get(source_id, {}), headlines["title_pattern"],
            lookback_minutes=headlines.get("lookback_minutes", 360),
        )
        entries = []
        for row in rows:
            source = {"kind": "gdelt-headlines", "id": source_id}
            if isinstance(row.get("lang"), str):
                source["language"] = row["lang"][:100]
            if isinstance(row.get("date"), str):
                source["seendate"] = row["date"][:100]
            article_url = canonical(row["url"])
            if article_url:
                entry = metadata(article_url, row["title"], urlsplit(article_url).hostname, None, source, now)
                if entry:
                    entries.append(entry)
        status[source_id] = {"kind": "gdelt-headlines", **health, "matched": len(rows),
                             "entries": len(entries), "new": archive_rows(entries)}
    if queries:
        client = gdelt_client or gdelt_news.Client(fetcher)
        for partition in queries:
            query_id = partition["id"]
            prior_health = previous.get(query_id, {})
            if prior_health.get("query") != partition["query"]:
                prior_health = {}
            prior = prior_health.get("covered_through")
            rows, health = gdelt_news.discover(client, partition["query"], end, prior,
                                               uncovered_since=prior_health.get("uncovered_since"))
            entries = [entry for raw in rows if (entry := gdelt_metadata(raw, query_id, now))]
            status[query_id] = {"kind": "gdelt", "query": partition["query"], **health,
                                "entries": len(entries), "new": archive_rows(entries)}
            if len(entries) < len(rows) or any(w.get("discarded") for w in health["windows"]):
                status[query_id]["coverage"] = "partial"
                status[query_id]["covered_through"] = prior
                status[query_id]["uncovered_since"] = health["windows"][0]["start"]
                status[query_id]["invalid_entries"] = len(rows) - len(entries) + sum(
                    window.get("discarded", 0) for window in health["windows"])

    for feed in feeds:
        if feed.get("fallback") and queries and not headlines and all(
            status[query["id"]]["coverage"] == "complete" for query in queries
        ):
            status[feed["id"]] = {"kind": "rss", "ok": None, "coverage": "standby"}
            continue
        try:
            entries = list(parse(fetcher(feed["url"]), feed, now))
            pattern = feed.get("title_pattern")
            matched = [row for row in entries if not pattern or re.search(pattern, row["title"], re.I)]
            status[feed["id"]] = {"kind": "rss", "ok": True, "entries": len(entries),
                                  "matched": len(matched), "new": archive_rows(matched)}
        except (OSError, ValueError, ET.ParseError) as error:
            status[feed["id"]] = {"kind": "rss", "ok": False, "error": str(error)[:200]}

    for date in sorted(changed):
        write(store / "days" / f"{date}.json", archive[date])
    write(store / "runs" / (now.replace(":", "-") + ".json"), status)
    write(store / "index.json", {
        "schema": 1, "days": {date: len(rows) for date, rows in archive.items()},
        "last_run": now, "feeds": status,
        "attribution": {"GDELT Project": "https://www.gdeltproject.org/"},
    })
    print(json.dumps(status, indent=2))
    return any(item["ok"] for item in status.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", type=Path, required=True)
    ap.add_argument("--registry", type=Path, default=REGISTRY)
    ap.add_argument("--gdelt-doc", action="store_true", help="use DOC queries in place of headline files")
    args = ap.parse_args()
    registry = read(args.registry, {})
    headlines = None if args.gdelt_doc else registry.get("gdelt_headlines")
    queries = [] if headlines else registry.get("gdelt_queries", [])
    feeds = registry["feeds"]
    ids = [source["id"] for source in queries + feeds] + ([headlines["id"]] if headlines else [])
    if not ids or len(ids) != len(set(ids)):
        ap.error("registry source IDs must be present and unique")
    return 0 if collect(args.store, feeds, queries=queries, headlines=headlines) else 1


if __name__ == "__main__":
    raise SystemExit(main())
