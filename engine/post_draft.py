"""A short "what moved this week" post draft from the change log (issue #50).

    python -m engine.post_draft --changes data/next/changes.json [--site-url URL]

Reads `changes.json` (written by engine/changes.py), takes the latest run and prints a Markdown
draft for a weekly post: the headline counts, up to five notable items with campus links, and a
short version that fits a 280-character post. A week with nothing notable prints "Nothing
notable this week", and so does a first publish (a run marked `"baseline": true`, or one with no
earlier run to compare against), where every campus is "new" only because the log starts there.

The draft is for a person to edit and post by hand. Numbers are copied from the run; basis marks
(cited, `**` inferred, `†` observed) and "reported" evidence are kept so the post doesn't
overstate them. Standard library only, so the refresh workflow can run it without the engine's
dependencies.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .wording import clip, day, plain_name

SITE_URL = "https://bgeier.github.io/compute-frontier"
MAX_ITEMS = 5
MIN_SCORE = 20


def campus_url(site_url: str, site_id: str) -> str:
    """'epoch:meta-hyperion' -> <site>/site/epoch/meta-hyperion/ ('/' in a slug becomes '_')."""
    source, slug = site_id.split(":", 1)
    return f"{site_url.rstrip('/')}/site/{source}/{slug.replace('/', '_')}/"


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _mw(v) -> str:
    return f"{_f(v):,.0f} MW"


def _basis(e: dict | None) -> str:
    if not e:
        return ""
    if e.get("origin") == "compute-frontier":
        return " (Compute Frontier research)"
    b = e.get("basis") or "observed"
    mark = {"inferred": " `**`", "observed": " `†`"}.get(b, "")
    return f" ({b}{mark})"


def notable(it: dict) -> tuple[float, str] | None:
    """(score, sentence) for an item worth a line in a post, else None."""
    k, a, b = it.get("kind"), it.get("before"), it.get("after")
    name = it.get("name") or it.get("id") or "?"
    if k == "status":
        e = it.get("entry") or {}
        mw = _f(e.get("power_mw"))
        s = 100 + (50 if b == "operational" else 0) + min(mw, 2000) / 20
        detail = f". {clip(e['text'])}" if e.get("origin") == "compute-frontier" and e.get("text") else ""
        return s, f"{name}: status is now {b}, was {a}" + (f", {_mw(mw)}" if mw else "") + detail + _basis(e)
    if k == "campus_new":
        b = b or {}
        mw = _f(b.get("power_mw"))
        what = ", ".join(str(x) for x in (b.get("operator"), b.get("country"), b.get("status")) if x)
        return 50 + min(mw, 2000) / 20, f"New on the map: {name} ({what}" + (f", {_mw(mw)}" if mw else "") + ")"
    if k == "campus_removed":
        return 40, f"Removed: {name} (was {(a or {}).get('status')})"
    if k == "estimate" and it.get("field") == "power_mw" and not it.get("date"):
        d = _f(it.get("delta"))
        if abs(d) < 50:
            return None
        if str(it.get("id")).startswith("epoch:"):
            what = f"Epoch AI {'raised' if d >= 0 else 'cut'} its power estimate"
        else:                                   # may be a figure the developer or a filing stated
            what = "the power we list changed"
        return 40 + min(abs(d), 2000) / 20, f"{name}: {what} from {_mw(a)} to {_mw(b)}"
    if k == "timeline_past":
        e = b or {}
        return 30 + min(_f(e.get("power_mw")), 2000) / 50, \
            f"{name}: the date Epoch AI projected, {day(e.get('date'))}, has passed. Its entry for that date: “{clip(e.get('text') or '')}”{_basis(e)}"
    if k == "timeline_new":
        e = b or {}
        if e.get("projected"):
            return None
        return 22, f"{name}: new timeline entry for {day(e.get('date'))}: “{clip(e.get('text') or '')}”{_basis(e)}"
    if k == "link_new":
        b = b or {}
        reported = str(b.get("role", "")).startswith("reported")
        ev = b.get("evidence") or "unrated"
        role = str(b.get("role", "")).replace("reported ", "")
        return (25 if reported else 30), f"{name}: {b.get('company')} added as {role}" + \
            (f" (reported, {ev})" if reported else f" ({ev})")
    if k == "dispute":
        b = b or {}
        return 35, f"{name}: the operator denies {b.get('company')} as {str(b.get('role', '')).replace('reported ', '')} (reported link, disputed)"
    if k == "air_permit":
        b = b or {}
        if b.get("flag") not in ("power plant", "data center"):
            return None
        return 30, f"{name}: the EPA now lists an air permit for {plain_name(b.get('name'))}, a {b.get('flag')} {b.get('km')} km away"
    if k == "no2_year":
        b = b or {}
        if _f(b.get("excess_pct")) <= 10:
            return None
        return 15, f"{name}: NO₂ for {b.get('year')} is {_f(b.get('excess_pct')):+.1f}% over the surrounding ring"
    if k == "no2_alert":                         # a public build only has the reviewed ones
        b = b or {}
        if b.get("verdict") == "other-source":   # not news about this campus
            return None
        if not a and not b.get("ongoing"):       # over before it was first shown, such as after a late review
            return None
        why = " (source unclear)" if b.get("verdict") != "campus" else ""
        if b.get("ongoing"):
            return 45, f"{name}: satellite NO₂ is up " + ("again, in a rise that began on" if a else "since") + f" {day(b.get('onset'))}{why}"
        return 30, f"{name}: the satellite NO₂ rise that began on {day(b.get('onset'))} has eased{why}"
    if k == "capex_cash":
        b, how = b or {}, "above" if it.get("over") else "back below"
        return (40 if name == "Big five" else 32), (f"{name}: capex went {how} operating cash flow in {b.get('q')} "
                                                    f"(${_f(b.get('capex_bn')):.1f}B vs ${_f(b.get('ocf_bn')):.1f}B, SEC filings)")
    if k == "scaler_quarter":
        return 20, f"{name} filed {b} with the SEC: capex, debt and leases updated"
    if k == "scorecard_rank" and b is not None and b <= 3 and a != b:
        return 12, f"{name} " + (f"moves to #{b} on the scorecard (was #{a})" if a else f"enters the scorecard at #{b}")
    return None


def draft(changes: dict, site_url: str = SITE_URL) -> str:
    runs = changes.get("runs") or []
    if not runs:
        return "Nothing notable this week (the change log has no runs).\n"
    run = runs[-1]
    date = run.get("date") or changes.get("updated") or "?"
    t = run.get("totals") or {}
    ch = t.get("change") or {}
    first = bool(run.get("baseline")) or run.get("since") is None
    items = [it for it in run.get("items") or [] if it.get("kind") != "view"]

    def sgn(v, fmt):
        v = _f(v)
        return ("+" if v >= 0 else "−") + fmt.format(abs(v))

    totals = (f"{t.get('campuses', 0)} campuses, {_f(t.get('operational_gw')):.2f} GW operational, "
              f"{_f(t.get('h100e')) / 1e6:.2f}M H100e")
    out = [f"### Compute Frontier, week of {date}", ""]
    if first:
        out += [f"First publish: {totals}. Nothing notable this week: the change log starts here, "
                "so every campus counts as new.", "", f"Map: {site_url.rstrip('/')}/", ""]
        return "\n".join(out)

    out += [f"{len(items)} change{'s' * (len(items) != 1)} since {run.get('since')}. Now tracking {totals} "
            f"({sgn(ch.get('campuses'), '{:.0f}')} campus{'es' * (abs(_f(ch.get('campuses'))) != 1)},{sgn(ch.get('operational_gw'), '{:.2f}')} GW, "
            f"{sgn(_f(ch.get('h100e')) / 1e6, '{:.2f}')}M H100e).", ""]
    picks = []
    for i, it in enumerate(items):
        n = notable(it)
        if n and n[0] >= MIN_SCORE:
            picks.append((n[0], i, n[1], it))
    picks.sort(key=lambda p: (-p[0], p[1]))
    if not picks:
        out += ["Nothing notable this week.", ""]
        return "\n".join(out)

    for _, _, text, it in picks[:MAX_ITEMS]:
        sid = it.get("id")
        link = f" {campus_url(site_url, sid)}" if sid and ":" in sid else ""
        source = it.get("source")
        entry = it.get("entry") or (it.get("after") if isinstance(it.get("after"), dict) else {})
        evidence = f" ([source]({source}))" if source and entry.get("origin") == "compute-frontier" else ""
        out.append(f"- {text}{link}{evidence}")
    if len(picks) > MAX_ITEMS:
        out.append(f"- …and {len(picks) - MAX_ITEMS} more in the change log")
    out += ["", f"Map: {site_url.rstrip('/')}/",
            "Marks: cited (none), `**` inferred by Epoch AI, `†` observed (usually imagery). "
            "Data: Epoch AI (CC BY 4.0), EIA, EPA, SEC.",
            ""]

    # A version for a 280-character post: the top item and the map link, marks spelled out only.
    top = picks[0][2].replace(" `**`", "").replace(" `†`", "")
    short = f"This week in the AI compute build-out: {top}."
    more = f" +{len(picks) - 1} more." if len(picks) > 1 else ""
    tail = f" {site_url.rstrip('/')}/"
    room = 280 - len(more) - len(tail)
    if len(short) > room:
        short = short[: room - 1].rstrip() + "…"
    out += ["Short version (≤280 characters):", "", "> " + short + more + tail, ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m engine.post_draft", description=__doc__.split("\n\n")[0])
    ap.add_argument("--changes", required=True, type=Path, help="a changes.json written by engine/changes.py")
    ap.add_argument("--site-url", default=SITE_URL, help="base URL of the site, for campus links")
    args = ap.parse_args(argv)
    try:
        changes = json.loads(args.changes.read_text())
    except (OSError, ValueError) as e:
        ap.error(f"can't read {args.changes}: {e}")
    sys.stdout.write(draft(changes, args.site_url))


if __name__ == "__main__":
    main()
