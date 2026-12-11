"""Validate the curated project and news-decision contracts; no network calls."""
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
import re

STAGES = {"announced","land acquired","rezoning filed","rezoning approved","permits",
          "interconnection requested","under construction","stalled","cancelled"}
OUTCOMES = {"accepted","duplicate","irrelevant","rejected","deferred"}

def valid_url(url):
    if not isinstance(url,str): return False
    try:
        p = urlsplit(url)
        return p.scheme in ("http","https") and bool(p.hostname) and not p.username and not p.password
    except ValueError:
        return False

def require(condition, message):
    if not condition: raise ValueError(message)

def validate(root=Path(".")):
    projects = json.loads((root/"engine/data/planned.json").read_text())["projects"]
    ids = set()
    for p in projects:
        sid = p["id"]
        require(sid.startswith("planned:") and sid not in ids, f"invalid/duplicate ID: {sid}")
        ids.add(sid)
        require(p["stage"] in STAGES, f"{sid}: stage")
        require(-90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180, f"{sid}: coordinates")
        require(bool(p["location_note"] and p["note"]), f"{sid}: location/note")
        mw=p["power_mw"]
        require(mw is None or (type(mw) in (int,float) and mw > 0), f"{sid}: MW")
        require(date.fromisoformat(p["stage_date"]) <= date.fromisoformat(p["as_of"]), f"{sid}: dates")
        require(bool(p["sources"]) and all(s.get("title") and valid_url(s.get("url")) for s in p["sources"]), f"{sid}: sources")
        for u in p["users"]:
            require(bool(u["name"]) and u["confidence"] in ("confident","likely","speculative"), f"{sid}: user")
    ledger=json.loads((root/"engine/data/news_review.json").read_text())
    require(ledger["schema"] == 1, "ledger schema")
    for sid,d in ledger["decisions"].items():
        require(bool(re.fullmatch(r"[0-9a-f]{64}",sid)), "invalid news ID")
        require(d["outcome"] in OUTCOMES and bool(d["reason"].strip()), f"{sid}: outcome/reason")
        reviewed=date.fromisoformat(d["reviewed_on"])
        require(isinstance(d["sources"],list) and all(valid_url(u) for u in d["sources"]), f"{sid}: sources")
        if d["outcome"] == "accepted":
            require(bool(d["sources"]), f"{sid}: accepted without source")
        if d["outcome"] == "deferred":
            require(date.fromisoformat(d["revisit_on"]) >= reviewed, f"{sid}: revisit date")
    json.loads((root/"engine/data/reported_users.json").read_text())
    print(f"Validated {len(projects)} projects and {len(ledger['decisions'])} news decisions")

if __name__ == "__main__":
    validate()
