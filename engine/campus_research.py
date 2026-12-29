"""Apply cited research to existing Epoch campuses without changing the cache or estimates."""
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

DATA = Path(__file__).parent / "data" / "epoch_research.json"
STATUSES = {"unknown", "planned", "under construction", "operational", "stalled", "cancelled"}
EPOCH_ID = re.compile(r"epoch:[a-z0-9]+(?:-[a-z0-9]+)*")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def valid_url(url):
    if not isinstance(url, str) or any(c.isspace() or c == "\\" or ord(c) < 32 for c in url):
        return False
    try:
        p = urlsplit(url)
        return p.scheme in ("http", "https") and bool(p.hostname) and p.username is None
    except ValueError:
        return False


def require(condition, message):
    if not condition:
        raise ValueError(message)


def iso_day(value):
    result = date.fromisoformat(value)
    require(result.isoformat() == value, f"invalid calendar date: {value}")
    return result


def validate_sources(sources, label):
    require(isinstance(sources, list) and sources and all(
        isinstance(s, dict) and isinstance(s.get("title"), str) and s["title"].strip()
        and valid_url(s.get("url")) for s in sources
    ), f"{label}: missing or invalid sources")


def load(path=DATA):
    data = json.loads(path.read_text(encoding="utf-8"))
    require(data.get("schema") == 1 and isinstance(data.get("sites"), dict), "Epoch research schema")
    for site_id, events in data["sites"].items():
        require(EPOCH_ID.fullmatch(site_id) and isinstance(events, list) and events, f"{site_id}: invalid campus")
        seen, status_dates = set(), set()
        for event in events:
            key = event["id"]
            label = f"{site_id}/{key}"
            require(SLUG.fullmatch(key) and key not in seen, f"{label}: invalid or duplicate event ID")
            seen.add(key)
            day = iso_day(event["date"])
            require(day <= iso_day(event["as_of"]), f"{label}: reviewed before event")
            require(isinstance(event["summary"], str) and event["summary"].strip(), f"{label}: missing summary")
            validate_sources(event["sources"], label)
            if "status" in event:
                require(event["status"] in STATUSES - {"unknown"}
                        and event.get("upstream_status") in STATUSES
                        and event["status"] != event["upstream_status"]
                        and day not in status_dates and "supersedes" not in event,
                        f"{label}: invalid or ambiguous status override")
                status_dates.add(day)
            else:
                require("upstream_status" not in event, f"{label}: upstream_status requires status")
                for target in event.get("supersedes", []):
                    require(day < iso_day(target["date"]) and isinstance(target["status_prefix"], str)
                            and target["status_prefix"].strip(), f"{label}: invalid milestone reference")
    return data["sites"]


def not_built(site, today):
    """Epoch notes such as "No buildings operational yet" read as operational; its zero counts say otherwise."""
    past = [row for row in site.get("timeline") or [] if row.get("date") and row["date"] <= today]
    if site["status"] == "operational" and past and past[-1].get("buildings") == 0 and past[-1].get("power_mw") == 0:
        return {**site, "status": "under construction"}
    return site


def apply(site, events, today, classify):
    upstream = site.get("timeline") or []
    effective_timeline = list(upstream)
    updates = {}
    override = None
    for event in sorted(events, key=lambda e: (e["date"], e["id"])):
        if event["date"] > today:
            continue
        entry = {"date": event["date"], "status": event["summary"], "as_of": event["as_of"],
                 "basis": "cited", "links": event["sources"], "projected": False,
                 "origin": "compute-frontier", "research_id": event["id"]}
        if "status" in event:
            # Use the newest status claim. A newer upstream milestone or changed state
            # requires a fresh comparison before reapplying the independent claim.
            override = (event, entry)
            continue
        updates[event["id"]] = entry
        for target in event.get("supersedes", []):
            for i, row in enumerate(upstream):
                if (row.get("date") == target["date"] and row.get("basis") == "inferred"
                        and (row.get("status") or "").startswith(target["status_prefix"])):
                    effective_timeline[i] = {**row, "superseded_by": event["id"]}

    if effective_timeline != upstream:
        past = [row for row in effective_timeline if row.get("date") and row["date"] <= today]
        if past and past[-1].get("superseded_by"):
            latest = next((row for row in reversed(past) if not row.get("superseded_by")), None)
            status = classify(latest["status"]) if latest else "planned"
            if status != site["status"]:
                site = {**site, "upstream_status": site["status"], "status": status,
                        "status_override": updates[past[-1]["superseded_by"]]}
    if override:
        event, entry = override
        latest_upstream = max((row["date"] for row in effective_timeline
                               if row.get("date") and row["date"] <= today
                               and not row.get("superseded_by")), default="")
        if site["status"] == event["upstream_status"] and latest_upstream <= event["date"]:
            site = {**site, "upstream_status": site.get("upstream_status", site["status"]),
                    "status": event["status"], "status_override": entry}
    if updates:
        site = {**site, "timeline": sorted(effective_timeline + list(updates.values()), key=lambda row: row.get("date") or "")}
    return site
