"""Collect RSS/Atom metadata, never article bodies, into a separate Git branch."""
import argparse
import hashlib
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

LIMIT = 4 * 1024 * 1024
REGISTRY = Path(__file__).resolve().parents[1] / "references/source_registry.json"

def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    temp.replace(path)

def canonical(url):
    try:
        p = urlsplit(url.strip())
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return None
        q = [(k,v) for k,v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid","gclid","oc")]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", urlencode(sorted(q)), ""))
    except ValueError:
        return None

def parse(raw, feed, now):
    # Reject DTDs/entities before parsing untrusted XML.
    if re.search(br"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
        raise ValueError("DTD/entity declarations prohibited")
    root = ET.fromstring(raw)
    def tag(el): return el.tag.rsplit("}",1)[-1]
    if tag(root) not in ("rss","feed","RDF"):
        raise ValueError("not an RSS/Atom feed")
    for node in root.iter():
        if tag(node) not in ("item","entry"):
            continue
        def get(*names):
            for name in names:
                for child in node:
                    if tag(child) == name and child.text:
                        return child.text.strip()
            return ""
        links = [c for c in node if tag(c) == "link" and c.get("rel","alternate") == "alternate"]
        url = next((canonical(c.get("href") or c.text or "") for c in links
                    if canonical(c.get("href") or c.text or "")), None)
        title = get("title")
        if not url or not title:
            continue
        yield {"id": hashlib.sha256(url.encode()).hexdigest(), "url":url,
               "title":title[:500], "publisher":get("source")[:200] or feed["id"],
               "published_raw":get("pubDate","published","updated","date")[:100] or None,
               "first_seen":now, "feed":feed["id"]}

def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent":"ComputeFrontierNews/1.0 (+https://github.com/bgeier/compute-frontier)"})
    with urllib.request.urlopen(request, timeout=25) as response:
        data = response.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError("feed too large")
    return data

def collect(store, feeds, fetcher=fetch, now=None):
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    day = now[:10]
    index = read(store/"index.json", {"schema":1,"days":{}})
    # Rebuild the exact-URL dedup index from archived metadata; no mutable cursor loss.
    known = set()
    for date in index["days"]:
        known.update(x["id"] for x in read(store/"days"/(date+".json"), []))
    daily = read(store/"days"/(day+".json"), [])
    known.update(x["id"] for x in daily)
    status = {}
    for feed in feeds:
        try:
            entries = list(parse(fetcher(feed["url"]), feed, now))
            new = 0
            for entry in entries:
                if entry["id"] not in known:
                    daily.append(entry)
                    known.add(entry["id"])
                    new += 1
            status[feed["id"]] = {"ok":True,"entries":len(entries),"new":new}
        except Exception as exc:
            status[feed["id"]] = {"ok":False,"error":str(exc)[:250]}
    if daily:
        write(store/"days"/(day+".json"), daily)
        index["days"][day] = len(daily)
    index["last_run"] = now
    index["feeds"] = status
    write(store/"index.json", index)
    # Retain per-run source coverage for review; do not silently lose failed runs.
    write(store/"runs"/(now.replace(":","-")+".json"), status)
    print(json.dumps(status, indent=2))
    return any(x["ok"] for x in status.values())

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", type=Path, required=True)
    ap.add_argument("--registry", type=Path, default=REGISTRY)
    args = ap.parse_args()
    return 0 if collect(args.store, read(args.registry,{})["feeds"]) else 1

if __name__ == "__main__":
    sys.exit(main())
