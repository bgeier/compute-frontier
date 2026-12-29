"""Check a new static export against the last published one before it goes live (issue #18).

    python -m engine.checks --new site/public/data.new --old site/public/data
    python -m engine.checks --new ... --old ... --exceptions engine/data/check_exceptions.json

Checks:

    schema     the files and fields the static app reads are there, with the right types
    rows       row counts per source don't drop more than 10%
    campuses   no campus (Epoch or pipeline) moves more than 5 km or disappears
    jumps      scaler debt, capex and operating cash flow don't jump more than 50% quarter on
               quarter, for values that are new or changed since the last export. Jumps already
               published passed review then and aren't re-flagged.

With no --old, or an empty one (the first publish), only the schema checks run. A failure that a
reviewed exception covers (engine/data/check_exceptions.json, format in its "_about") is listed
as excused and doesn't fail the run. The Markdown report goes to stdout and is appended to
$GITHUB_STEP_SUMMARY when that is set. Exit status: 0 pass, 1 any failure.

Standard library only, so CI can run it with a bare python3 before installing anything.
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import sys
from pathlib import Path

ROW_DROP = 0.10          # fail when a count falls by more than this fraction
MOVE_KM = 5.0            # fail when a campus moves further than this
JUMP = 0.50              # fail when a scaler series changes by more than this fraction in a quarter
JUMP_SERIES = ("debt_bn", "capex_bn", "ocf_bn")
CAMPUS_SOURCES = {"epoch", "pipeline"}
MAX_LISTED = 25          # schema problems listed per file before summarising the rest


class Report:
    def __init__(self, exceptions: list[dict]):
        self.exceptions = exceptions
        self.failures: list[tuple[str, str]] = []
        self.excused: list[tuple[str, str, dict]] = []
        self.notes: list[str] = []
        self.ran: dict[str, int] = {}

    def fail(self, check: str, msg: str, **keys) -> None:
        for ex in self.exceptions:
            if ex.get("check") == check and _matches(ex.get("match") or {}, keys):
                self.excused.append((check, msg, ex))
                return
        self.failures.append((check, msg))

    def markdown(self, new: Path, old: Path | None) -> str:
        ok = not self.failures
        out = [f"## Export checks: {'passed' if ok else 'FAILED'}", "",
               f"New export `{new}`, compared with " + (f"`{old}`" if old else "nothing (schema checks only)") + ".", "",
               "| Check | Items checked | Failures | Excused |", "|---|---:|---:|---:|"]
        for name, n in self.ran.items():
            f = sum(1 for c, _ in self.failures if c == name)
            e = sum(1 for c, _, _ in self.excused if c == name)
            out.append(f"| {name} | {n} | {f} | {e} |")
        if self.failures:
            out += ["", "### Failures", ""] + [f"- **{c}**: {m}" for c, m in self.failures]
            out += ["", "If a failure is real (an acquisition, a restatement), add a reviewed entry to "
                    "`engine/data/check_exceptions.json`. Otherwise the last good export stays published."]
        if self.excused:
            out += ["", "### Excused by a reviewed exception", ""]
            out += [f"- **{c}**: {m} ({ex.get('reason')}; {ex.get('date')}; {ex.get('link')})"
                    for c, m, ex in self.excused]
        if self.notes:
            out += ["", "### Notes", ""] + [f"- {n}" for n in self.notes]
        return "\n".join(out) + "\n"


def _matches(match: dict, keys: dict) -> bool:
    return bool(match) and all(str(keys.get(k)) == str(v) for k, v in match.items())


# ---------------------------------------------------------------- loading

def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        return {"__error__": f"{type(e).__name__}: {e}"}


def _exceptions(path: Path | None, rep_errors: list[str]) -> list[dict]:
    if not path:
        return []
    data = _load(path)
    if data is None:
        rep_errors.append(f"exceptions file `{path}` not found")
        return []
    items = data.get("exceptions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        rep_errors.append(f"exceptions file `{path}`: expected a list under \"exceptions\"")
        return []
    good = []
    for i, ex in enumerate(items):
        problem = None
        if not isinstance(ex, dict):
            problem = "not an object"
        elif not isinstance(ex.get("check"), str) or not isinstance(ex.get("match"), dict) or not ex["match"]:
            problem = "needs \"check\" and a non-empty \"match\""
        elif not all(isinstance(ex.get(k), str) and ex[k].strip() for k in ("reason", "date", "link")):
            problem = "needs \"reason\", \"date\" and \"link\""
        else:
            try:
                datetime.date.fromisoformat(ex["date"])
            except ValueError:
                problem = f"date {ex['date']!r} isn't YYYY-MM-DD"
        if problem:
            rep_errors.append(f"exception #{i} in `{path}` {problem}; ignored")
        else:
            good.append(ex)
    return good


# ---------------------------------------------------------------- schema

def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _opt_num(x) -> bool:
    return x is None or _num(x)


def _str(x) -> bool:
    return isinstance(x, str) and x != ""


def _opt_str(x) -> bool:
    return x is None or isinstance(x, str)


def _lonlat(c, lon: float = 180) -> bool:
    return (isinstance(c, list) and len(c) >= 2 and _num(c[0]) and _num(c[1])
            and -lon <= c[0] <= lon and -90 <= c[1] <= 90)


GEOMETRY = {
    "Point": _lonlat,
    # Connection lines that cross the antimeridian run past +-180 so the map draws them short.
    "LineString": lambda c: isinstance(c, list) and len(c) >= 2 and all(_lonlat(p, 360) for p in c),
}

# Fields per feature collection the static app reads. Values are predicates.
FEATURE_PROPS = {
    "campuses.json": {"id": _str, "source": lambda s: s in CAMPUS_SOURCES, "name": _str,
                      "operator": _opt_str, "country": _opt_str, "power_mw": _opt_num, "status": _str},
    "underwater.json": {"id": _str, "source": lambda s: s == "underwater", "name": _str,
                        "operator": _opt_str, "country": _opt_str, "power_mw": _opt_num, "status": _str},
    "osm.json": {"id": _str, "source": lambda s: s == "osm", "name": _opt_str,
                 "power_mw": _opt_num, "status": _str},
    "peeringdb.json": {"id": _str, "source": lambda s: s == "peeringdb", "name": _opt_str, "status": _str},
    "connections.json": {"site_id": _str, "company": _str, "role": _str},      # lines
    "connections.json hq": {"company": _str, "kind": lambda k: k == "hq"},     # headquarters points
    "connections.json parent": {"company": _str, "parent": _str, "role": lambda r: r == "parent"},  # HQ to parent HQ
    "power.json": {"name": _opt_str, "fuel": _opt_str, "operating_mw": _opt_num, "planned_mw": _opt_num},
}
GEOMETRIES = {"connections.json": ("LineString", "Point")}

DOSSIER = {"id": _str, "source": lambda s: s in CAMPUS_SOURCES or s == "underwater", "name": _str, "lat": _num, "lon": _num,
           "status": _str, "power_mw": _opt_num}
DOSSIER_OPTIONAL = {"timeline": lambda t: isinstance(t, list), "sources": lambda t: isinstance(t, list)}
SCALER = {"sec": lambda b: isinstance(b, bool), "campuses": lambda n: isinstance(n, int),
          "campus_ids": lambda v: isinstance(v, list), "quarters": lambda v: isinstance(v, list)}
QUARTER = {"q": lambda q: isinstance(q, str) and len(q) == 6 and q[4] == "Q", "power_mw": _opt_num}
QUARTER_OPTIONAL = {k: _opt_num for k in JUMP_SERIES}     # only SEC filers carry the financials


def site_path(site_id: str) -> str:
    """Dossier path for a feature id, the same rule as engine/export.py and the static app."""
    prefix, slug = site_id.split(":", 1)
    return f"sites/{prefix}/{slug.replace('/', '_')}.json"


class Problems:
    def __init__(self, rep: Report, file: str):
        self.rep, self.file, self.n = rep, file, 0

    def add(self, msg: str) -> None:
        self.n += 1
        if self.n <= MAX_LISTED:
            self.rep.fail("schema", f"`{self.file}`: {msg}", file=self.file)

    def close(self) -> None:
        if self.n > MAX_LISTED:
            self.rep.fail("schema", f"`{self.file}`: {self.n - MAX_LISTED} more problems not listed", file=self.file)


def _fields(p: Problems, where: str, obj, spec: dict, optional: dict | None = None) -> None:
    if not isinstance(obj, dict):
        p.add(f"{where} is not an object")
        return
    for k, ok in optional.items() if optional else ():
        if k in obj and not ok(obj[k]):
            p.add(f"{where} has a bad `{k}`: {json.dumps(obj[k], default=str)[:80]}")
    for k, ok in spec.items():
        if k not in obj:
            p.add(f"{where} has no `{k}`")
        elif not ok(obj[k]):
            p.add(f"{where} has a bad `{k}`: {json.dumps(obj[k], default=str)[:80]}")


def no2_leak(no2) -> str | None:
    """What a public dossier's two-week NO2 part shows that is still waiting for a review."""
    if not isinstance(no2, dict):
        return None
    if no2.get("status") in ("sustained", "small") and not no2.get("review"):
        return "an unreviewed NO2 alert"
    if no2.get("status") == "review" and any(v for k, v in no2.items() if k != "status"):
        return "the result of an NO2 alert awaiting review"
    if no2.get("watch") and no2["watch"].get("reviewed") is not True:
        return "an unreviewed watch list entry"
    return None


def check_schema(rep: Report, d: Path) -> dict:
    """Validate every file and return the parsed data for the comparison checks."""
    data: dict = {}
    n = 0
    status = _load(d / "status.json")
    public = isinstance(status, dict) and status.get("public") is True
    files = ["campuses.json", "osm.json", "connections.json", "power.json"]
    if (isinstance(status, dict) and "underwater" in (status.get("sources") or {})) or (d / "underwater.json").exists():
        files.append("underwater.json")
    if not public or (d / "peeringdb.json").exists():
        files.append("peeringdb.json")
    for name in files:
        p = Problems(rep, name)
        fc = _load(d / name)
        n += 1
        if fc is None:
            p.add("missing")
        elif "__error__" in fc:
            p.add(f"unreadable ({fc['__error__']})")
        elif fc.get("type") != "FeatureCollection" or not isinstance(fc.get("features"), list):
            p.add("not a GeoJSON FeatureCollection")
        else:
            data[name] = fc
            if not fc["features"] and name in ("campuses.json", "osm.json"):
                p.add("has no features")
            for i, f in enumerate(fc["features"]):
                n += 1
                where = f"feature {i}"
                if not isinstance(f, dict) or f.get("type") != "Feature":
                    p.add(f"{where} is not a Feature")
                    continue
                g = f.get("geometry") or {}
                where = f"feature {i} ({(f.get('properties') or {}).get('id') or (f.get('properties') or {}).get('name')})"
                gtype = g.get("type")
                if gtype not in GEOMETRIES.get(name, ("Point",)) or not GEOMETRY[gtype](g.get("coordinates")):
                    p.add(f"{where} has a bad geometry")
                role = (f.get("properties") or {}).get("role")
                spec = (FEATURE_PROPS["connections.json hq"] if name == "connections.json" and gtype == "Point"
                        else FEATURE_PROPS["connections.json parent"] if name == "connections.json" and role == "parent"
                        else FEATURE_PROPS[name])
                _fields(p, where, f.get("properties"), spec)
        p.close()

    # One dossier per campus or underwater site, at the path the app derives from its id.
    p = Problems(rep, "sites/")
    sites = [f for name in ("campuses.json", "underwater.json") for f in data.get(name, {}).get("features", [])]
    ids = set()
    for f in sites:
        sid = (f.get("properties") or {}).get("id")
        if not isinstance(sid, str) or ":" not in sid:
            continue
        ids.add(sid)
        n += 1
        rel = site_path(sid)
        dos = _load(d / rel)
        if dos is None:
            p.add(f"no dossier `{rel}` for {sid}")
        elif "__error__" in dos:
            p.add(f"`{rel}` unreadable ({dos['__error__']})")
        else:
            _fields(p, rel, dos, DOSSIER, DOSSIER_OPTIONAL)
            if isinstance(dos, dict) and dos.get("id") != sid:
                p.add(f"`{rel}` has id {dos.get('id')!r}, expected {sid!r}")
            if public and isinstance(dos, dict) and (why := no2_leak(dos.get("no2"))):
                p.add(f"`{rel}`: {why} in a public build")
    p.close()
    data["dossier_files"] = sum(1 for _ in (d / "sites").glob("*/*.json")) if (d / "sites").is_dir() else 0

    p = Problems(rep, "scalers.json")
    sc = _load(d / "scalers.json")
    n += 1
    if sc is None or "__error__" in (sc or {}):
        p.add("missing or unreadable")
    else:
        _fields(p, "top level", sc, {"as_of": _str, "current_q": _str,
                                      "scalers": lambda v: isinstance(v, dict) and bool(v),
                                      "scorecard": lambda v: isinstance(v, dict)})
        if isinstance(sc.get("scorecard"), dict):
            _fields(p, "scorecard", sc["scorecard"], {"families": lambda v: isinstance(v, list)})
        for name, s in (sc.get("scalers") or {}).items() if isinstance(sc.get("scalers"), dict) else ():
            n += 1
            _fields(p, f"scaler {name!r}", s, SCALER)
            for q in (s.get("quarters") if isinstance(s, dict) and isinstance(s.get("quarters"), list) else []):
                _fields(p, f"scaler {name!r} quarter {q.get('q') if isinstance(q, dict) else q!r}", q, QUARTER, QUARTER_OPTIONAL)
        data["scalers.json"] = sc
    p.close()

    if (d / "no2.json").exists():              # exports before this was added don't have it
        p = Problems(rep, "no2.json")
        no2 = _load(d / "no2.json")
        n += 1
        if "__error__" in no2:
            p.add("unreadable")
        else:
            _fields(p, "top level", no2, {"windows": lambda v: isinstance(v, list) and bool(v),
                                          "sites": lambda v: isinstance(v, list), "controls": lambda v: isinstance(v, dict)})
            size = len(no2.get("windows") or [])
            for s in no2.get("sites") or []:
                n += 1
                line = lambda v: isinstance(v, list) and len(v) == size and all(map(_opt_num, v))   # noqa: E731
                _fields(p, f"site {s.get('id')}", s, {"id": _str, "name": _str, "lat": _num, "lon": _num, "status": _str,
                                                      "z": line, "rise": line})
                if public and s.get("status") in ("sustained", "small") and s.get("reviewed") is not True:
                    p.add(f"{s.get('id')} has an unreviewed alert in a public build")
                if public and s.get("status") == "review" and (any(s.get(k) for k in ("onset", "ongoing", "peak", "latest", "season", "tier"))
                                                               or any(v is not None for k in ("z", "rise") for v in s.get(k) or [])):
                    p.add(f"{s.get('id')} is awaiting review but shows its result in a public build")
        p.close()

    p = Problems(rep, "status.json")
    n += 1
    if status is None or "__error__" in (status or {}):
        p.add("missing or unreadable")
    else:
        _fields(p, "top level", status, {
            "sources": lambda v: isinstance(v, dict) and bool(v), "exported_at": _str,
            "public": lambda b: isinstance(b, bool), "dossiers": lambda v: isinstance(v, int)})
        if "power_totals" in status:          # exports before this was added don't have it
            _fields(p, "power_totals", status["power_totals"], {
                "companies": lambda v: isinstance(v, list) and bool(v),
                "mw": lambda v: isinstance(v, dict) and all(
                    isinstance(v.get(k), int) and v[k] >= 0 for k in ("operational", "building", "planned", "paused")),
                "through": _str})
        for src, v in (status.get("sources") or {}).items() if isinstance(status.get("sources"), dict) else ():
            _fields(p, f"sources.{src}", v, {"sites": lambda x: isinstance(x, int)})
        if isinstance(status.get("dossiers"), int) and status["dossiers"] != len(ids):
            p.add(f"says {status['dossiers']} dossiers but the map has {len(ids)} sites with dossiers")
        if public and (d / "peeringdb.json").exists():
            p.add("public build, but peeringdb.json is in the export")
        data["status.json"] = status
    p.close()
    rep.ran["schema"] = n
    return data


# ---------------------------------------------------------------- comparisons

def _counts(data: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in data.get("campuses.json", {}).get("features", []):
        src = (f.get("properties") or {}).get("source")
        out[f"campuses.json: {src}"] = out.get(f"campuses.json: {src}", 0) + 1
    for name in ("osm.json", "peeringdb.json", "connections.json", "power.json"):
        if name in data:
            out[name] = len(data[name]["features"])
    out["sites/ dossiers"] = data.get("dossier_files", 0)
    if "scalers.json" in data:
        out["scalers.json: scalers"] = len(data["scalers.json"].get("scalers") or {})
    return out


def check_rows(rep: Report, new: dict, old: dict) -> None:
    a, b = _counts(old), _counts(new)
    rep.ran["rows"] = len(a)
    for key, was in sorted(a.items()):
        now = b.get(key, 0)
        if was and now < was * (1 - ROW_DROP):
            rep.fail("rows", f"{key} fell from {was} to {now} ({(now - was) / was:+.0%})", source=key)
    for key in sorted(set(b) - set(a)):
        rep.notes.append(f"new row group {key}: {b[key]}")


def _km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def _campuses(data: dict) -> dict[str, dict]:
    out = {}
    for f in data.get("campuses.json", {}).get("features", []):
        pr = f.get("properties") or {}
        if isinstance(pr.get("id"), str):
            out[pr["id"]] = {"name": pr.get("name"), "status": pr.get("status"),
                             "xy": (f.get("geometry") or {}).get("coordinates")}
    return out


def check_campuses(rep: Report, new: dict, old: dict) -> None:
    a, b = _campuses(old), _campuses(new)
    rep.ran["campuses"] = len(a)
    for sid, was in sorted(a.items()):
        now = b.get(sid)
        if now is None:
            rep.fail("campuses", f"{sid} ({was['name']}) disappeared", id=sid)
            continue
        if _lonlat(was["xy"]) and _lonlat(now["xy"]):
            km = _km(was["xy"], now["xy"])
            if km > MOVE_KM:
                rep.fail("campuses", f"{sid} ({now['name']}) moved {km:.1f} km", id=sid)
        if was["status"] != now["status"]:
            rep.notes.append(f"{sid} status {was['status']} -> {now['status']}")
    added = sorted(set(b) - set(a))
    if added:
        rep.notes.append(f"{len(added)} new campuses: " + ", ".join(added[:20]) + (" ..." if len(added) > 20 else ""))


def _series(data: dict) -> dict[tuple[str, str], list[tuple[str, float]]]:
    out = {}
    for name, s in ((data.get("scalers.json") or {}).get("scalers") or {}).items():
        for k in JUMP_SERIES:
            pts = [(q["q"], q[k]) for q in s.get("quarters", [])
                   if isinstance(q, dict) and _num(q.get(k)) and not q.get("projected")]
            out[(name, k)] = sorted(pts)
    return out


def check_jumps(rep: Report, new: dict, old: dict) -> None:
    a, b = _series(old), _series(new)
    n = carried = 0
    for (name, k), pts in sorted(b.items()):
        before = dict(a.get((name, k), []))
        for (q0, x0), (q1, x1) in zip(pts, pts[1:]):
            n += 1
            change = (x1 - x0) / abs(x0) if x0 else (math.inf if x1 else 0.0)
            if abs(change) <= JUMP:
                continue
            if _same(before.get(q0), x0) and _same(before.get(q1), x1):
                carried += 1      # already published, reviewed then
                continue
            how = "new" if q1 not in before else f"was {before[q1]}" if not _same(before[q1], x1) else f"{q0} changed"
            rep.fail("jumps", f"{name} {k} {q0} {x0} -> {q1} {x1} ({change:+.0%}; {how})",
                     scaler=name, series=k, quarter=q1)
    rep.ran["jumps"] = n
    if carried:
        rep.notes.append(f"{carried} quarter-on-quarter jumps over {JUMP:.0%} were already published and aren't re-flagged")


def _same(x, y) -> bool:
    return x is not None and y is not None and abs(x - y) <= 1e-9 + 1e-6 * abs(y)


# ---------------------------------------------------------------- main

def run(new: Path, old: Path | None, exceptions: Path | None) -> Report:
    errors: list[str] = []
    rep = Report(_exceptions(exceptions, errors))
    for e in errors:
        rep.fail("exceptions", e)
    if not new.is_dir():
        rep.fail("schema", f"new export `{new}` is not a directory")
        return rep
    new_data = check_schema(rep, new)
    if old is None or not old.is_dir() or not any(old.iterdir()):
        rep.notes.append("no previous export: comparison checks skipped")
        return rep
    old_data = check_schema(Report([]), old)      # problems in the old export are not this run's
    check_rows(rep, new_data, old_data)
    check_campuses(rep, new_data, old_data)
    check_jumps(rep, new_data, old_data)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m engine.checks", description=__doc__.split("\n\n")[0])
    ap.add_argument("--new", required=True, type=Path, help="the export about to be published")
    ap.add_argument("--old", type=Path, help="the export published last (omit for the first publish)")
    ap.add_argument("--exceptions", type=Path, help="reviewed exceptions, e.g. engine/data/check_exceptions.json")
    args = ap.parse_args(argv)
    rep = run(args.new, args.old, args.exceptions)
    md = rep.markdown(args.new, args.old)
    sys.stdout.write(md)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    sys.exit(main())
