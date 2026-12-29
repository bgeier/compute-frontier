"""The change log: what moved between two static exports (issue #19).

    python -m engine.changes --new site/public/data --old /path/to/last/export
    python -m engine.changes --new ... --old ... --since-ref data-2026-11-21   # also list merged PRs

Compares this export (`engine/export.py`'s output) with the last published one, appends a dated
run to `changes.json` (the history is carried over from the old export, keeping the last 104
runs), writes `changes.xml` (RSS 2.0, one item per run) into the new export, and prints the run as
Markdown on stdout. A run with nothing to report says "No changes since <date>" and is still kept.
The first run (no previous export) is a baseline: `"baseline": true`, totals and no items.

Standard library only, so the refresh workflow can run it without installing the engine.

Each item in a run is {kind, id?, name, before, after, source?} plus, where it helps, `field`
(which number or role), `date` (which timeline entry or quarter), `delta`, `km` and `entry` (the
timeline entry behind a status change: date, text, basis and its mark). `reworded` is the date one of
our own research entries was corrected after it was logged. Kinds:

    campus_new, campus_removed, campus_moved          campuses.json
    status                                            status transitions, with the causing entry
    timeline_new, timeline_past, estimate             timeline entries and MW / H100e / capex
    link_new, link_removed, link_evidence, dispute    owners, users and reported_users
    air_permit, no2_year                              surroundings
    no2_alert                                         a two-week NO2 alert starts or ends (reviewed ones only, on the public site)
    scaler_quarter, scaler_figure, scorecard_rank     scalers.json
    capex_cash                                        a new filing puts capex above (or back below)
                                                      operating cash flow, per hyperscaler and in sum
    method                                            scorecard metrics added, removed or relabelled
    view                                              merged PRs (with --since-ref)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from .wording import CUT, clip, uncut

REPO = "bgeier/compute-frontier"
SITE_URL = "https://bgeier.github.io/compute-frontier/"
KEEP_RUNS = 104
MOVE_KM = 1.0
MARK = {"cited": "", "inferred": "**", "observed": "†"}
ESTIMATES = (("power_mw", "MW"), ("h100e", "H100e"), ("capex_usd_bn", "capex"))
SCALER_FIGURES = (("capex_bn", "capex"), ("debt_bn", "debt"), ("leases_bn", "leases"),
                  ("interest_bn", "interest"))


# ── Reading an export ─────────────────────────────────────────────────────────

def _read(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def site_path(site_id: str) -> str:
    """Same rule as engine/export.py: 'epoch:meta-hyperion' -> 'sites/epoch/meta-hyperion.json'."""
    source, slug = site_id.split(":", 1)
    return f"sites/{source}/{slug.replace('/', '_')}.json"


class Export:
    def __init__(self, root: Path):
        self.root = root
        feats = (_read(root / "campuses.json", {}) or {}).get("features", [])
        self.campuses = {f["properties"]["id"]: f for f in feats if f.get("properties", {}).get("id")}
        self.scalers = _read(root / "scalers.json", {}) or {}
        self.status = _read(root / "status.json", {}) or {}
        self.history = _read(root / "changes.json", {}) or {}
        self._dossiers: dict[str, dict] = {}

    def dossier(self, site_id: str) -> dict:
        if site_id not in self._dossiers:
            self._dossiers[site_id] = _read(self.root / site_path(site_id), {}) or {}
        return self._dossiers[site_id]

    @property
    def date(self) -> str | None:
        return (self.status.get("exported_at") or "")[:10] or self.scalers.get("as_of")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _km(a, b) -> float:
    (lon1, lat1), (lon2, lat2) = a[:2], b[:2]
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _changed(a, b) -> bool:
    """Numbers differ by more than float noise (0.1%); None vs a number counts as a change."""
    if a is None or b is None:
        return (a is None) != (b is None)
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return a != b
    return abs(a - b) > max(1e-9, 1e-3 * max(abs(a), abs(b)))


def _delta(a, b):
    try:
        return round(float(b) - float(a), 4)
    except (TypeError, ValueError):
        return None


def _entry(t: dict) -> dict:
    """The parts of a timeline entry a reader needs: date, text, basis, its mark, the numbers."""
    basis = t.get("basis") or "observed"
    return {"date": t.get("date"), "text": clip(t.get("status") or t.get("notes") or ""),
            "basis": basis, "mark": MARK.get(basis, ""), "projected": bool(t.get("projected")),
            **({"origin": t["origin"]} if t.get("origin") else {}),
            **({"research_id": t["research_id"]} if t.get("research_id") else {}),
            **{k: t.get(k) for k, _ in ESTIMATES}}




NO2_EXCESS_PCT = 10     # a new NO2 year is news only above this campus-over-ring excess


def _first_link(t: dict) -> str | None:
    """The first link's URL, whether links are {url|href: ...} objects or plain strings."""
    for x in t.get("links") or []:
        url = x if isinstance(x, str) else (x.get("url") or x.get("href")) if isinstance(x, dict) else None
        if url:
            return url
    return None


def _first_source(d: dict) -> str | None:
    src = d.get("sources") or []
    return src[0].get("url") if src and isinstance(src[0], dict) else None


def _timeline(d: dict) -> dict[str, dict]:
    """Timeline entries keyed by date (a second entry on the same date gets '#2')."""
    out: dict[str, dict] = {}
    for t in d.get("timeline") or []:
        if t.get("research_id"):
            out[f"research:{t['research_id']}"] = t
            continue
        key = t.get("date") or ""
        n = 2
        while key in out:
            key, n = f"{t.get('date') or ''}#{n}", n + 1
        out[key] = t
    return out


def _cause(d: dict, new_dates: set[str]) -> dict | None:
    """The timeline entry behind a site's current status: a new or newly past entry if there is
    one, else the latest past entry. Pipeline projects have no timeline: their stage, note and
    sources stand in for it."""
    override = d.get("status_override")
    if override:
        return _entry(override) | {"source": _first_link(override)}
    tl = _timeline(d)
    past = [(k, t) for k, t in sorted(tl.items())
            if not (t.get("projected") or t.get("origin") == "compute-frontier" or t.get("superseded_by"))]
    fresh = [kt for kt in past if kt[0] in new_dates]
    pick = (fresh or past or [None])[-1]
    if pick:
        return _entry(pick[1]) | {"source": _first_link(pick[1])}
    if d.get("stage") or d.get("note"):
        basis = "cited" if d.get("sources") else "observed"
        return {"date": d.get("stage_date") or d.get("as_of"), "text": clip(d.get("note") or d.get("stage") or ""),
                "basis": basis, "mark": MARK[basis], "projected": False, "source": _first_source(d)}
    return None


def _item(kind: str, sid: str | None, name: str, before, after, source: str | None = None, **extra) -> dict:
    it = {"kind": kind}
    if sid:
        it["id"] = sid
    it |= {"name": name, "before": before, "after": after}
    if source:
        it["source"] = source
    it.update({k: v for k, v in extra.items() if v is not None})
    return it


# ── Campuses and dossiers ─────────────────────────────────────────────────────

def _campus_brief(f: dict) -> dict:
    p = f.get("properties", {})
    return {k: p.get(k) for k in ("operator", "country", "status", "power_mw")}


def diff_campuses(old: Export, new: Export) -> list[dict]:
    items = []
    for sid in sorted(new.campuses.keys() - old.campuses.keys()):
        f = new.campuses[sid]
        items.append(_item("campus_new", sid, f["properties"].get("name") or sid, None, _campus_brief(f),
                           _first_source(new.dossier(sid))))
    for sid in sorted(old.campuses.keys() - new.campuses.keys()):
        f = old.campuses[sid]
        items.append(_item("campus_removed", sid, f["properties"].get("name") or sid, _campus_brief(f), None))
    for sid in sorted(old.campuses.keys() & new.campuses.keys()):
        items += diff_campus(sid, old, new)
    return items


def diff_campus(sid: str, old: Export, new: Export) -> list[dict]:
    fo, fn = old.campuses[sid], new.campuses[sid]
    name = fn["properties"].get("name") or sid
    do, dn = old.dossier(sid), new.dossier(sid)
    items = []

    co, cn = (fo.get("geometry") or {}).get("coordinates"), (fn.get("geometry") or {}).get("coordinates")
    if co and cn and _km(co, cn) > MOVE_KM:
        items.append(_item("campus_moved", sid, name, co[:2], cn[:2], km=round(_km(co, cn), 1)))

    # Timeline: new entries, projected entries that became past, changed numbers on an entry.
    to, tn = _timeline(do), _timeline(dn)
    new_dates, became_past = set(), set()
    for k in sorted(tn.keys() - to.keys()):
        if tn[k].get("superseded_by"):
            continue
        new_dates.add(k)
        items.append(_item("timeline_new", sid, name, None, _entry(tn[k]), _first_link(tn[k]), date=tn[k].get("date")))
    for k in sorted(tn.keys() & to.keys()):
        a, b = to[k], tn[k]
        if a.get("projected") and not b.get("projected") and not b.get("superseded_by"):
            became_past.add(k)
            items.append(_item("timeline_past", sid, name, "projected", _entry(b), _first_link(b), date=b.get("date")))
        for field, _ in ESTIMATES:
            if _changed(a.get(field), b.get(field)):
                items.append(_item("estimate", sid, name, a.get(field), b.get(field), _first_link(b),
                                   field=field, date=b.get("date"), delta=_delta(a.get(field), b.get(field))))

    # Status transitions, with the entry that caused it.
    so, sn = do.get("status") or fo["properties"].get("status"), dn.get("status") or fn["properties"].get("status")
    if so != sn:
        cause = _cause(dn, new_dates | became_past)
        items.append(_item("status", sid, name, so, sn, (cause or {}).pop("source", None) if cause else None,
                           entry=cause))

    # Campus-level estimates (the current figures the dossier headlines).
    for field, _ in ESTIMATES:
        a, b = do.get(field), dn.get(field)
        if _changed(a, b):
            items.append(_item("estimate", sid, name, a, b, field=field, delta=_delta(a, b)))

    items += diff_links(sid, name, do, dn)
    items += diff_surroundings(sid, name, do, dn)
    return items


def _links(d: dict) -> dict[tuple, dict]:
    out = {}
    for role in ("owners", "users"):
        for x in d.get(role) or []:
            if x.get("name"):
                out[(role[:-1], x["name"])] = {"evidence": x.get("confidence") or "unrated", "source": None}
    for r in d.get("reported_users") or []:
        if r.get("company"):
            src = (r.get("sources") or [{}])[0].get("url")
            out[(f"reported {r.get('role') or 'user'}", r["company"])] = {
                "evidence": r.get("evidence"), "strength": r.get("strength"),
                "disputed": bool(r.get("disputed")), "note": clip(r.get("note") or ""), "source": src}
    return out


def diff_links(sid: str, name: str, do: dict, dn: dict) -> list[dict]:
    lo, ln = _links(do), _links(dn)
    items = []
    for key in sorted(ln.keys() - lo.keys()):
        role, company = key
        v = ln[key]
        items.append(_item("link_new", sid, name, None, {"company": company, "role": role, "evidence": v["evidence"]},
                           v.get("source"), field=role))
        if v.get("disputed"):
            items.append(_item("dispute", sid, name, None, {"company": company, "role": role, "note": v.get("note")},
                               v.get("source"), field=role))
    for key in sorted(lo.keys() - ln.keys()):
        role, company = key
        items.append(_item("link_removed", sid, name, {"company": company, "role": role, "evidence": lo[key]["evidence"]},
                           None, field=role))
    for key in sorted(lo.keys() & ln.keys()):
        role, company = key
        a, b = lo[key], ln[key]
        if (a.get("evidence"), a.get("strength")) != (b.get("evidence"), b.get("strength")):
            ev = lambda v: v["evidence"] + (f" ({v['strength']})" if v.get("strength") else "")   # noqa: E731
            items.append(_item("link_evidence", sid, name, ev(a), ev(b), b.get("source"), field=role, company=company))
        if b.get("disputed") and not a.get("disputed"):
            items.append(_item("dispute", sid, name, None, {"company": company, "role": role, "note": b.get("note")},
                               b.get("source"), field=role))
    return items


def diff_surroundings(sid: str, name: str, do: dict, dn: dict) -> list[dict]:
    so, sn = do.get("surroundings") or {}, dn.get("surroundings") or {}
    items = []
    key = lambda f: f.get("registry_id") or f"{f.get('name')}|{f.get('street')}"   # noqa: E731
    ao = {key(f) for f in ((so.get("air") or {}).get("facilities") or [])}
    for f in (sn.get("air") or {}).get("facilities") or []:
        # A campus with no air data last time gets its first fetch, not a run of "new permits".
        if so.get("air") and key(f) not in ao:
            items.append(_item("air_permit", sid, name, None,
                               {k: f.get(k) for k in ("name", "city", "km", "flag", "class", "status")}))
    yo = {y.get("year") for y in ((so.get("no2") or {}).get("years") or [])}
    for y in (sn.get("no2") or {}).get("years") or []:
        # A campus's first NO2 fetch is a backfill, not news. After that, a new year counts only
        # when the campus stands out from its ring: a small excess is roads and industry, a big one
        # points to a local source such as on-site turbines.
        if yo and y.get("year") not in yo and (y.get("excess_pct") or 0) >= NO2_EXCESS_PCT:
            items.append(_item("no2_year", sid, name, None, {"year": y.get("year"), "excess_pct": y.get("excess_pct")},
                               date=str(y.get("year"))))
    # Two-week alerts: news when one starts or stops, not when a campus is first measured.
    no, nn = do.get("no2") or {}, dn.get("no2") or {}
    if no.get("status") in ("none", "single", "small", "sustained", "review") and nn.get("status") == "sustained":
        # A reviewer may have put it down to something else, or to nothing certain: that goes along.
        verdict = {"verdict": v} if (v := (nn.get("review") or {}).get("verdict")) else {}
        if no.get("status") != "sustained" or no.get("onset") != nn.get("onset"):
            items.append(_item("no2_alert", sid, name, None, {"onset": nn.get("onset"), "ongoing": nn.get("ongoing"), **verdict}, date=nn.get("onset")))
        elif no.get("ongoing") and not nn.get("ongoing"):
            items.append(_item("no2_alert", sid, name, "ongoing", {"onset": nn.get("onset"), "ongoing": False, **verdict}, date=nn.get("onset")))
        elif nn.get("ongoing") and not no.get("ongoing"):
            items.append(_item("no2_alert", sid, name, "eased", {"onset": nn.get("onset"), "ongoing": True, **verdict}, date=nn.get("onset")))
    return items


# ── Scalers ───────────────────────────────────────────────────────────────────

def _filed(quarters: list[dict]) -> str | None:
    """The latest quarter with a filed (SEC) figure."""
    qs = [q["q"] for q in quarters if not q.get("projected") and any(q.get(f) is not None for f, _ in SCALER_FIGURES)]
    return max(qs) if qs else None


def diff_scalers(old: Export, new: Export) -> list[dict]:
    items = []
    so, sn = old.scalers.get("scalers") or {}, new.scalers.get("scalers") or {}
    for name in sorted(sn.keys() & so.keys()):
        qo = {q["q"]: q for q in so[name].get("quarters") or [] if q.get("q")}
        qn = {q["q"]: q for q in sn[name].get("quarters") or [] if q.get("q")}
        fo, fnq = _filed(list(qo.values())), _filed(list(qn.values()))
        if fnq and fnq != fo and (fo is None or fnq > fo):
            q = qn[fnq]
            items.append(_item("scaler_quarter", None, name, fo, fnq, date=fnq,
                               figures={f: q.get(f) for f, _ in SCALER_FIGURES}))
        for qk in sorted(qo.keys() & qn.keys()):
            if qk == fnq and fnq != fo:
                continue   # the new quarter's figures are on its own item
            for f, _ in SCALER_FIGURES:
                a, b = qo[qk].get(f), qn[qk].get(f)
                if _changed(a, b):
                    items.append(_item("scaler_figure", None, name, a, b, field=f, date=qk, delta=_delta(a, b)))

    ro = {r["scaler"]: r for r in (old.scalers.get("scorecard") or {}).get("rows") or []}
    rn = {r["scaler"]: r for r in (new.scalers.get("scorecard") or {}).get("rows") or []}
    for name in sorted(rn, key=lambda n: rn[n].get("position") or 99):
        a, b = (ro.get(name) or {}).get("position"), rn[name].get("position")
        if a != b:
            items.append(_item("scorecard_rank", None, name, a, b, overall=rn[name].get("overall")))
    for name in sorted(ro.keys() - rn.keys()):
        items.append(_item("scorecard_rank", None, name, ro[name].get("position"), None))

    def metrics(s):
        sc = s.get("scorecard") or {}
        out = {m["key"]: m.get("label") for fam in sc.get("families") or [] for m in fam.get("metrics") or []}
        return out | {m["key"]: m.get("label") for m in sc.get("context") or []}
    mo, mn = metrics(old.scalers), metrics(new.scalers)
    if mo:   # a first export has nothing to compare against
        for k in sorted(mo.keys() | mn.keys()):
            if mo.get(k) != mn.get(k):
                items.append(_item("method", None, mn.get(k) or mo.get(k) or k, mo.get(k), mn.get(k), field=k))
    return items

BIG_FIVE = ("Microsoft", "Alphabet", "Amazon", "Meta", "Oracle")    # as in engine/scalers.py


def _cash_series(e: Export) -> dict[str, list[tuple[str, float, float]]]:
    """Filed (capex, operating cash flow) per quarter for each of the big five and their sum."""
    sc = e.scalers.get("scalers") or {}
    per = {n: {q["q"]: (q["capex_bn"], q["ocf_bn"]) for q in (sc.get(n) or {}).get("quarters") or []
               if q.get("q") and not q.get("projected") and q.get("capex_bn") is not None and q.get("ocf_bn") is not None}
           for n in BIG_FIVE}
    out = {n: [(q, *per[n][q]) for q in sorted(per[n])] for n in BIG_FIVE}
    common = sorted(set.intersection(*(set(v) for v in per.values())))
    out["Big five"] = [(q, sum(per[n][q][0] for n in BIG_FIVE), sum(per[n][q][1] for n in BIG_FIVE)) for q in common]
    return out


def diff_capex_cash(old: Export, new: Export) -> list[dict]:
    """A newly filed quarter where capex crosses operating cash flow, either way."""
    items = []
    so, sn = _cash_series(old), _cash_series(new)
    for name in ("Big five",) + BIG_FIVE:
        o, n = so.get(name) or [], sn.get(name) or []
        if len(n) < 2 or not o or n[-1][0] <= o[-1][0]:
            continue                       # no new quarter filed since the last export
        (pq, pc, po), (q, c, f) = n[-2], n[-1]
        if (c > f) != (pc > po):
            items.append(_item("capex_cash", None, name, {"q": pq, "capex_bn": round(pc, 2), "ocf_bn": round(po, 2)},
                               {"q": q, "capex_bn": round(c, 2), "ocf_bn": round(f, 2)}, date=q, over=c > f))
    return items


# ── Totals ────────────────────────────────────────────────────────────────────

def totals(e: Export) -> dict:
    op_mw = sum(float(f["properties"].get("power_mw") or 0) for f in e.campuses.values()
                if f["properties"].get("status") == "operational")
    h100e = sum(float(e.dossier(sid).get("h100e") or 0) for sid in e.campuses)
    return {"campuses": len(e.campuses), "operational_gw": round(op_mw / 1000, 2), "h100e": round(h100e)}


# ── Merged PRs ────────────────────────────────────────────────────────────────

_VIEW_TITLE = re.compile(r"^feat\((site|data)\)", re.I)


def merged_prs(since_ref: str) -> list[dict] | None:
    """PRs merged since the ref's commit date that carry `changelog` or a feat(site)/feat(data)
    title. None when git or gh isn't available."""
    try:
        when = subprocess.run(["git", "-C", str(Path(__file__).resolve().parents[1]), "log", "-1",
                               "--format=%cI", since_ref], capture_output=True,
                              text=True, check=True, timeout=30).stdout.strip()
        if not when:
            return None
        out = subprocess.run(["gh", "pr", "list", "--repo", REPO, "--state", "merged", "--limit", "200",
                              "--search", f"merged:>={when[:19]}", "--json", "number,title,url,labels,mergedAt"],
                             capture_output=True, text=True, check=True, timeout=60).stdout
        prs = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        why = (getattr(e, "stderr", None) or str(e) or e.__class__.__name__).strip().splitlines()[-1:]
        print(f"changes: skipping merged PRs ({' '.join(why)})", file=sys.stderr)
        return None
    keep = [p for p in prs if _VIEW_TITLE.match(p.get("title") or "")
            or any((lab.get("name") or "").lower() == "changelog" for lab in p.get("labels") or [])]
    keep.sort(key=lambda p: p.get("mergedAt") or "")
    return [_item("view", f"#{p['number']}", p.get("title") or "", None, p.get("mergedAt"), p.get("url"))
            for p in keep]


# ── A run ─────────────────────────────────────────────────────────────────────

def build_run(old: Export, new: Export, since_ref: str | None = None) -> dict:
    t_old, t_new = totals(old), totals(new)
    date = new.date or time.strftime("%Y-%m-%d", time.gmtime())
    if not old.campuses:
        # First publish: nothing to compare against, so every campus would read as "new". Record a
        # baseline with the totals instead; later runs list what changed against it.
        return {"date": date, "since": None, "baseline": True, "items": [],
                "totals": {**t_new, "change": {k: 0 for k in t_new}}}
    items = diff_campuses(old, new) + diff_capex_cash(old, new) + diff_scalers(old, new)
    if since_ref:
        items += merged_prs(since_ref) or []
    return {"date": date, "since": old.date,
            "items": items, "totals": {**t_new, "change": {k: round(t_new[k] - t_old[k], 2) for k in t_new}}}


def _as_baseline(r: dict) -> dict:
    """A run with no previous export (since: null) is a baseline, even if it predates the flag."""
    if r.get("since") is None and not r.get("baseline"):
        return {**r, "baseline": True, "items": [it for it in r.get("items") or [] if it.get("kind") == "view"]}
    return r


def _reworded(runs: list[dict], new: Export) -> list[dict]:
    """The log with our own research entries as they read now. The log keeps each entry's text, so
    without this a correction would reach the campus page but not the log, the feed or the email.
    A changed entry gets `reworded`, the date it changed. Epoch's entries stay as they were logged."""
    def current(it):
        """Our entry behind an item as the campus page has it now, or None when that isn't certain."""
        e = it.get("entry" if it["kind"] == "status" else "after")
        if not it.get("id") or not isinstance(e, dict) or e.get("origin") != "compute-frontier":
            return None
        d = new.dossier(it["id"])
        # Entries logged before research_id was kept are matched by date, if only one of ours has it.
        key = "research_id" if e.get("research_id") else "date"

        def match(entries):
            found = [t for t in entries if t.get("origin") == "compute-frontier" and t.get(key) == e.get(key)]
            return found[0] if len(found) == 1 else None
        if it["kind"] != "status":
            return match(d.get("timeline") or [])
        if d.get("status") != it.get("after"):
            return None         # the status itself has changed since, which is an item of its own
        # The claim behind a status is in status_override. One that supersedes a milestone is in the
        # timeline as well, and stays there when the override goes; only its id finds it there.
        return match([d.get("status_override") or {}]) or (match(d.get("timeline") or []) if key == "research_id" else None)

    def fix(it):
        t = current(it) if it.get("kind") in ("status", "timeline_new", "timeline_past") else None
        if not t:
            return it
        field = "entry" if it["kind"] == "status" else "after"
        was, now, link = it[field], _entry(t), _first_link(t) or it.get("source")
        full, logged = " ".join((t.get("status") or t.get("notes") or "").split()), was.get("text") or ""
        if not full:
            return it
        # The same words cut at another place aren't a correction.
        recut = logged.endswith(CUT) and full.startswith(uncut(logged))
        changed = (logged != now["text"] and not recut) or was.get("date") != now["date"] or it.get("source") != link
        if not changed and logged == now["text"]:
            return it
        out = {**it, field: {**was, **{k: now[k] for k in ("date", "text", "basis", "mark")}}}
        if link:
            out["source"] = link
        if "date" in it:
            out["date"] = now["date"]
        if changed:
            out["reworded"] = new.date
        return out
    return [{**r, "items": [fix(it) for it in r.get("items") or []]} for r in runs]


def history(old: Export, run: dict, new: Export | None = None) -> dict:
    runs = [_as_baseline(r) for r in old.history.get("runs") or []]
    if new:
        runs = _reworded(runs, new)
    if runs and runs[-1]["date"] == run["date"]:
        prior = runs.pop()
        items = prior["items"] + [item for item in run["items"] if item not in prior["items"]]
        change = {k: round(v + prior["totals"].get("change", {}).get(k, 0), 2)
                  for k, v in run["totals"]["change"].items()}
        run = {**run, "since": prior["since"], "items": items,
               "totals": {**run["totals"], "change": change}}
        if "kind" in run and prior.get("kind") == "weekly":
            run["kind"] = "weekly"      # one entry a day: the weekly run stays the weekly run
        if prior.get("baseline"):
            run["baseline"] = True
    runs.append(run)
    return {"updated": run["date"], "runs": runs[-KEEP_RUNS:]}


# ── Markdown ──────────────────────────────────────────────────────────────────

SECTIONS = (
    ("Campuses", ("campus_new", "campus_removed", "campus_moved")),
    ("Status", ("status",)),
    ("Timeline", ("timeline_new", "timeline_past", "estimate")),
    ("Owners and users", ("link_new", "link_removed", "link_evidence", "dispute")),
    ("Surroundings", ("air_permit", "no2_year", "no2_alert")),
    ("Scalers", ("capex_cash", "scaler_quarter", "scaler_figure", "scorecard_rank")),
    ("Methodology", ("method",)),
    ("What's new in the view", ("view",)),
)


def _num(field: str, v) -> str:
    if v is None:
        return "none"
    v = float(v)
    if field in ("h100e",):
        return f"{v / 1e6:.2f}M" if abs(v) >= 1e6 else f"{v / 1e3:.0f}k" if abs(v) >= 1e3 else f"{v:.0f}"
    if field.endswith("_bn"):
        return f"${v:,.2f}B"
    return f"{v:,.0f}"


def _signed(field: str, d) -> str:
    if d is None:
        return ""
    return f" ({'+' if d >= 0 else '−'}{_num(field, abs(d))})"


def _mark(e: dict) -> str:
    if e.get("origin") == "compute-frontier":
        return "Compute Frontier research"
    return f"{e.get('basis')}" + (f" `{e['mark']}`" if e.get("mark") else "")


def _link(text: str, url: str | None) -> str:
    return f"[{text}]({url})" if url else text


NO2_VERDICT = {"other-source": " (likely another source nearby)", "unclear": " (source unclear)"}


def line(it: dict) -> str:
    return _line(it) + (f" (updated {it['reworded']})" if it.get("reworded") else "")


def _line(it: dict) -> str:
    k, name, a, b, f = it["kind"], it.get("name"), it.get("before"), it.get("after"), it.get("field") or ""
    src = it.get("source")
    label = dict(ESTIMATES).get(f) or dict(SCALER_FIGURES).get(f) or f
    if k == "campus_new":
        return f"New campus: **{name}** ({', '.join(str(x) for x in (b.get('operator'), b.get('country'), b.get('status')) if x)}" \
               + (f", {_num('power_mw', b['power_mw'])} MW" if b.get("power_mw") else "") + ")" + (f" ({_link('source', src)})" if src else "")
    if k == "campus_removed":
        return f"Removed: **{name}** (was {a.get('status')})"
    if k == "campus_moved":
        return f"Moved: **{name}**, {it.get('km')} km"
    if k == "status":
        e = it.get("entry") or {}
        why = f": {e.get('date')} “{e.get('text')}” ({_mark(e)})" if e else ""
        return f"**{name}**: {a} → **{b}**{why}" + (f" ({_link('source', src)})" if src else "")
    if k in ("timeline_new", "timeline_past"):
        e = b or {}
        what = "new entry" if k == "timeline_new" else "projected entry now past"
        nums = ", ".join(f"{_num(fk, e.get(fk))} {lbl}" for fk, lbl in ESTIMATES[:2] if e.get(fk))
        return f"**{name}**, {what} {e.get('date')}" + (" (projected)" if e.get("projected") else "") \
               + f": “{e.get('text')}” ({_mark(e)})" + (f"; {nums}" if nums else "") + (f" ({_link('source', src)})" if src else "")
    if k == "estimate":
        where = f" (entry {it['date']})" if it.get("date") else ""
        return f"**{name}** {label}{where}: {_num(f, a)} → {_num(f, b)}{_signed(f, it.get('delta'))}"
    if k == "link_new":
        return f"**{name}**: new {b['role']} {b['company']} ({b['evidence']})" + (f" ({_link('source', src)})" if src else "")
    if k == "link_removed":
        return f"**{name}**: {a['role']} {a['company']} removed"
    if k == "link_evidence":
        return f"**{name}**: {f} {it.get('company')} evidence {a} → {b}"
    if k == "dispute":
        return f"**{name}**: {b['role']} {b['company']} is disputed: {b.get('note')}" + (f" ({_link('source', src)})" if src else "")
    if k == "air_permit":
        return f"**{name}**: new air permit nearby, {b.get('name')} ({b.get('km')} km" + (f", {b['flag']}" if b.get("flag") else "") + ")"
    if k == "no2_year":
        return f"**{name}**: NO₂ for {b.get('year')}" + (f", {b['excess_pct']:+.1f}% over background" if b.get("excess_pct") is not None else "")
    if k == "no2_alert":
        why = NO2_VERDICT.get(b.get("verdict"), "")
        if b.get("ongoing"):
            return f"**{name}**: satellite NO₂ is up" + (f" again, in a rise that began {b.get('onset')}" if a else f" since {b.get('onset')}") + why
        return f"**{name}**: satellite NO₂ " + (f"rise that began {b.get('onset')} has eased" if a else f"rose from {b.get('onset')}, since eased") + why
    if k == "capex_cash":
        how = "above" if it.get("over") else "back below"
        return (f"**{name}**: capex went {how} operating cash flow in {b['q']}, ${b['capex_bn']:.1f}B vs ${b['ocf_bn']:.1f}B "
                f"(was ${a['capex_bn']:.1f}B vs ${a['ocf_bn']:.1f}B in {a['q']})")
    if k == "scaler_quarter":
        figs = ", ".join(f"{lbl} {_num(fk, it['figures'][fk])}" for fk, lbl in SCALER_FIGURES if (it.get("figures") or {}).get(fk) is not None)
        return f"**{name}** filed {b}" + (f" (last {a})" if a else "") + (f": {figs}" if figs else "")
    if k == "scaler_figure":
        figure = f"**{name}** {it.get('date')} {label}"
        if b is None:
            return f"{figure} is unavailable in this export (previously {_num(f, a)})"
        if a is None:
            return f"{figure} is now available at {_num(f, b)}"
        return f"{figure}: {_num(f, a)} → {_num(f, b)}{_signed(f, it.get('delta'))}"
    if k == "scorecard_rank":
        if b is None:
            return f"**{name}** left the scorecard (was #{a})"
        return f"**{name}** scorecard " + (f"#{a} → **#{b}**" if a is not None else f"enters at **#{b}**")
    if k == "method":
        if a is None:
            return f"Scorecard metric added: {b}"
        if b is None:
            return f"Scorecard metric removed: {a}"
        return f"Scorecard metric relabelled: {a} → {b}"
    if k == "view":
        return f"{_link(it.get('id', ''), src)} {name}"
    return f"{k}: {name}: {a} → {b}"


def markdown(run: dict) -> str:
    t = run["totals"]
    ch = t.get("change") or {}
    sign = lambda v, fmt: ("+" if v >= 0 else "−") + fmt.format(abs(v))   # noqa: E731
    tot = (f"**Totals:** {t['campuses']} campuses ({sign(ch.get('campuses', 0), '{:.0f}')}), "
           f"{t['operational_gw']:.2f} GW operational ({sign(ch.get('operational_gw', 0), '{:.2f}')}), "
           f"{t['h100e'] / 1e6:.2f}M H100e ({sign(ch.get('h100e', 0) / 1e6, '{:.2f}')}M)")
    out = [f"## Compute Frontier changes, {run['date']}", ""]
    if run.get("baseline"):
        return "\n".join(out + [f"First publish: {t['campuses']} campuses, {t['operational_gw']:.2f} GW operational, "
                                 f"{t['h100e'] / 1e6:.2f}M H100e. Later runs list what changed against this one.", ""]) + "\n"
    data_items = [it for it in run["items"] if it["kind"] != "view"]
    if not data_items:
        out += [f"No changes since {run.get('since') or 'the last run'}.", ""]
    for title, kinds in SECTIONS:
        rows = [it for it in run["items"] if it["kind"] in kinds]
        if rows:
            out += [f"### {title}", ""] + [f"- {line(it)}" for it in rows] + [""]
    out += [tot, "", "Basis marks: cited (no mark), `**` inferred by Epoch, `†` observed (usually imagery)."]
    return "\n".join(out) + "\n"


# ── RSS ───────────────────────────────────────────────────────────────────────

def rss(hist: dict, site_url: str = SITE_URL) -> bytes:
    root = ET.Element("rss", version="2.0")
    ch = ET.SubElement(root, "channel")
    ET.SubElement(ch, "title").text = "Compute Frontier: what changed"
    ET.SubElement(ch, "link").text = site_url
    ET.SubElement(ch, "description").text = "Weekly change log of the AI compute build-out: campuses, status, owners, scalers."
    ET.SubElement(ch, "language").text = "en"
    runs = list(reversed(hist.get("runs") or []))
    if runs:
        ET.SubElement(ch, "lastBuildDate").text = _rfc822(runs[0]["date"])
    for r in runs:
        it = ET.SubElement(ch, "item")
        n = len([x for x in r.get("items") or [] if x["kind"] != "view"])
        ET.SubElement(it, "title").text = (f"First publish {r['date']}: {(r.get('totals') or {}).get('campuses', '?')} campuses"
                                           if r.get("baseline") else
                                           f"Changes {r['date']}: " + (f"{n} change{'s' * (n != 1)}" if n else "no changes"))
        ET.SubElement(it, "link").text = site_url
        ET.SubElement(it, "guid", isPermaLink="false").text = f"compute-atlas-changes-{r['date']}"
        ET.SubElement(it, "pubDate").text = _rfc822(r["date"])
        ET.SubElement(it, "description").text = markdown(r)
    ET.indent(root)
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n"


def _rfc822(day: str) -> str:
    try:
        d = datetime.strptime(day[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        d = datetime.now(timezone.utc)
    return format_datetime(d)


# ── CLI ───────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m engine.changes", description=__doc__.split("\n\n")[0])
    ap.add_argument("--new", required=True, type=Path, help="this run's export (changes.json and changes.xml go here)")
    ap.add_argument("--old", required=True, type=Path, help="the last published export (its changes.json is the history)")
    ap.add_argument("--since-ref", help="git ref of the last published run, to list PRs merged since")
    ap.add_argument("--kind", help="what started this run (weekly, sec or manual), kept in the log for engine/newsletter.py")
    ap.add_argument("--site-url", default=SITE_URL, help="link for the RSS channel and items")
    args = ap.parse_args(argv)
    if not (args.new / "campuses.json").exists():
        ap.error(f"{args.new} has no campuses.json")
    old, new = Export(args.old), Export(args.new)
    run = build_run(old, new, args.since_ref)
    if args.kind:
        run["kind"] = args.kind
    hist = history(old, run, new)
    (args.new / "changes.json").write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":"), default=str))
    (args.new / "changes.xml").write_bytes(rss(hist, args.site_url))
    sys.stdout.write(markdown(hist["runs"][-1]))


if __name__ == "__main__":
    main()
