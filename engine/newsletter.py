"""The Monday email: turn the week's change log into a draft at Buttondown.

    python -m engine.newsletter --changes data/published/changes.json            # print it, send nothing
    python -m engine.newsletter --changes data/published/changes.json --create   # save it as a draft

It only ever creates drafts. A person reads the draft at buttondown.com and sends it, because the
email names companies and can't be corrected once it is out. --create needs BUTTONDOWN_API_KEY and
does nothing without it. A week with nothing notable makes no draft. Running it again in the same
week makes no second draft. A correction to one of our own entries goes in the next email, marked with
its date, even if the entry was in an earlier one.

The items and their order come from post_draft.notable. Their text comes from public sources
anyone can edit, so it is escaped: Buttondown reads Markdown, HTML and {{ template tags }}.
Standard library only, so the refresh workflow can run it without the engine's dependencies.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .post_draft import MAX_ITEMS, MIN_SCORE, SITE_URL, campus_url, notable
from .wording import day as plain_day

API = "https://api.buttondown.com/v1/emails"
API_VERSION = "2026-11-10"
MAX_TEXT = 600


def _week(iso: str) -> tuple[int, int]:
    return tuple(dt.date.fromisoformat(iso).isocalendar()[:2])


def week_runs(runs: list[dict]) -> list[dict]:
    """The runs since the last weekly one. Only weekly runs make an email, but the refresh also runs in
    filing season and by hand, so the newest run alone could miss most of the week, and a week whose
    Monday run failed has to wait for the next email. Entries from before `kind` was recorded count
    as weekly when they are the first of their week. (Several runs on one day share an entry, so what
    a second run adds on a Monday after the email was drafted is only in the change log.)"""
    if not runs:
        return []
    this = _week(runs[-1]["date"])
    start = 0
    for i, r in enumerate(runs):
        first = i == 0 or _week(runs[i - 1]["date"]) != _week(r["date"])
        if _week(r["date"]) != this and (r.get("kind") == "weekly" or ("kind" not in r and first)):
            start = i + 1
    return runs[start:]


def _esc(text: str) -> str:
    """Plain text for a Markdown email: no formatting, HTML, links or template tags get through."""
    text = re.sub(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.|mailto:)\S+|\S+@\S+\.\w+|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/\S*", "(link removed)", " ".join(str(text).split()))
    text = text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1].rstrip() + "…"
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("{", "&#123;").replace("}", "&#125;")
    return re.sub(r"([\\`*_\[\]#|~!])", r"\\\1", text)


def _url(u) -> str | None:
    """A source link, if it is a plain web address that can't break out of the Markdown link."""
    u = str(u or "")
    return u if re.fullmatch(r"https?://[^\s<>()\[\]{}\"'\\]+", u) else None


def _totals(power: dict | None) -> list[str]:
    """The power totals the site shows (status.json). The change log's own total counts differently, so
    it would contradict the map."""
    mw = (power or {}).get("mw") or {}
    if not all(isinstance(mw.get(k), (int, float)) for k in ("operational", "building", "planned")):
        return []
    n = len(power.get("companies") or [])
    return [f"**{mw['operational'] / 1000:.1f} GW** operational, **{mw['building'] / 1000:.1f} GW** building and "
            f"**{mw['planned'] / 1000:.1f} GW** planned at the AI campuses of the {n} companies we track.", ""]


def compose(changes: dict, site_url: str = SITE_URL, power: dict | None = None) -> tuple[str, str] | None:
    """(subject, Markdown body), or None when the week has nothing worth an email."""
    log = changes.get("runs") or []
    runs = week_runs(log)
    picks, seen = [], set()
    # An entry of ours that was corrected since the last email comes first: readers had the old text.
    earlier = log[:len(log) - len(runs)]
    for run in reversed(earlier):
        for it in [] if run.get("baseline") else run.get("items") or []:
            n = notable(it) if (it.get("reworded") or "") > earlier[-1]["date"] else None
            if n and n[0] >= MIN_SCORE and n[1] not in seen:
                seen.add(n[1])
                picks.append((1000 + n[0], f"Update to an earlier item: {n[1]}", it))
    for run in reversed(runs):                      # newest first, so a repeated line keeps its latest place
        if run.get("baseline") or run.get("since") is None:
            continue                                # the first publish: everything only looks new
        for it in run.get("items") or []:
            n = notable(it)
            if n and n[0] >= MIN_SCORE and n[1] not in seen:
                seen.add(n[1])
                picks.append((n[0], n[1], it))
    if not picks:
        return None
    picks.sort(key=lambda p: -p[0])

    site = site_url.rstrip("/")
    date = dt.date.fromisocalendar(*_week(runs[-1]["date"]), 1)     # the Monday, so a late rerun keeps the subject
    day = f"{date.day} {date:%B %Y}"
    out = ["<!-- buttondown-editor-mode: plaintext -->",
           *_totals(power), "## What moved", ""]
    for _, text, it in picks[:MAX_ITEMS]:
        text = text.replace(" `**`", "").replace(" `†`", "")
        if it.get("reworded"):
            text += f" (updated {plain_day(it['reworded'])})"
        sid, entry = it.get("id"), it.get("entry") or (it.get("after") if isinstance(it.get("after"), dict) else {})
        links = []
        if sid and it.get("kind") != "campus_removed" and re.fullmatch(r"(epoch|planned|underwater):[\w./-]+", sid):
            links.append(f"[See the campus]({campus_url(site, sid)})")
        if (src := _url(it.get("source"))) and entry.get("origin") == "compute-frontier":
            links.append(f"[Source]({src})")
        out.append(f"- {_esc(text)}" + "".join(f" · {x}" for x in links))
    if len(picks) > MAX_ITEMS:
        out.append(f"- And {len(picks) - MAX_ITEMS} more in \"What moved\" on the map")
    out += ["", f"[Open the map]({site}/) · [How it works]({site}/methodology/) · "
            "[Send a correction](https://github.com/bgeier/compute-frontier/issues/new)", "",
            "“Cited” entries have a source, listed on the campus page; “inferred” ones are Epoch AI's estimate, and “observed” ones usually come "
            "from imagery. Data: Epoch AI (CC BY 4.0), EIA, EPA, SEC, NASA. Not investment advice.", ""]
    return f"What moved in AI data centers: week of {day}", "\n".join(out)


def request(subject: str, body: str, key: str, date: str) -> urllib.request.Request:
    """The call that saves the draft. The same week always sends the same idempotency key, so a rerun
    gets the first draft back instead of making another, even if that draft was deleted since."""
    week = "compute-frontier-email-%d-%d" % _week(date)
    return urllib.request.Request(API, method="POST", data=json.dumps({
        "subject": subject, "body": body, "status": "draft"}).encode(), headers={
        "Authorization": f"Token {key}", "Content-Type": "application/json", "X-API-Version": API_VERSION,
        "X-Idempotency-Key": str(uuid.uuid5(uuid.NAMESPACE_URL, week)), "User-Agent": "compute-frontier"})


def exists(subject: str, key: str, opener=urllib.request.urlopen) -> bool:
    """True when an email with this subject is already at Buttondown, in any state."""
    q = urllib.parse.urlencode({"subject": subject})       # no status filter: this API version lists them all
    r = urllib.request.Request(f"{API}?{q}", headers={"Authorization": f"Token {key}", "X-API-Version": API_VERSION,
                                                      "User-Agent": "compute-frontier"})
    with opener(r, timeout=30) as f:
        return any(e.get("subject") == subject for e in json.load(f).get("results") or [])


def create(subject: str, body: str, key: str, date: str, opener=urllib.request.urlopen) -> str:
    if exists(subject, key, opener):
        return "This week's email is already at Buttondown; nothing added."
    with opener(request(subject, body, key, date), timeout=30) as f:
        status = json.load(f).get("status")
    if status != "draft":
        raise RuntimeError(f"Buttondown answered with status {status!r} instead of a draft: check it now")
    return "Draft saved, now or earlier this week. Read it and send it at https://buttondown.com/emails"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m engine.newsletter", description=__doc__.split("\n\n")[0])
    ap.add_argument("--changes", required=True, type=Path, help="a changes.json written by engine/changes.py")
    ap.add_argument("--status", type=Path, help="the export's status.json, for the power totals")
    ap.add_argument("--site-url", default=SITE_URL)
    ap.add_argument("--create", action="store_true", help="save it as a draft at Buttondown (needs BUTTONDOWN_API_KEY)")
    a = ap.parse_args(argv)
    changes = json.loads(a.changes.read_text())
    power = json.loads(a.status.read_text()).get("power_totals") if a.status else None
    mail = compose(changes, a.site_url, power)
    if not mail:
        print("Nothing notable this week, so no email.")
        return 0
    print(f"Subject: {mail[0]}\n\n{mail[1]}")
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if not a.create:
        return 0
    if not key:
        print("BUTTONDOWN_API_KEY isn't set, so no draft was saved.")
        return 0
    if not re.fullmatch(r"[\w-]+", key):            # http.client would quote a malformed key in its error
        print("BUTTONDOWN_API_KEY has characters a key can't have, so no draft was saved.", file=sys.stderr)
        return 1
    try:
        print(create(*mail, key, changes["runs"][-1]["date"]))
    except urllib.error.HTTPError as e:             # its body explains the problem and never holds the key
        print(f"Buttondown refused the draft: HTTP {e.code} {e.read(500).decode(errors='replace')}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as e:
        print(f"No draft confirmed: {e if isinstance(e, RuntimeError) else type(e).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
