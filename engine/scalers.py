"""How fast each AI scaler is building, against how much it is spending and borrowing.

Two sources, joined by calendar quarter:
  build   Epoch AI's campus timelines, rolled up by owner: power online (MW), campuses with power,
          H100-equivalents and Epoch's estimated capital cost. Covers only the ~100 frontier
          campuses Epoch tracks, not a company's whole fleet; dates after today are projections.
  money   SEC EDGAR XBRL company facts (keyless, public): capex, debt, finance leases and interest
          per quarter, for the scalers that file with the SEC. Fiscal quarters are mapped to the
          calendar quarter they end in. Off-balance-sheet financing (joint ventures and SPVs, such
          as the one behind Meta's Hyperion) is not in these numbers.

Plus each scaler's environmental readings from engine/surroundings.py, per year, so they can be
read against its growth. Cached in runs/datacenters/scalers/. Filings are untrusted data.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, timedelta

import httpx

from . import datacenters as dc

log = logging.getLogger("atlas.scalers")

SEC = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"     # for the ticker
QUOTE = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=1d&interval=1d"  # as Osiris uses
DAY = 86400
WEEK = 7 * 86400
FIRST_QUARTER = (2022, 1)

# Scaler -> the Epoch owner names it builds as, and (for AI labs, which mostly rent) the Epoch user
# names it trains on. `cik` is set for companies that file with the SEC.
SCALERS: dict[str, dict] = {
    "Microsoft": {"cik": "0000789019", "owners": ["Microsoft"]},
    "Alphabet": {"cik": "0001652044", "owners": ["Google"]},
    "Amazon": {"cik": "0001018724", "owners": ["Amazon"]},
    "Meta": {"cik": "0001326801", "owners": ["Meta"]},
    "Oracle": {"cik": "0001341439", "owners": ["Oracle"]},
    "CoreWeave": {"cik": "0001769628", "owners": ["CoreWeave"]},
    "SpaceX / xAI": {"cik": "0001181412", "owners": ["SpaceXAI"], "aliases": ["SpaceX"]},   # public since 2026; capex includes rockets and Starlink
    "OpenAI": {"cik": None, "owners": ["OpenAI"], "users": ["OpenAI"]},
    "Anthropic": {"cik": None, "owners": ["Anthropic"], "users": ["Anthropic"]},
}

# Concepts, in order of preference. Each balance-sheet item is a list of alternatives; an
# alternative is a list of concepts summed at the same date.
CAPEX = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]
INTEREST = ["InterestExpenseNonoperating", "InterestExpense", "InterestExpenseDebt",
            "InterestPaidNet"]          # cash interest paid: the fallback for Meta, which doesn't tag expense quarterly
DEBT = [["LongTermDebt"], ["LongTermDebtNoncurrent", "LongTermDebtCurrent"],
        ["LongTermNotesAndLoans", "NotesPayableCurrent"],            # Oracle
        ["DebtLongtermAndShorttermCombinedAmount"], ["DebtInstrumentCarryingAmount"]]
LEASES = [["FinanceLeaseLiability"], ["FinanceLeaseLiabilityNoncurrent", "FinanceLeaseLiabilityCurrent"],
          ["FinanceLeaseLiabilityNoncurrent"]]
OCF = ["NetCashProvidedByUsedInOperatingActivities"]
SHARES = "WeightedAverageNumberOfDilutedSharesOutstanding"       # all share classes, unlike dei counts
CONCEPTS = sorted({c for alt in DEBT + LEASES for c in alt} | set(CAPEX) | set(INTEREST) | set(OCF) | {SHARES})


# Capex against operating cash flow for the five hyperscalers Epoch AI follows, checked against
# Epoch's trend forecast as each quarter is filed. Same SEC concepts as Epoch: cash capex
# (PP&E payments, Amazon's productive assets) without new finance leases, and operating cash flow.
BIG_FIVE = ["Microsoft", "Alphabet", "Amazon", "Meta", "Oracle"]
EPOCH_CROSSOVER = {
    "title": "Hyperscaler capex is on trend to outpace their cash inflows",
    "url": "https://epoch.ai/data-insights/hyperscaler-capex-vs-cash-flow",
    "published": "2026-06-16", "data_through": "2026Q1", "read": "2026-11-29",
    "forecast": {"Big five": "around 2026 Q3 (Q2 to Q4 depending on the fit window)",
                 "Oracle": "already crossed", "Amazon": "around mid-2026", "Alphabet": "around 2027 Q1",
                 "Meta": "around 2027 Q3", "Microsoft": "around 2028 Q3"},
}


def _cash_entity(series: list[tuple[str, float, float]]) -> dict:
    """Latest quarter, the run of quarters with capex above cash flow, and trailing-4 sums."""
    rows = [{"q": q, "capex_bn": c, "ocf_bn": o, "over": c > o} for q, c, o in series]
    out: dict = {"quarters": rows}
    if not rows:
        return out
    last = rows[-1]
    streak = 0
    for r in reversed(rows):
        if r["over"] != last["over"]:
            break
        streak += 1
    out |= {"latest": last["q"], "over": last["over"], "streak": streak,
            "since": rows[-streak]["q"], "quarters_over_last4": sum(r["over"] for r in rows[-4:])}
    if len(rows) >= 4:
        c4, o4 = sum(r["capex_bn"] for r in rows[-4:]), sum(r["ocf_bn"] for r in rows[-4:])
        out |= {"capex_ttm_bn": round(c4, 2), "ocf_ttm_bn": round(o4, 2), "over_ttm": c4 > o4}
    return out


def capex_vs_cash(scalers: dict) -> dict:
    per = {}
    for name in BIG_FIVE:
        qs = (scalers.get(name) or {}).get("quarters") or []
        per[name] = {r["q"]: (r["capex_bn"], r["ocf_bn"]) for r in qs
                     if not r.get("projected") and r.get("capex_bn") is not None and r.get("ocf_bn") is not None}
    entities = {name: _cash_entity([(q, *per[name][q]) for q in sorted(per[name])]) for name in BIG_FIVE}
    common = sorted(set.intersection(*(set(v) for v in per.values()))) if per else []
    entities = {"Big five": _cash_entity([(q, round(sum(per[n][q][0] for n in BIG_FIVE), 2),
                                           round(sum(per[n][q][1] for n in BIG_FIVE), 2)) for q in common])} | entities
    return {"companies": BIG_FIVE, "entities": entities, "epoch": EPOCH_CROSSOVER}


def _sec_file(name: str) -> str:
    return "scalers/sec-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + ".json"


def _q(d: date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def _quarter_end(y: int, q: int) -> date:
    return (date(y + (q == 4), 1 if q == 4 else 3 * q + 1, 1)) - timedelta(days=1)


def _quarters(until: date) -> list[tuple[str, date]]:
    out, (y, q) = [], FIRST_QUARTER
    while _quarter_end(y, q) <= until:
        out.append((f"{y}Q{q}", _quarter_end(y, q)))
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)
    return out


# ── SEC: quarterly series from company facts ──────────────────────────────────

def _facts(d: dict, concept: str) -> list[dict]:
    return d.get("facts", {}).get("us-gaap", {}).get(concept, {}).get("units", {}).get("USD", [])


def _latest(rows: list[dict]) -> dict:
    """One value per (start, end): the most recently filed (restatements win)."""
    out: dict = {}
    for r in rows:
        k = (r.get("start"), r["end"])
        if k not in out or r.get("filed", "") >= out[k].get("filed", ""):
            out[k] = r
    return out


def _flows(rows: list[dict]) -> dict[str, float]:
    """Quarterly amounts from 10-Q/10-K flows, which mix 3-month, year-to-date and annual spans.

    A quarter is either reported directly (~3 months) or the difference between two spans that
    start together and end ~3 months apart (e.g. 9 months minus 6 months, or a year minus 9).
    """
    by = _latest([r for r in rows if r.get("start")])
    spans = [(date.fromisoformat(s), date.fromisoformat(e), r["val"]) for (s, e), r in by.items()]
    out: dict[str, float] = {}
    for s, e, v in spans:
        if 80 <= (e - s).days <= 100:
            out[_q(e)] = v
    for s, e, v in spans:
        for s2, e2, v2 in spans:
            if s2 == s and 80 <= (e2 - e).days <= 100 and (e - s).days >= 80 and _q(e2) not in out:
                out[_q(e2)] = v2 - v
    return out


def _stock(d: dict, alternatives: list[list[str]]) -> dict[str, dict]:
    """Balance-sheet values per quarter end.

    Companies tag the same total differently, and sometimes switch. Use the alternative with the
    most recent and most complete quarterly series, then fill its gaps from other alternatives
    only where they agree with it (within 15% of its nearest value), so a per-instrument or
    annual-only field can't masquerade as the total.
    """
    year, quarter = FIRST_QUARTER
    since = date(year, 3 * (quarter - 1) + 1, 1).isoformat()
    series = {c: {e: r["val"] for (_, e), r in _latest([r for r in _facts(d, c) if not r.get("start")]).items()}
              for alt in alternatives for c in alt}
    alt_series = []
    for alt in alternatives:
        dates = [e for e in series[alt[0]] if e >= since]
        vals = {_q(date.fromisoformat(e)): {"usd": sum(series[c].get(e, 0) for c in alt),
                                             "concept": " + ".join(alt), "date": e} for e in sorted(dates)}
        if vals:
            alt_series.append((max(dates), len(vals), -alternatives.index(alt), vals))
    if not alt_series:
        return {}
    alt_series.sort(reverse=True)
    out = dict(alt_series[0][3])
    for *_, vals in alt_series[1:]:
        for q, v in vals.items():
            if q in out:
                continue
            near = min(out, key=lambda k: abs(int(k[:4]) * 4 + int(k[-1]) - int(q[:4]) * 4 - int(q[-1])))
            if abs(v["usd"] - out[near]["usd"]) <= 0.15 * abs(out[near]["usd"]):
                out[q] = v
    return out


def _flow(d: dict, concepts: list[str]) -> dict[str, float]:
    """The concept with the most recent quarterly data (companies switch capex tags over time)."""
    best: dict[str, float] = {}
    for c in concepts:
        f = _flows(_facts(d, c))
        if f and (not best or max(f) > max(best)):
            best = f
    return best


def _shares(sec: dict) -> float | None:
    rows = sec.get("facts", {}).get("us-gaap", {}).get(SHARES, {}).get("units", {}).get("shares", [])
    return max(rows, key=lambda r: (r["end"], r.get("filed", "")))["val"] if rows else None


async def _fetch_prices(c: httpx.AsyncClient) -> None:
    """Latest share price per filer, for debt / market cap (context only, never scored)."""
    prices = dc._read("scalers/prices.json", {})
    for name, s in SCALERS.items():
        sec = dc._read(_sec_file(name), None) if s["cik"] else None
        ticker = (sec or {}).get("ticker")
        if not ticker or time.time() - prices.get(name, {}).get("fetched_at", 0) < DAY:
            continue
        try:
            r = await c.get(QUOTE.format(ticker=ticker), headers={"User-Agent": "Mozilla/5.0"})
            meta = r.raise_for_status().json()["chart"]["result"][0]["meta"]
            prices[name] = {"ticker": ticker, "price": float(meta["regularMarketPrice"]),
                            "currency": meta.get("currency"), "fetched_at": time.time()}
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
            log.warning("price for %s failed: %s", ticker, e)
        await asyncio.sleep(0.5)
    dc._write("scalers/prices.json", prices)


async def _fetch_sec(c: httpx.AsyncClient) -> None:
    for name, s in SCALERS.items():
        if not s["cik"]:
            continue
        fname = _sec_file(name)
        if not dc._stale(fname):
            continue
        try:
            d = (await c.get(SEC.format(cik=s["cik"]))).raise_for_status().json()
            sub = (await c.get(SEC_SUBMISSIONS.format(cik=s["cik"]))).raise_for_status().json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("SEC facts for %s failed: %s", name, e)
            continue
        slim = {"entity": d.get("entityName"), "ticker": (sub.get("tickers") or [None])[0],
                "facts": {"us-gaap": {k: v for k, v in d.get("facts", {}).get("us-gaap", {}).items() if k in CONCEPTS}}}
        dc._write(fname, slim)
        log.info("SEC facts: %s", name)
        await asyncio.sleep(0.5)          # SEC asks for at most 10 requests/s


# ── Epoch: quarterly build-out per owner ──────────────────────────────────────

def _at(timeline: list[dict], d: date, key: str) -> float:
    v = 0.0
    for t in timeline:
        if t.get("date") and t["date"] <= d.isoformat() and t.get(key) is not None:
            v = t[key]
    return v or 0.0


def _build(owners: list[str] | None, quarters: list[tuple[str, date]],
           users: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Campuses a scaler owns, plus (for AI labs) campuses Epoch says it uses, confidently or likely."""
    sites = [dc.get(i) for i in dc.ids("epoch")]
    mine = [s for s in sites if s and (
        owners is None or any(o["name"] in owners for o in s.get("owners") or [])
        or any(u["name"] in (users or []) and u.get("confidence") in ("confident", "likely", None)
               for u in s.get("users") or []))]
    rows = []
    for label, end in quarters:
        mw = [_at(s.get("timeline") or [], end, "power_mw") for s in mine]
        rows.append({"q": label, "power_mw": round(sum(mw), 1), "campuses_online": sum(1 for x in mw if x > 0),
                     "h100e": round(sum(_at(s.get("timeline") or [], end, "h100e") for s in mine)),
                     "epoch_capex_bn": round(sum(_at(s.get("timeline") or [], end, "capex_usd_bn") for s in mine), 2)})
    return rows, mine


def _env(mine: list[dict]) -> list[dict]:
    """Per year: GW online, mean NO2 excess over the campuses measured, MW in high water stress."""
    from . import surroundings
    out = []
    for year in range(2019, date.today().year + 1):
        end = min(date(year, 12, 31), date.today())       # the current year so far, not projected
        gw, stressed, excess = 0.0, 0.0, []
        for s in mine:
            mw = _at(s.get("timeline") or [], end, "power_mw")
            sur = surroundings.for_site(s["id"])
            gw += mw / 1000
            if mw and (sur.get("water") or {}).get("stress", "").lower().startswith(("high", "extremely")):
                stressed += mw / 1000
            y = next((x for x in sur.get("no2", {}).get("years", []) if x["year"] == year), None)
            if y and y.get("excess_pct") is not None:
                excess.append(y["excess_pct"])
        out.append({"year": year, "gw_online": round(gw, 2), "gw_high_water_stress": round(stressed, 2),
                    "no2_excess_pct_mean": round(sum(excess) / len(excess), 1) if excess else None,
                    "no2_campuses": len(excess)})
    return out


# ── the summary the panel shows ───────────────────────────────────────────────

def _delta(rows: list[dict], key: str) -> None:
    prev = None
    for r in rows:
        v = r.get(key)
        r[f"{key}_qoq"] = None if v is None or prev is None else round(v - prev, 3)
        r[f"{key}_qoq_pct"] = None if v is None or not prev else round(100 * (v - prev) / abs(prev), 1)
        if v is not None:
            prev = v


def power_totals() -> dict:
    """Total site power (MW) of the SCALERS' campuses, by how far along it is; each campus counts once.

    operational  online today at Epoch campuses, by Epoch's timelines (sites still being built included)
    building     what Epoch still projects at campuses already under way, plus researched pipeline
                 projects under construction
    planned      Epoch campuses and pipeline projects where construction hasn't started
    paused       stalled sites, reported apart; cancelled ones are left out

    Uses the timelines' "Power (MW)", total facility power. An Epoch campus's own power_mw is IT power
    only, so the two don't add up. Pipeline projects count when a scaler is their confident or likely user.
    """
    today = date.today().isoformat()
    owners = {n for s in SCALERS.values() for n in s["owners"]}
    labs = {n for s in SCALERS.values() for n in s.get("users", [])}
    builders = owners | labs | {n for s in SCALERS.values() for n in s.get("aliases", [])}

    def used_by(s: dict, names: set[str]) -> bool:
        return any(u["name"] in names and u.get("confidence") in ("confident", "likely", None)
                   for u in s.get("users") or [])

    mw = {"operational": 0.0, "building": 0.0, "planned": 0.0, "paused": 0.0}
    n = dict.fromkeys(mw, 0)
    unknown, through = 0, today

    def add(key: str, value: float) -> None:
        if value > 0:
            mw[key] += value
            n[key] += 1

    for s in filter(None, map(dc.get, dc.ids("epoch"))):
        if s.get("status") == "cancelled" or not (
                any(o["name"] in owners for o in s.get("owners") or []) or used_by(s, labs)):
            continue
        steps = [t for t in s.get("timeline") or [] if t.get("date") and t.get("power_mw") is not None]
        now = _at(steps, date.today(), "power_mw")
        add("operational", now)
        if steps and steps[-1]["date"] > today and steps[-1]["power_mw"] > now:
            key = {"planned": "planned", "stalled": "paused"}.get(s.get("status"), "building")
            add(key, steps[-1]["power_mw"] - now)
            through = max(through, steps[-1]["date"])
    for s in filter(None, map(dc.get, dc.ids("pipeline"))):
        if s.get("status") == "cancelled" or not used_by(s, builders):
            continue
        if s.get("power_mw") is None:
            unknown += 1
            continue
        add({"under construction": "building", "stalled": "paused"}.get(s.get("status"), "planned"), s["power_mw"])
    return {"as_of": today, "companies": list(SCALERS), "mw": {k: round(v) for k, v in mw.items()},
            "sites": n, "sites_without_mw": unknown, "through": through[:4]}


def summary() -> dict:
    today = date.today()
    quarters = _quarters(_quarter_end(today.year + 2, 4))      # Epoch projects ~2 years out
    out = {"as_of": today.isoformat(), "current_q": _q(today), "scalers": {}}
    for name, s in [("All", {"cik": None, "owners": None})] + list(SCALERS.items()):
        rows, mine = _build(s["owners"], quarters, s.get("users"))
        sec = dc._read(_sec_file(name), None) if s["cik"] else None
        if sec:
            capex, interest, ocf = _flow(sec, CAPEX), _flow(sec, INTEREST), _flow(sec, OCF)
            debt, leases = _stock(sec, DEBT), _stock(sec, LEASES)
            for r in rows:
                q = r["q"]
                r["capex_bn"] = round(capex[q] / 1e9, 2) if q in capex else None
                r["interest_bn"] = round(interest[q] / 1e9, 3) if q in interest else None
                r["ocf_bn"] = round(ocf[q] / 1e9, 2) if q in ocf else None
                r["debt_bn"] = round(debt[q]["usd"] / 1e9, 2) if q in debt else None
                r["leases_bn"] = round(leases[q]["usd"] / 1e9, 2) if q in leases else None
                r["debt_concept"] = debt[q]["concept"] if q in debt else None
        last_lease, age = None, 0
        for r in rows:                     # some report leases only yearly: carry for up to 3 quarters
            if r.get("leases_bn") is not None:
                last_lease, age = r["leases_bn"], 0
            elif last_lease is not None and age < 3 and r.get("debt_bn") is not None:
                r["leases_bn"], r["leases_carried"] = last_lease, True
                age += 1
        for r in rows:
            d, l = r.get("debt_bn"), r.get("leases_bn")
            r["borrowed_bn"] = round((d or 0) + (l or 0), 2) if d is not None else None
        for k in ("power_mw", "campuses_online", "debt_bn", "leases_bn", "borrowed_bn", "capex_bn"):
            _delta(rows, k)
        for i, r in enumerate(rows):
            # Trailing four quarters, so one quiet quarter doesn't blow up a ratio.
            r["projected"] = r["q"] >= _q(today)          # a quarter not yet over is partly projected
            win = rows[max(0, i - 3): i + 1]
            if len(win) < 4:
                continue
            mw = sum(x["power_mw_qoq"] or 0 for x in win)
            capex = [x.get("capex_bn") for x in win]
            first, last = rows[i - 4].get("borrowed_bn") if i >= 4 else None, r.get("borrowed_bn")
            r["mw_added_ttm"] = round(mw, 1)
            if all(c is not None for c in capex):
                r["capex_ttm_bn"] = round(sum(capex), 2)
                r["mw_per_10bn_capex_ttm"] = round(10 * mw / sum(capex), 1) if sum(capex) > 0 else None
            if first is not None and last is not None:
                r["borrowed_ttm_bn"] = round(last - first, 2)
                r["mw_per_10bn_borrowed_ttm"] = round(10 * mw / (last - first), 1) if last - first > 1 else None
        out["scalers"][name] = {"sec": bool(sec), "entity": (sec or {}).get("entity"),
                                "campuses": len(mine), "campus_ids": [s["id"] for s in mine],
                                "quarters": rows, "environment": _env(mine)}
    out["scorecard"] = scorecard(out["scalers"])
    out["capex_vs_cash"] = capex_vs_cash(out["scalers"])
    return out


async def refresh() -> None:
    async with httpx.AsyncClient(timeout=120, follow_redirects=True, verify=dc.HTTPX_VERIFY,
                                 headers={"User-Agent": dc.SEC_UA}) as c:
        await _fetch_sec(c)
        if not dc.PUBLIC:            # Yahoo's terms don't allow republishing prices
            await _fetch_prices(c)


# ── scorecard: rank product over metric families ──────────────────────────────
# Each scored metric ranks the scalers that report it (1 = best, ties share the mean rank),
# stretched to 1..N when only some report it. A family's score is the geometric mean of its ranks;
# the overall score is the geometric mean of the families scored, so families count equally
# however many metrics they hold. Ranks are scale-free, so one outlier can't swamp the rest.
#
# Deliberately not scored (shown as context): debt / market cap (moves with sentiment, so debt
# looks smallest when risk is building), MW per $10B capex (Epoch tracks ~100 frontier campuses,
# not whole fleets, so it penalises whoever builds most outside them), and NO2 (at ~1 km it mixes
# in roads and industry; it can't show a campus caused anything). Water stress measures basin exposure,
# not actual freshwater consumption, cooling design or financial strain.
FAMILIES = [
    ("Build", [("mw_added_ttm", "MW added, last 4 quarters", "high"),
               ("mw_next_4q", "MW due in the next 4 quarters (Epoch)", "high")]),
    ("Funding strain", [("debt_funded_capex_pct", "New debt + leases as % of capex", "low"),
                        ("debt_to_ocf", "Debt + leases ÷ operating cash flow (years)", "low"),
                        ("interest_to_ocf_pct", "Interest as % of operating cash flow", "low")]),
]
CONTEXT = [("gw_high_stress_share_pct", "% of MW in high water-stress basins"),
           ("debt_to_mcap_pct", "Debt + leases as % of market cap"),
           ("mw_per_10bn_capex", "Epoch-tracked MW per $10B capex"),
           ("no2_change_pts", "NO₂ excess change after construction (pts)")]


def _ranks(vals: dict[str, float | None], better: str) -> dict[str, float]:
    have = sorted(((v, k) for k, v in vals.items() if v is not None), reverse=(better == "high"))
    out, i = {}, 0
    while i < len(have):
        j = i
        while j + 1 < len(have) and have[j + 1][0] == have[i][0]:
            j += 1
        for _, k in have[i:j + 1]:
            out[k] = (i + j) / 2 + 1
        i = j + 1
    return out


def _gmean(xs: list[float]) -> float | None:
    import math
    return round(math.exp(sum(math.log(x) for x in xs) / len(xs)), 2) if xs else None


def _sum4(rows: list[dict], key: str) -> float | None:
    vals = [r.get(key) for r in rows]
    return sum(vals) if len(vals) == 4 and all(v is not None for v in vals) else None


def _no2_change(mine_ids: list[str]) -> float | None:
    """Mean change in NO2 excess, 2024-25 against 2019-21, over campuses measured in both."""
    from . import surroundings
    ch = []
    for sid in mine_ids:
        ys = {y["year"]: y["excess_pct"] for y in surroundings.for_site(sid)["no2"]["years"] if y.get("excess_pct") is not None}
        pre, post = [ys[y] for y in (2019, 2020, 2021) if y in ys], [ys[y] for y in (2024, 2025) if y in ys]
        if pre and post:
            ch.append(sum(post) / len(post) - sum(pre) / len(pre))
    return round(sum(ch) / len(ch), 1) if ch else None


def _metrics(name: str, sc: dict) -> dict | None:
    allq = sc["quarters"]
    rows = [r for r in allq if not r["projected"]]
    idx = len(rows) - 1                   # the last completed quarter, the same for everyone
    if idx < 8:
        return None
    r, ago, win = rows[idx], rows[idx - 4], rows[idx - 3: idx + 1]
    ahead = allq[allq.index(r) + 4] if allq.index(r) + 4 < len(allq) else None
    capex, ocf, interest = _sum4(win, "capex_bn"), _sum4(win, "ocf_bn"), _sum4(win, "interest_bn")
    new_debt = (r["borrowed_bn"] - ago["borrowed_bn"]
                if r.get("borrowed_bn") is not None and ago.get("borrowed_bn") is not None else None)
    env = next((e for e in reversed(sc["environment"]) if e["gw_online"]), None)
    price = None if dc.PUBLIC else dc._read("scalers/prices.json", {}).get(name, {}).get("price")
    sec = dc._read(_sec_file(name), None) if sc["sec"] else None
    shares = _shares(sec) if sec else None
    mcap = price * shares / 1e9 if price and shares else None
    neg = float("inf")                    # no positive cash flow to repay from: worst possible
    return {
        "quarter": r["q"],
        "mw_added_ttm": round(r["power_mw"] - ago["power_mw"], 1),
        "mw_next_4q": round(ahead["power_mw"] - r["power_mw"], 1) if ahead else None,
        "debt_funded_capex_pct": round(100 * new_debt / capex, 1) if new_debt is not None and capex else None,
        "debt_to_ocf": (round(r["borrowed_bn"] / ocf, 2) if ocf and ocf > 0 else neg)
                       if r.get("borrowed_bn") is not None and ocf is not None else None,
        "interest_to_ocf_pct": (round(100 * interest / ocf, 1) if ocf > 0 else neg)
                               if interest is not None and ocf is not None else None,
        "gw_high_stress_share_pct": round(100 * env["gw_high_water_stress"] / env["gw_online"], 1) if env else None,
        # context only
        "debt_to_mcap_pct": round(100 * r["borrowed_bn"] / mcap, 1) if mcap and r.get("borrowed_bn") is not None else None,
        "market_cap_bn": round(mcap) if mcap else None,
        "mw_per_10bn_capex": round(10 * (r["power_mw"] - ago["power_mw"]) / capex, 1) if capex else None,
        "no2_change_pts": _no2_change(sc.get("campus_ids", [])),
    }


def scorecard(scalers: dict) -> dict:
    who = {n: m for n, s in scalers.items() if n != "All" and (m := _metrics(n, s))}
    names = list(who)
    N = len(names)

    def scaled(rk: dict[str, float]) -> dict[str, float]:
        """Ranks among n reporters, stretched to 1..N, so a metric only some report weighs the same."""
        n = len(rk)
        return {k: (round(1 + (N - 1) * (v - 1) / (n - 1), 2) if n > 1 else (N + 1) / 2) for k, v in rk.items()}

    fam_scores: dict[str, dict[str, float | None]] = {n: {} for n in names}
    metric_ranks: dict[str, dict[str, float]] = {}
    for fam, metrics in FAMILIES:
        per = {n: [] for n in names}
        for key, _, better in metrics:
            rk = scaled(_ranks({n: who[n][key] for n in names}, better))
            metric_ranks[key] = rk
            for n, v in rk.items():
                per[n].append(v)
        for n in names:
            fam_scores[n][fam] = _gmean(per[n])

    def overall(n: str, skip: str | None = None) -> float | None:
        return _gmean([v for f, v in fam_scores[n].items() if v is not None and f != skip])

    table = []
    for n in names:
        alt = []
        for fam, _ in FAMILIES:                       # position when each family is left out
            order = sorted(names, key=lambda x: overall(x, fam) or 99)
            alt.append(order.index(n) + 1)
        table.append({"scaler": n, "overall": overall(n), "families": fam_scores[n], "sec": scalers[n]["sec"],
                      "families_scored": sum(1 for v in fam_scores[n].values() if v is not None),
                      "metrics": {k: (None if v == float("inf") else v) for k, v in who[n].items()},
                      "no_cash_flow": [k for k, v in who[n].items() if v == float("inf")],
                      "ranks": {k: metric_ranks[k].get(n) for k in metric_ranks},
                      "position_range": [min(alt), max(alt)]})
    table.sort(key=lambda x: x["overall"] or 99)
    for i, row in enumerate(table):
        row["position"] = i + 1
    return {"families": [{"name": f, "metrics": [{"key": k, "label": l, "better": b} for k, l, b in ms]}
                         for f, ms in FAMILIES],
            "context": [{"key": k, "label": l} for k, l in CONTEXT],
            "n": N, "rows": table}
