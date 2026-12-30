"""Rank campuses by local interest, for the reporter kit (issue #51).

    python3 scripts/local_interest.py --data <export dir> [--top 25] [--site-url URL] > private/launch/local-interest.md

Reads a published export (`campuses.json`, `changes.json`, `status.json` and the `sites/`
dossiers: the site's data folder, or `published/` on the `data` branch) and prints a Markdown
list of the campuses a local reporter is most likely to care about: big power figures, planned
generation nearby, power plants next to the campus that came online (or are planned) since work
on it began, high water stress, the operator's own major-source air permits, and status changes
in the change log. Cancelled campuses are named but not ranked. Each row gives the town and county, a one-line hook built from the dossier's
own numbers, an outlet and the campus link.

Standard library only. Every number comes from the export; nothing is looked up elsewhere.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SITE_URL = "https://bgeier.github.io/compute-frontier"

# Regional papers, named only where the paper of record for the place is obvious. Anything not
# here is written as "local paper for <county>": look it up before pitching. No contact details.
OUTLETS = {
    ("St. Joseph County", "IN"): "South Bend Tribune",
    ("Taylor County", "TX"): "Abilene Reporter-News",
    ("Shackelford County", "TX"): "Abilene Reporter-News",
    ("Armstrong County", "TX"): "Amarillo Globe-News",
    ("Bell County", "TX"): "Temple Daily Telegram",
    ("Richland Parish", "LA"): "The News-Star (Monroe)",
    ("Racine County", "WI"): "The Journal Times (Racine)",
    ("Licking County", "OH"): "The Columbus Dispatch",
    ("Trumbull County", "OH"): "Tribune Chronicle (Warren)",
    ("DeSoto County", "MS"): "The Commercial Appeal (Memphis)",
    ("Shelby County", "TN"): "The Commercial Appeal (Memphis)",
    ("Madison County", "MS"): "Clarion Ledger (Jackson)",
    ("Doña Ana County", "NM"): "Las Cruces Sun-News",
    ("Valencia County", "NM"): "Valencia County News-Bulletin",
    ("Henrico County", "VA"): "Richmond Times-Dispatch",
    ("Douglas County", "NE"): "Omaha World-Herald",
    ("Sarpy County", "NE"): "Omaha World-Herald",
    ("Laramie County", "WY"): "Wyoming Tribune Eagle",
}

# How far along a campus is. A real campus only moves up this list, so a step down in the change log
# is a wrong label being corrected.
STAGES = {"planned": 0, "under construction": 1, "operational": 2}

STATE_SEG = re.compile(r"^([A-Z]{2})(\s+\d{5}(-\d{4})?)?$")


def _read(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def site_path(site_id: str) -> str:
    """Same rule as engine/export.py: 'epoch:meta-hyperion' -> 'sites/epoch/meta-hyperion.json'."""
    source, slug = site_id.split(":", 1)
    return f"sites/{source}/{slug.replace('/', '_')}.json"


def campus_url(site_url: str, site_id: str) -> str:
    source, slug = site_id.split(":", 1)
    return f"{site_url.rstrip('/')}/site/{source}/{slug.replace('/', '_')}/"


def mw(v) -> str:
    return f"{float(v or 0):,.0f} MW"


def place(d: dict) -> tuple[str, str, str]:
    """(town, county, state) from the dossier's address, location note and utility section."""
    util = d.get("utility") or {}
    segs = [s.strip() for s in (d.get("address") or "").split(",") if s.strip()]
    town, state = "", util.get("state") or ""
    for i, s in enumerate(segs):
        m = STATE_SEG.match(s)
        if m and i > 0:
            state = state or m.group(1)
            town = segs[i - 1]
            break
    if not town and d.get("location_note"):
        m = re.search(r"\(([^)]+)\)", d["location_note"])
        town = m.group(1) if m else ""
    if not town and len(segs) >= 2 and d.get("country") != "United States":
        town = segs[-2]
    if re.match(r"^\d", town) or town == d.get("country"):
        town = ""   # a street address, or just the country: say nothing rather than something wrong
    return town, util.get("county") or "", state


def facts(d: dict, status_changes: list[dict]) -> dict:
    """The numbers the ranking and the hook use, all read from the dossier."""
    pw = d.get("power") or {}
    tl = [t for t in d.get("timeline") or [] if t.get("power_mw") is not None]
    peak = max(tl, key=lambda t: t["power_mw"]) if tl else None
    start = pw.get("campus_start")
    # Adjacent plants (within 3 km, or matched by name) that are new since campus work began, or
    # that engine/power.py flags as possibly built for the campus (a timing or name match).
    new_adjacent = [p for p in pw.get("adjacent") or []
                    if p.get("dedicated") or (start and (p.get("first_year") or 0) >= start)]
    sur = d.get("surroundings") or {}
    water = (sur.get("water") or {}).get("stress") or ""
    air = (sur.get("air") or {}).get("facilities") or []
    return {
        "power_mw": float(d.get("power_mw") or 0),
        "peak": peak,
        "planned_50km": float(pw.get("planned_mw_50km") or 0),
        "planned_list": pw.get("planned") or [],
        "new_adjacent": new_adjacent,
        "gas10": float((pw.get("within_10km") or {}).get("gas") or 0),
        "water": water,
        "high_water": bool(re.match(r"(extremely high|high)", water, re.I)),
        "major_dc_air": [f for f in air if f.get("flag") == "data center" and str(f.get("class") or "").startswith("Major")],
        "status_changes": status_changes,
    }


def score(f: dict) -> float:
    peak_mw = max(f["power_mw"], (f["peak"] or {}).get("power_mw") or 0)
    s = 2.0 * min(peak_mw / 1000, 3) + min(f["planned_50km"] / 1000, 3)
    for p in f["new_adjacent"]:
        size = (p.get("operating_mw") or 0) + (p.get("planned_mw") or 0)
        weak = "named" in str(p.get("reason") or "")   # a name match alone is the weakest signal
        s += (1.0 if weak else 2.0) * (1.0 if size >= 100 else 0.5)
    s += 0.5 * min(f["gas10"] / 500, 2)
    if f["high_water"]:
        s += 2.0 if re.match("extremely", f["water"], re.I) else 1.5
    s += 0.5 * min(len(f["major_dc_air"]), 2) + 1.0 * len(f["status_changes"])
    return round(s, 2)


def _plant(p: dict) -> str:
    op, pl, fuel = p.get("operating_mw") or 0, p.get("planned_mw") or 0, p.get("fuel") or ""
    bits = []
    if op:
        bits.append(f"{mw(op)} {fuel}" + (f" online {p['first_year']}" if p.get("first_year") else ""))
    if pl:
        bits.append(f"{mw(pl)} {fuel} planned" if not op else f"{mw(pl)} more planned")
    why = f"; EIA match: {p['reason']}, not a contract" if p.get("dedicated") and p.get("reason") else ""
    return f"{p.get('name')} ({', '.join(bits)}, {p.get('km')} km{why})"


def hook(d: dict, f: dict) -> str:
    parts = []
    if f["power_mw"]:
        parts.append(f"{mw(f['power_mw'])} now (Epoch estimate)" if d.get("source") == "epoch"
                     else f"{mw(f['power_mw'])} announced")
    pk = f["peak"]
    if pk and pk["power_mw"] > f["power_mw"] * 1.1:
        kind = "projected" if pk.get("projected") else (pk.get("basis") or "observed")
        parts.append(f"up to {mw(pk['power_mw'])} facility power ({(pk.get('date') or '')[:7]}, {kind})")
    if f["new_adjacent"]:
        parts.append("next door, new or planned since work began: " + ", ".join(_plant(p) for p in f["new_adjacent"][:2]))
    elif f["gas10"] >= 100:
        parts.append(f"{mw(f['gas10'])} of gas within 10 km")
    if f["planned_50km"] >= 100:
        fuels = sorted({p.get("fuel") for p in f["planned_list"] if p.get("fuel")})
        parts.append(f"{mw(f['planned_50km'])} planned within 50 km" + (f" ({', '.join(fuels)})" if fuels else ""))
    if f["high_water"]:
        parts.append(f"basin water stress {f['water']}")
    if f["major_dc_air"]:
        n = len(f["major_dc_air"])
        parts.append(f"{n} major-source air permit{'s' * (n > 1)} for the data center itself")
    for c in f["status_changes"][-1:]:
        parts.append(f"status {c.get('before')} → {c.get('after')} ({c.get('run')})")
    if d.get("source") == "pipeline" and d.get("stage"):
        parts.append(f"stage: {d['stage']}" + (f" ({d['stage_date']})" if d.get("stage_date") else ""))
    return "; ".join(parts) or "—"


def steps_back(before: str | None, after: str | None) -> bool:
    return before in STAGES and after in STAGES and STAGES[after] < STAGES[before]


def real_changes(items: list[dict]) -> list[dict]:
    """One campus's status changes, oldest first, without the ones that only fix our label.

    "unknown" means the latest note didn't say, so it's skipped and the next known status is compared
    with the last known one. A step back is a correction: it also undoes the changes it corrects.
    """
    out: list[dict] = []
    known = None
    for it in items:
        before, after = it.get("before"), it.get("after")
        if known is None and before != "unknown":
            known = before
        if after == "unknown":
            continue
        last, known = known, after
        if last == after or (last is None and after in STAGES):
            continue   # nothing changed, or a first label for a campus we had none for
        change = {"before": last or "unknown", "after": after, "run": it.get("run")}
        if steps_back(last, after):
            wrong = [c for c in out if steps_back(c["after"], after)]
            out = [c for c in out if c not in wrong]
            # What was logged as "planned -> operational" may still have been "planned -> under construction".
            if not wrong or wrong[0]["before"] == after or steps_back(wrong[0]["before"], after):
                continue
            change = {**wrong[0], "after": after}
        out.append(change)
    return out


def status_changes(changes: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in changes.get("runs") or []:
        if r.get("baseline") or r.get("since") is None:
            continue   # a first publish lists every campus as new and has no transitions
        for it in r.get("items") or []:
            if it.get("kind") == "status" and it.get("id"):
                out.setdefault(it["id"], []).append({"before": it.get("before"), "after": it.get("after"), "run": r.get("date")})
    return {sid: real for sid, items in out.items() if (real := real_changes(items))}


def rank(root: Path) -> list[dict]:
    feats = (_read(root / "campuses.json", {}) or {}).get("features", [])
    sc = status_changes(_read(root / "changes.json", {}) or {})
    rows = []
    for feat in feats:
        sid = (feat.get("properties") or {}).get("id")
        d = _read(root / site_path(sid), {}) if sid else None
        if not d:
            continue
        f = facts(d, sc.get(sid, []))
        town, county, state = place(d)
        rows.append({"id": sid, "name": d.get("name") or sid, "country": d.get("country") or "",
                     "operator": d.get("operator") or d.get("developer") or "", "status": d.get("status") or "",
                     "town": town, "county": county, "state": state, "score": score(f), "hook": hook(d, f)})
    rows.sort(key=lambda r: (-r["score"], r["name"]))
    return rows


def outlet(r: dict) -> str:
    if (r["county"], r["state"]) in OUTLETS:
        return OUTLETS[(r["county"], r["state"])]
    if r["county"]:
        return f"local paper for {r['county']}, {r['state']}"
    if r["country"] == "United States":
        return f"local paper for {r['town'] or r['name']}"
    return f"local or national press in {r['country']}" + (f" ({r['town']})" if r["town"] else "")


def where(r: dict) -> str:
    bits = [r["town"], r["county"], r["state"] if r["country"] == "United States" else r["country"]]
    return ", ".join(b for b in bits if b) or r["country"]


def markdown(rows: list[dict], top: int, site_url: str, root: Path) -> str:
    status = _read(root / "status.json", {}) or {}
    exported = (status.get("exported_at") or "")[:10] or "unknown"
    live = [r for r in rows if r["status"] != "cancelled"]
    cancelled = sorted(r["name"] for r in rows if r["status"] == "cancelled")
    us = [r for r in live if r["country"] == "United States"][:top]
    rest = [r for r in live if r["country"] != "United States"][:max(5, top // 3)]
    out = [
        "# Campuses with the most local interest",
        "",
        f"Generated by `scripts/local_interest.py` from the export of {exported} ({len(rows)} campuses with a",
        "dossier). Don't edit by hand; regenerate after a refresh:",
        "",
        "```sh",
        "mkdir -p /tmp/atlas && git archive origin/data published | tar -x -C /tmp/atlas",
        "python3 scripts/local_interest.py --data /tmp/atlas/published > private/launch/local-interest.md",
        "```",
        "",
        "**Score:** power (Epoch's current figure and the largest timeline figure, capped at 3 GW), planned",
        "generation within 50 km (EIA-860M), plants next to the campus that came online or are planned since",
        "campus work began, gas within 10 km, basin water stress (WRI Aqueduct), major-source air permits",
        "held by the data center (EPA ECHO), and status changes in the change log, except ones that only",
        "correct a label. It ranks what a local reader would notice, not importance.",
        "",
        *([f"**Cancelled, so not ranked:** {', '.join(cancelled)}.", ""] if cancelled else []),
        "**Reading the hooks.** \"Now (Epoch estimate)\" is Epoch AI's current power figure. The later",
        "\"facility power\" figure is the largest in Epoch's timeline: *projected* is dated after today, *inferred*",
        "is Epoch's judgment, *observed* is Epoch's own reading (usually imagery), *cited* is what a linked",
        "source says. \"EIA match\" means a plant's timing or name lines up with the campus; it is not",
        "evidence of a supply contract. Older plants nearby usually sell into the regional grid. Check the",
        "dossier before quoting any number.",
        "",
        "**Outlets** are named only where the paper of record is obvious; \"local paper for ...\" means",
        "look it up. No contact details on purpose.",
        "",
    ]

    def table(title: str, rs: list[dict]) -> list[str]:
        lines = [f"## {title}", "", "| # | Campus | Where | Hook | Outlet | Link |", "|---|---|---|---|---|---|"]
        for i, r in enumerate(rs, 1):
            name = r["name"] + (f" ({r['operator']})" if r["operator"] and r["operator"] not in r["name"] else "")
            lines.append(f"| {i} | {name} | {where(r)} | {r['hook']} | {outlet(r)} | "
                         f"[dossier]({campus_url(site_url, r['id'])}) |")
        return lines + [""]

    out += table(f"United States (top {len(us)})", us)
    out += table(f"Elsewhere (top {len(rest)})", rest)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", required=True, type=Path, help="a published export (with campuses.json and sites/)")
    ap.add_argument("--top", type=int, default=25, help="how many US campuses to list (default 25)")
    ap.add_argument("--site-url", default=SITE_URL, help="base URL for campus links")
    ap.add_argument("--json", action="store_true", help="print every campus as JSON instead, cancelled ones included")
    args = ap.parse_args(argv)
    if not (args.data / "campuses.json").exists():
        ap.error(f"{args.data} has no campuses.json")
    rows = rank(args.data)
    if args.json:
        json.dump(rows, sys.stdout, indent=1, ensure_ascii=False)
        sys.stdout.write("\n")
        return
    sys.stdout.write(markdown(rows, args.top, args.site_url, args.data) + "\n")


if __name__ == "__main__":
    main()
