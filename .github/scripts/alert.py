"""Refresh alerts as GitHub issues labelled `refresh` (issue #20). Stdlib only; talks to GitHub with `gh`.

    python3 .github/scripts/alert.py --checks <checks.md> --status <published/status.json>

Three kinds of issue, at most one open of each:
- run failed: opened (or commented on) when the export failed or the checks blocked publishing,
  with the checks' Markdown and the run link; closed when a later run publishes.
- Earthdata token: opened 10 days before the JWT's `exp`; closed once a renewed token is in place.
  The token itself is never printed.
- stale sources: opened when a source in status.json `source_dates` is older than its interval
  (docs/SPIKE-data-sources.md, plus a few days' grace); closed when all are fresh again.

Environment: GH_TOKEN, RUN_URL, EXPORT_OUTCOME, CHECKS_OUTCOME, PUBLISH_OUTCOME, COMMIT_OUTCOME,
EARTHDATA_TOKEN (optional).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import subprocess
from pathlib import Path

LABEL = "refresh"
FAILED = "Refresh: run failed or checks blocked publishing"
TOKEN = "Refresh: Earthdata token expires"
STALE = "Refresh: stale sources"
TOKEN_WARN_DAYS = 10
MAX_BODY = 60000

# Expected interval in days per status.json `source_dates` key (docs/SPIKE-data-sources.md),
# with grace for a late or skipped run. Sources refreshed only on new locations (water) are left out.
INTERVALS = {
    "epoch.json": 7 + 3,
    "epoch_map.json": 7 + 3,
    "surroundings/air.json": 7 + 3,
    "power/plants.json": 31 + 5,
    "surroundings/no2.json": 31 + 5,
    "no2 (latest window ends)": 16 + 6 + 7 + 5,   # half a month, the data lag, a weekly run, grace
    "osm (oldest region)": 31 + 5,     # monthly, a few regions per weekly run
}

RENEW_STEPS = """To renew:
1. Sign in at https://urs.earthdata.nasa.gov and open "Generate Token".
2. Generate a new token (they last 60 days).
3. Replace the repository secret `EARTHDATA_TOKEN` (Settings > Secrets and variables > Actions).
4. Run the refresh workflow by hand (Actions > refresh > Run workflow); this issue closes on its own."""


def gh(*args: str, body: str | None = None) -> str:
    r = subprocess.run(["gh", *args], input=body, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1] if len(args) > 1 else ''} failed: {r.stderr.strip()}")
    return r.stdout


def open_issues() -> list[dict]:
    return json.loads(gh("issue", "list", "--label", LABEL, "--state", "open",
                         "--limit", "100", "--json", "number,title"))


def find(issues: list[dict], prefix: str) -> dict | None:
    return next((i for i in issues if i["title"].startswith(prefix)), None)


def ensure_label() -> None:
    try:
        gh("label", "create", LABEL, "--color", "d93f0b",
           "--description", "Automated data refresh needs attention")
    except RuntimeError:
        pass   # already exists


def clip(text: str) -> str:
    return text if len(text) <= MAX_BODY else text[:MAX_BODY] + "\n\n(truncated; see the run)"


def raise_issue(issues: list[dict], prefix: str, title: str, body: str, comment: bool) -> None:
    cur = find(issues, prefix)
    if cur is None:
        ensure_label()
        gh("issue", "create", "--title", title, "--label", LABEL, "--body-file", "-", body=clip(body))
        print(f"opened: {title}")
    elif comment:
        gh("issue", "comment", str(cur["number"]), "--body-file", "-", body=clip(body))
        print(f"commented on #{cur['number']}")
    else:
        gh("issue", "edit", str(cur["number"]), "--title", title, "--body-file", "-", body=clip(body))
        print(f"updated #{cur['number']}")


def resolve(issues: list[dict], prefix: str, note: str) -> None:
    cur = find(issues, prefix)
    if cur is not None:
        gh("issue", "close", str(cur["number"]), "--comment", note)
        print(f"closed #{cur['number']}")


def run_alert(issues: list[dict], checks_md: Path, run_url: str) -> None:
    published = os.environ.get("PUBLISH_OUTCOME") == "success"
    committed = os.environ.get("COMMIT_OUTCOME") in ("success", "skipped")
    if published and committed:
        resolve(issues, FAILED, f"Fixed: this run published. {run_url}")
        return
    summary = checks_md.read_text() if checks_md.exists() else "(the checks did not run)"
    body = (f"The refresh did not publish; the site keeps the last good data.\n\n"
            f"- Run: {run_url}\n"
            f"- Export: {os.environ.get('EXPORT_OUTCOME') or 'not run'}\n"
            f"- Checks: {os.environ.get('CHECKS_OUTCOME') or 'not run'}\n"
            f"- Publish: {os.environ.get('PUBLISH_OUTCOME') or 'not run'}\n"
            f"- Commit to data: {os.environ.get('COMMIT_OUTCOME') or 'not run'}\n\n"
            f"## Job summary\n\n{summary}")
    raise_issue(issues, FAILED, FAILED, body, comment=True)


def token_expiry(token: str) -> dt.datetime | None:
    """The JWT's `exp` claim, read without verifying the signature (and without printing it)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return dt.datetime.fromtimestamp(int(claims["exp"]), dt.timezone.utc)
    except (IndexError, ValueError, KeyError, TypeError):
        return None


def token_alert(issues: list[dict], now: dt.datetime) -> None:
    token = os.environ.get("EARTHDATA_TOKEN", "").strip()
    if not token:
        print("EARTHDATA_TOKEN is not set: NO2 will not refresh")
        return
    exp = token_expiry(token)
    del token
    if exp is None:
        print("could not read the Earthdata token's expiry (not a JWT?)")
        return
    days = (exp - now).total_seconds() / 86400
    if days > TOKEN_WARN_DAYS:
        resolve(issues, TOKEN, f"A token valid until {exp:%Y-%m-%d} is in place.")
        return
    when = "has expired" if days <= 0 else f"expires in {int(days)} days"
    title = f"{TOKEN} on {exp:%Y-%m-%d}"
    body = f"The Earthdata token in the `EARTHDATA_TOKEN` secret {when} ({exp:%Y-%m-%d %H:%M} UTC).\n\n{RENEW_STEPS}"
    raise_issue(issues, TOKEN, title, body, comment=False)


def stale_alert(issues: list[dict], status_path: Path, now: dt.datetime, run_url: str) -> None:
    if not status_path.exists():
        print(f"no {status_path}: skipping the staleness check")
        return
    dates = json.loads(status_path.read_text()).get("source_dates") or {}
    stale = []
    for name, limit in INTERVALS.items():
        if name not in dates:
            continue
        age = (now.date() - dt.date.fromisoformat(dates[name])).days
        if age > limit:
            stale.append(f"| `{name}` | {dates[name]} | {age} | {limit} |")
    if not stale:
        resolve(issues, STALE, f"All sources are within their interval. {run_url}")
        return
    body = ("These sources are older than their refresh interval (docs/SPIKE-data-sources.md). "
            "Look at the refresh logs for that source.\n\n"
            "| Source | Last fetched | Age (days) | Limit (days) |\n|---|---|---|---|\n"
            + "\n".join(stale) + f"\n\nLast checked: {run_url}")
    raise_issue(issues, STALE, STALE, body, comment=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checks", type=Path, required=True)
    ap.add_argument("--status", type=Path, required=True)
    args = ap.parse_args()
    run_url = os.environ.get("RUN_URL", "")
    now = dt.datetime.now(dt.timezone.utc)
    issues = open_issues()
    errors = []
    for fn in (lambda: run_alert(issues, args.checks, run_url),
               lambda: token_alert(issues, now),
               lambda: stale_alert(issues, args.status, now, run_url)):
        try:
            fn()
        except Exception as e:    # one alert failing shouldn't hide the others
            errors.append(str(e))
            print(f"alert error: {e}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
