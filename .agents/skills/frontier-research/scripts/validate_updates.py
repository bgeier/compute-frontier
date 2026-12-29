"""Validate the curated project and news-decision contracts; no network calls."""
import json
from pathlib import Path
import math
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from engine.campus_research import EPOCH_ID, iso_day, load, require, valid_url, validate_sources

STAGES = {"announced","land acquired","rezoning filed","rezoning approved","permits",
          "interconnection requested","under construction","stalled","cancelled"}
OUTCOMES = {"accepted","duplicate","irrelevant","rejected","deferred"}

def validate_no2(path):
    """Verdicts on satellite NO2 alerts. engine/no2.py ignores a file it can't read, which would hide
    every reviewed alert, so mistakes have to show up here."""
    seen = set()
    for r in json.loads(path.read_text())["reviews"]:
        site = r["site"]
        require(isinstance(site, str) and site and site not in seen, f"{site}: invalid/duplicate NO2 review")
        seen.add(site)
        require(r["status"] in ("sustained", "small"), f"{site}: NO2 status")
        require(r["verdict"] in ("campus", "other-source", "unclear"), f"{site}: NO2 verdict")
        require(iso_day(r["onset"]).day in (1, 15), f"{site}: NO2 onset is not the start of a window")
        require(iso_day(r["onset"]) <= iso_day(r["date"]), f"{site}: NO2 review before the alert")
        require(isinstance(r["note"], str) and r["note"].strip(), f"{site}: NO2 note")
        if r["verdict"] != "unclear" or r.get("sources"):
            validate_sources(r["sources"], site)
    return len(seen)

def validate(root=Path(".")):
    projects = json.loads((root/"engine/data/planned.json").read_text())["projects"]
    ids, matched = set(), set()
    for p in projects:
        sid = p["id"]
        require(sid.startswith("planned:") and sid not in ids, f"invalid/duplicate ID: {sid}")
        ids.add(sid)
        if "epoch_id" in p:
            epoch_id = p["epoch_id"]
            require(EPOCH_ID.fullmatch(epoch_id) and epoch_id not in matched, f"{sid}: invalid Epoch match")
            matched.add(epoch_id)
        require(p["stage"] in STAGES, f"{sid}: stage")
        require(-90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180, f"{sid}: coordinates")
        require(bool(p["location_note"] and p["note"]), f"{sid}: location/note")
        mw=p["power_mw"]
        require(mw is None or (type(mw) in (int,float) and math.isfinite(mw) and mw > 0), f"{sid}: MW")
        require(iso_day(p["stage_date"]) <= iso_day(p["as_of"]), f"{sid}: dates")
        validate_sources(p["sources"], sid)
        for u in p["users"]:
            require(bool(u["name"]) and u["confidence"] in ("confident","likely","speculative"), f"{sid}: user")
    ledger=json.loads((root/"engine/data/news_review.json").read_text())
    require(ledger["schema"] == 1, "ledger schema")
    for sid,d in ledger["decisions"].items():
        require(bool(re.fullmatch(r"[0-9a-f]{64}",sid)), "invalid news ID")
        require(d["outcome"] in OUTCOMES and bool(d["reason"].strip()), f"{sid}: outcome/reason")
        reviewed=iso_day(d["reviewed_on"])
        require(isinstance(d["sources"],list) and all(valid_url(u) for u in d["sources"]), f"{sid}: sources")
        if d["outcome"] == "accepted":
            require(bool(d["sources"]), f"{sid}: accepted without source")
        if d["outcome"] == "deferred":
            require(iso_day(d["revisit_on"]) >= reviewed, f"{sid}: revisit date")
    reported = json.loads((root/"engine/data/reported_users.json").read_text())["sites"]
    for site_id, entries in reported.items():
        require(EPOCH_ID.fullmatch(site_id) and isinstance(entries, list), f"{site_id}: reported users")
        for entry in entries:
            require(entry.get("company") and entry.get("role") == "user"
                    and entry.get("evidence") in {"confirmed", "reported", "speculative"},
                    f"{site_id}: invalid reported user")
            require(isinstance(entry.get("note"), str) and entry["note"].strip(), f"{site_id}: missing note")
            require("disputed" not in entry or type(entry["disputed"]) is bool, f"{site_id}: disputed flag")
            iso_day(entry["as_of"])
            validate_sources(entry["sources"], site_id)
    validate_no2(root / "engine/data/no2_reviews.json")
    updates = load(root / "engine/data/epoch_research.json")
    print(f"Validated research for {len(updates)} Epoch campuses and reported users for {len(reported)}")
    print(f"Validated {len(projects)} projects and {len(ledger['decisions'])} news decisions")

if __name__ == "__main__":
    validate()
