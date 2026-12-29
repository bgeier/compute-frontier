"""Rank data centers whose on-site gas power might run without permits or pollution controls.

    python -m engine.watchlist                       # print the Markdown list
    python -m engine.watchlist --out docs/WATCHLIST.md --json runs/watchlist.json

The evidence is researched by hand in engine/data/gas_watch.json (fields in its "_about"); this
module only applies the rules below, so the same facts always give the same tier:

    confirmed  elevated, and satellite NO2 rose downwind of the site and stayed up
    elevated   units on site, with no permit or a contested one, and controls not shown to work
    watch      units on site with unproven controls; or being built with the permit or controls
               open; or an NO2 alert that didn't last
    track      everything else: planned, paused, or controls shown to work

A tier says what to check next. It is not a finding that anyone broke a rule, and "track" is not
a clean bill of health. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "engine" / "data"
CACHE = Path(os.environ.get("ATLAS_CACHE_DIR") or ROOT / "runs" / "datacenters")

STATES = {"operating", "installed", "building", "planned", "paused", "unknown"}
PERMITS = {"none", "contested", "pending", "draft", "final", "unknown"}
CONTROLS = {"scr", "planned-scr", "partial", "disputed", "unverified", "unstated", "fuel-cell"}
NO2 = {"signal": "Sustained rise", "brief": "Brief alert", "one-window": "One high reading, no alert",
       "none": "No alert", "untested": "Not tested"}
TIERS = ("confirmed", "elevated", "watch", "track")
TITLES = {"confirmed": "Confirmed signal", "elevated": "Elevated", "watch": "Watch", "track": "Track"}
WORDS = {"none": "none", "contested": "contested", "pending": "pending", "draft": "draft", "final": "issued",
         "unknown": "unclear", "scr": "SCR, tested", "planned-scr": "SCR proposed", "partial": "on some units",
         "disputed": "disputed", "unverified": "SCR required, not verified", "unstated": "not found",
         "fuel-cell": "fuel cells"}


def plant_tier(p: dict) -> str:
    on_site, proven = p["state"] in ("operating", "installed"), p["controls"] in ("scr", "fuel-cell")
    if on_site and not proven:
        return "elevated" if p["permit"] in ("none", "contested") else "watch"
    if p["state"] == "building" and (p["permit"] != "final" or not proven):
        return "watch"
    if p["state"] == "unknown" and not proven:
        return "watch"
    return "track"


def campus_tier(c: dict) -> str:
    tier = min((plant_tier(p) for p in c["plants"]), key=TIERS.index)
    if tier == "elevated" and c["no2"] == "signal":
        return "confirmed"
    if tier == "track" and c["no2"] in ("signal", "brief"):
        return "watch"
    return tier


def nox_rate(p: dict) -> float | None:
    """Pounds of NOx per MWh if the plant emitted its yearly figure while running flat out all year."""
    mw = p.get("nox_mw") or p.get("mw")
    return p["nox_tpy"] * 2000 / (mw * 8760) if p.get("nox_tpy") and mw else None


def _read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def atlas_sites() -> dict[str, dict]:
    """Campuses by id, with coordinates, from the engine's caches and planned.json."""
    pts, geo = _read(CACHE / "epoch_map.json", {}).get("sites", {}), _read(CACHE / "geocode.json", {})
    out = {}
    for s in _read(CACHE / "epoch.json", {}).get("sites", []):
        g = pts.get(s["name"]) or geo.get(s.get("address") or "") or {}
        out[s["id"]] = {**s, "lat": g.get("lat"), "lon": g.get("lon")}
    for s in _read(DATA / "planned.json", {}).get("projects", []):
        out[s["id"]] = s
    return out


def _km(a: dict, b: dict) -> float:
    p = math.pi / 180
    x = (b["lon"] - a["lon"]) * p * math.cos((a["lat"] + b["lat"]) / 2 * p)
    return 6371 * math.hypot(x, (b["lat"] - a["lat"]) * p)


def problems(data: dict, sites: dict) -> list[str]:
    """Mistakes in the curated file; ids and distances are only checked when the caches are there."""
    bad, seen = [], set()
    known = any(i.startswith("epoch:") for i in sites)
    for c in data["campuses"]:
        who = c.get("site") or c.get("name") or "?"
        if who in seen:
            bad.append(f"{who}: listed twice")
        seen.add(who)
        if c.get("no2") not in NO2:
            bad.append(f"{who}: no2 is {c.get('no2')!r}")
        if not c.get("plants") or not c.get("sources"):
            bad.append(f"{who}: needs plants and sources")
        for i in [c.get("site"), *c.get("also", [])]:
            if known and i and i not in sites:
                bad.append(f"{who}: {i} is not in the atlas")
        for p in c.get("plants", []):
            for field, allowed in (("state", STATES), ("permit", PERMITS), ("controls", CONTROLS)):
                if p.get(field) not in allowed:
                    bad.append(f"{who} / {p.get('name')}: {field} is {p.get(field)!r}")
            s = sites.get(c.get("site") or "")
            if s and s.get("lat") is not None and p.get("lat") is not None and _km(s, p) > 5:
                bad.append(f"{who} / {p['name']}: {_km(s, p):.1f} km from the campus")
    for x in data.get("excluded", []):
        if known and x["site"] not in sites:
            bad.append(f"excluded {x['site']}: not in the atlas")
    return bad


def build(data: dict, sites: dict) -> list[dict]:
    rows = []
    for c in data["campuses"]:
        s = sites.get(c.get("site") or "", {})
        plants = [{**p, "tier": plant_tier(p), "nox_lb_mwh": round(r, 2) if (r := nox_rate(p)) else None}
                  for p in c["plants"]]
        rows.append({**c, "name": s.get("name") or c.get("name") or c["site"], "tier": campus_tier(c), "plants": plants,
                     "also": [sites.get(i, {}).get("name") or i for i in c.get("also", [])]})
    rows.sort(key=lambda r: (TIERS.index(r["tier"]), -sum(p["mw"] or 0 for p in r["plants"]
                                                          if p["tier"] != "track"), r["name"]))
    return rows


def _cell(v) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ")


def markdown(data: dict, rows: list[dict], sites: dict) -> str:
    out = ["# On-site gas watch list", "",
           f"As of {data['as_of']}. Generated by `python -m engine.watchlist` from `engine/data/gas_watch.json`; "
           "edit that file, not this one.", "",
           "A tier says what to check next. It is not a finding that anyone broke a rule, and Track is not a clean "
           "bill of health.", "",
           "| Tier | Rule |", "|---|---|",
           "| Confirmed signal | Elevated, and satellite NO₂ rose downwind and stayed up |",
           "| Elevated | Units on site, with no permit or a contested one, and controls not shown to work |",
           "| Watch | Units on site with unproven controls, or being built with the permit or controls open, "
           "or an NO₂ alert that didn't last |",
           "| Track | Planned, paused, or controls shown to work |", "",
           "| Campus | Tier | Satellite NO₂ | Check next |", "|---|---|---|---|"]
    out += [f"| {_cell(r['name'])} | {TITLES[r['tier']]} | {NO2[r['no2']]} | {_cell(r['next'])} |" for r in rows]
    for t in TIERS:
        group = [r for r in rows if r["tier"] == t]
        if group:
            out += ["", f"## {TITLES[t]}"]
        for r in group:
            out += ["", f"### {r['name']}", ""]
            if not r.get("site"):
                out += ["On the map from OpenStreetMap, but not a tracked campus." if r.get("osm")
                        else "Not in the atlas.", ""]
            if r["also"]:
                out += [f"Also covers: {', '.join(r['also'])}.", ""]
            out += [r["why"], "", "| Plant | MW | State | Air permit | NOx controls | NOx, lb/MWh | Notes |",
                    "|---|---|---|---|---|---|---|"]
            for p in r["plants"]:
                mw = f"{p['mw']:,}" if p["mw"] else "not found"
                rate = f"{p['nox_lb_mwh']:.2f}" if p["nox_lb_mwh"] else ""
                out.append(f"| {_cell(p['name'])} | {mw} | {p['state']}{', mobile' if p['mobile'] else ''} | "
                           f"{WORDS[p['permit']]} | {WORDS[p['controls']]} | {rate} | {_cell(p['note'])} |")
            out += ["", "Sources: " + "; ".join(f"[{s['title']}]({s['url']})" for s in r["sources"]) + "."]
    out += ["", "## Nearby, but left off", ""]
    out += [f"- {sites.get(x['site'], {}).get('name') or x['site']}: {x['reason']}" for x in data.get("excluded", [])]
    out += ["", "## Reading the NOx column", "",
            "It divides the yearly NOx figure by the output of the plant running flat out all year. A plant that runs "
            "less can emit more per MWh and stay under its limit. For scale, a preprint on Colossus 2 "
            "([arXiv 2611.06115](https://arxiv.org/html/2611.06115v1)) uses about 1.0 lb/MWh for turbines without SCR. "
            "A low figure means the permit assumes controls. It "
            "doesn't show that they are fitted or working.", ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, help="write the Markdown here instead of printing it")
    ap.add_argument("--json", type=Path, help="also write the ranked rows as JSON")
    a = ap.parse_args()
    if not (DATA / "gas_watch.json").exists():
        sys.exit("engine/data/gas_watch.json isn't in this checkout: its entries are still being reviewed")
    data, sites = json.loads((DATA / "gas_watch.json").read_text()), atlas_sites()
    bad = problems(data, sites)
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    rows = build(data, sites)
    text = markdown(data, rows, sites)
    if a.out:
        a.out.write_text(text)
    else:
        print(text)
    if a.json:
        a.json.write_text(json.dumps({"as_of": data["as_of"], "campuses": rows}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
