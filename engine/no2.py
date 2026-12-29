"""Two-week NO2 change detection at every North American campus, from NASA's TEMPO satellite.

    python -m engine.no2                      # fetch the windows that are missing, then stop
    python -m engine.no2 --site epoch:colossus-2 --minutes 30
    python -m engine.no2 --report             # results from the cache, no requests

surroundings.py has the yearly NO2 average, which is too slow to show turbines starting. This
module follows Gauld, Varon, Balasus and Cusworth (PNAS 2026), simplified: for each half-month,
turn every clear TEMPO scene so the wind blows the same way, average them, and subtract the NO2
upwind of the campus from the NO2 downwind of it (2-15 km out, 25 degrees either side). A strong
source at the campus makes that difference rise. It is an index, not an emission rate.

Alert rule, fixed for every campus (see `judge`): each window is scored against the campus's own
"before" period, and an alert needs a score of 3 or more in two usable windows in a row. A
"sustained rise" also needs both windows up by at least MIN_RISE. The same test runs at control
points with no known large source (`controls`), which shows how often the rule fires by chance.

Cache, in runs/datacenters/no2/: one file per half-month, written again only while that window is
still being filled, holding one record per measured point. Needs EARTHDATA_TOKEN. Wind and cloud
cover are ERA5 through Open-Meteo. Everything the services return is untrusted data.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import json
import logging
import math
import os
import re
import statistics
import time
import urllib.parse
import warnings
from pathlib import Path

import httpx
import numpy as np

from . import datacenters as dc

log = logging.getLogger("atlas.no2")

CMR = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
COLLECTION = "C3685896708-LARC_CLOUD"       # TEMPO_NO2_L3 V04, one granule per scan
WIND = "https://archive-api.open-meteo.com/v1/archive"
REVIEWS = Path(__file__).parent / "data" / "no2_reviews.json"
POINTS = Path(__file__).parent / "data" / "no2_points.json"

FIRST = dt.date(2023, 8, 15)                # the first full window of TEMPO data
LAG_DAYS = 6                                # ERA5 and TEMPO both arrive a few days late
COVER = (18.0, -135.0, 58.0, -60.0)         # S, W, N, E: where TEMPO sees well
UNIT = 1e15                                 # everything below is in 10^15 molecules/cm2

GRID_KM, HALF_KM, KEEP_KM = 2.0, 40.0, 20.0
CELL_RADIUS_KM = 1.5
WEDGE_R, WEDGE_DEG = (2.0, 15.0), 25.0
MIN_WIND = 3.0                              # m/s
MAX_CLOUD = 60                              # %, ERA5, to skip scenes that would be thrown away
MAX_SCENES = 24                             # clearest scenes read per window
MIN_SCENES = 8                              # fewer good scenes than this and the window isn't used
MIN_DISK_COVER = 0.5

Z_ALERT, MIN_RISE = 3.0, 1.0
BASE_END = dt.date(2025, 2, 1)              # "before" ends here, or at first power if that is earlier
BASE_MIN_END = dt.date(2024, 7, 1)          # but never earlier than this: a year is needed for the seasons
MIN_BASE = 12                               # usable windows
RECENT = 6                                  # windows in the "latest" map
EPISODE_GAP = 6                             # usable windows without an alert that end an episode
LATE_DAYS = 45                              # a window with no scans this recent may just be late
SHARED_KM = 1.5                             # campuses closer than this share a measurement
NEAR_KM = 15.0
N_CONTROLS = 24

_c = np.arange(-HALF_KM + GRID_KM / 2, HALF_KM, GRID_KM)
GX, GY = np.meshgrid(_c, _c)                # x downwind, y across the wind
_R, _TH = np.hypot(GX, GY), np.degrees(np.arctan2(GY, GX))
_ring = (_R >= WEDGE_R[0]) & (_R <= WEDGE_R[1])
DOWN, UP, DISK = _ring & (np.abs(_TH) <= WEDGE_DEG), _ring & (np.abs(_TH) >= 180 - WEDGE_DEG), _R <= WEDGE_R[1]
_keep = slice(int((HALF_KM - KEEP_KM) / GRID_KM), int((HALF_KM + KEEP_KM) / GRID_KM))


# ── where to measure ──────────────────────────────────────────────────────────

def _km(a: dict, b: dict) -> float:
    p = math.pi / 180
    x = (b["lon"] - a["lon"]) * p * math.cos((a["lat"] + b["lat"]) / 2 * p)
    return 6371 * math.hypot(x, (b["lat"] - a["lat"]) * p)


def _covered(lat: float, lon: float) -> bool:
    return COVER[0] <= lat <= COVER[2] and COVER[1] <= lon <= COVER[3]


def _key(p: dict) -> str:
    return f'{p["lat"]:.3f},{p["lon"]:.3f}'


def _watch() -> list[dict]:
    """The on-site gas watch list. Its entries wait for a review, so a checkout may not have the file,
    and a public build uses only the reviewed ones: even where a plant is measured gives it away."""
    try:
        cs = json.loads((Path(__file__).parent / "data" / "gas_watch.json").read_text())["campuses"]
        return [c for c in cs if c.get("reviewed") or not dc.PUBLIC]
    except (OSError, ValueError, KeyError):
        return []


def _rough(s: dict) -> bool:
    """True when the site is only placed in a city, county or area, which is too rough to look downwind
    of. planned.json has no quality field: its location notes open with these words."""
    return (s.get("geocode_quality") == "approximate"
            or bool(re.match(r"(city|county|province|state)-level|approximate(?! campus)", s.get("location_note") or "", re.I)))


def points(rough: bool = False) -> dict[str, dict]:
    """Site id -> where its NO2 is measured: the on-site power plant where its position is known
    (Colossus 2's turbines are 5 km from its halls), else the campus point. `rough` keeps the sites that
    are only roughly placed: they aren't measured, but they hold the comparison points in place."""
    out: dict[str, dict] = {}
    plant = {x["site"]: x for x in json.loads(POINTS.read_text())["points"]}
    for c in _watch():
        at = [p for p in c["plants"] if p.get("lat") is not None and p["state"] in ("operating", "installed", "building")]
        for i in [c.get("site"), *(c.get("osm") or [])]:
            if i and at and i not in plant:
                plant[i] = max(at, key=lambda p: p["mw"] or 0)
    extra = [dc.get(i) for c in _watch() for i in (c.get("osm") or [])[:1]]
    for s in [*(s for s in dc.all_sites() if s["source"] in ("epoch", "pipeline")), *filter(None, extra)]:
        if s.get("lat") is None or not _covered(s["lat"], s["lon"]) or (not rough and not plant.get(s["id"]) and _rough(s)):
            continue
        p = plant.get(s["id"])
        at = {"lat": p["lat"], "lon": p["lon"], "at": p["name"]} if p else {"lat": s["lat"], "lon": s["lon"], "at": None}
        twin = next((q for q in out.values() if _km(q, at) <= SHARED_KM), None)
        out[s["id"]] = {**at, **({"lat": twin["lat"], "lon": twin["lon"]} if twin else {}),
                        "shared": bool(twin)}
    return out


def _fossil() -> list[dict]:
    plants = (dc._read("power/plants.json", {}).get("plants") or {}).values()
    return [p for p in plants if set(p["fuels"]) & {"gas", "coal", "oil", "other"} and p["operating_mw"] >= 20]


def controls(pts: dict[str, dict]) -> list[dict]:
    """Comparison points 25-35 km from a campus with no campus or fossil plant within NEAR_KM. The
    same places every time, spread over the country by taking every nth campus."""
    fossil, ids = _fossil(), sorted(i for i, p in pts.items() if not p["shared"])
    if not fossil:
        return []
    out: list[dict] = []
    for i in ids:
        best = None
        for km in (25, 35):
            for b in range(0, 360, 45):
                la = pts[i]["lat"] + km * math.cos(math.radians(b)) / 111.2
                lo = pts[i]["lon"] + km * math.sin(math.radians(b)) / (111.2 * math.cos(math.radians(la)))
                q = {"lat": round(la, 3), "lon": round(lo, 3)}
                clear = min(min(_km(q, x) for x in fossil), min(_km(q, x) for x in pts.values()))
                if clear >= NEAR_KM and (best is None or clear > best[0]):
                    best = (clear, q)
        if best and all(_km(best[1], q) > 40 for q in out):
            out.append(best[1])
    step = max(1, len(out) / N_CONTROLS)
    return [out[int(k * step)] for k in range(min(N_CONTROLS, len(out)))]


# ── windows and cache ─────────────────────────────────────────────────────────

def windows(end: dt.date | None = None) -> list[tuple[dt.date, dt.date]]:
    """Half-months [a, b), split on the 1st and the 15th, that are over and should have data."""
    end = end or dt.date.today() - dt.timedelta(days=LAG_DAYS)
    out, d = [], FIRST
    while True:
        nxt = d.replace(day=15) if d.day == 1 else (d.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
        if nxt > end:
            return out
        out.append((d, nxt))
        d = nxt


def _file(a) -> str:
    return f"no2/{a}.json"


_mem: dict[str, tuple[float, dict]] = {}


def _window(a) -> dict:
    """One window's records by point, re-read only when the file changes."""
    try:
        m = dc._path(_file(a)).stat().st_mtime
    except OSError:
        return {}
    if _mem.get(str(a), (0,))[0] != m:
        _mem[str(a)] = (m, dc._read(_file(a), {}))
    return _mem[str(a)][1]


def _pack(f: np.ndarray) -> str:
    return base64.b64encode((f[_keep, _keep] / UNIT).astype("<f2").tobytes()).decode()


def _unpack(s: str) -> np.ndarray:
    n = int(2 * KEEP_KM / GRID_KM)
    return np.frombuffer(base64.b64decode(s), "<f2").reshape(n, n).astype(float)


# ── fetching ──────────────────────────────────────────────────────────────────

class Refused(Exception):
    """NASA turned the token down: stop instead of repeating it thousands of times."""


async def _get(c: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    for attempt in range(5):
        try:
            r = await c.get(url, **kw)
        except httpx.HTTPError:
            if attempt == 4:
                raise
            await asyncio.sleep(2 ** attempt)
            continue
        if r.status_code in (401, 403):
            raise Refused(f"HTTP {r.status_code} from {httpx.URL(url).host}")
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 4:
            await asyncio.sleep((30 if r.status_code == 429 else 2) * 2 ** attempt)
            continue
        return r.raise_for_status()
    raise RuntimeError("unreachable")


async def _scans(c: httpx.AsyncClient, a: dt.date, b: dt.date) -> list[tuple[dt.datetime, str]]:
    """Every TEMPO scan in [a, b): mid-time and OPeNDAP address. One scan covers all campuses."""
    r = await _get(c, CMR, params={"collection_concept_id": COLLECTION, "page_size": 2000,
                                   "temporal": f"{a}T00:00:00Z,{b}T00:00:00Z", "sort_key": "start_date"})
    out = []
    for it in r.json().get("items", []):
        u = it["umm"]
        rng = u["TemporalExtent"]["RangeDateTime"]
        t0, t1 = (dt.datetime.fromisoformat(rng[k].replace("Z", "+00:00")).replace(tzinfo=None)
                  for k in ("BeginningDateTime", "EndingDateTime"))
        url = next((x["URL"] for x in u.get("RelatedUrls", [])
                    if x["URL"].startswith("https://opendap.earthdata.nasa.gov/")), None)   # the token goes there only
        if url and a <= t0.date() < b:
            out.append((t0 + (t1 - t0) / 2, url))
    return out


async def _weather(c: httpx.AsyncClient, p: dict, a: dt.date, b: dt.date) -> dict[dt.datetime, tuple]:
    """Hourly ERA5 100 m wind (u, v) and cloud cover at the point."""
    r = await _get(c, WIND, params={
        "latitude": f'{p["lat"]:.3f}', "longitude": f'{p["lon"]:.3f}', "start_date": str(a),
        "end_date": str(b), "hourly": "wind_speed_100m,wind_direction_100m,cloud_cover",
        "wind_speed_unit": "ms", "timezone": "GMT", "models": "era5"})
    h, out = r.json()["hourly"], {}
    for t, s, d, cl in zip(h["time"], h["wind_speed_100m"], h["wind_direction_100m"], h["cloud_cover"]):
        if s is not None and d is not None:
            out[dt.datetime.fromisoformat(t)] = (-s * math.sin(math.radians(d)), -s * math.cos(math.radians(d)), cl)
    return out


def _at(wx: dict, t: dt.datetime) -> tuple | None:
    h = t.replace(minute=0, second=0, microsecond=0)
    x, y = wx.get(h), wx.get(h + dt.timedelta(hours=1))
    if not x or not y:
        return None
    f = (t - h).total_seconds() / 3600
    return x[0] * (1 - f) + y[0] * f, x[1] * (1 - f) + y[1] * f, x[2] if x[2] is not None else 0


def _rows(text: str) -> dict[str, list[float]]:
    """Values by variable from a DAP4 CSV answer: '/group/name[0][i], v, v, ...' or '/name, v, ...'."""
    out: dict[str, list[float]] = {}
    for line in text.splitlines():
        label, _, rest = line.partition(",")
        if label.startswith("/") and rest:
            out.setdefault(label.split("[")[0].rsplit("/", 1)[-1], []).extend(float(v) for v in rest.split(","))
    return out


async def _dap(c: httpx.AsyncClient, url: str, *exprs: str) -> dict[str, list[float]]:
    ce = urllib.parse.quote(";".join(exprs), safe="/:")
    return _rows((await _get(c, f"{url}.dap.csv?dap4.ce={ce}")).text)


NO2, QA, CLOUD = ("product/vertical_column_troposphere", "product/main_data_quality_flag",
                  "support_data/eff_cloud_fraction")


async def _scene(c: httpx.AsyncClient, url: str, grid: tuple, p: dict, u: float, v: float) -> np.ndarray | None:
    """One scan around one point, turned so the wind blows along +x. None when too cloudy."""
    la, lo = grid
    lat, lon, cos = p["lat"], p["lon"], math.cos(math.radians(p["lat"]))
    i0, j0 = int(np.abs(la - lat).argmin()), int(np.abs(lo - lon).argmin())
    di = math.ceil(HALF_KM / 110.57 / abs(la[1] - la[0]))
    dj = math.ceil(HALF_KM / (111.32 * cos) / abs(lo[1] - lo[0]))
    ia, ib, ja, jb = max(0, i0 - di), min(len(la) - 1, i0 + di), max(0, j0 - dj), min(len(lo) - 1, j0 + dj)
    sel = f"[0:0][{ia}:{ib}][{ja}:{jb}]"
    r = await _dap(c, url, *(f"/{v_}{sel}" for v_ in (NO2, QA, CLOUD)))
    no2, qa, cf = (np.array(r.get(v_.rsplit("/", 1)[-1], [])) for v_ in (NO2, QA, CLOUD))
    n = (ib - ia + 1) * (jb - ja + 1)
    if not no2.size == qa.size == cf.size == n:
        raise ValueError(f"expected {n} cells, got {no2.size}, {qa.size}, {cf.size}")
    good = (qa == 0) & (cf < 0.2) & np.isfinite(no2) & (np.abs(no2) < 1e20)
    if not good.any():
        return None
    y2, x2 = np.meshgrid((la[ia:ib + 1] - lat) * 110.57, (lo[ja:jb + 1] - lon) * 111.32 * cos, indexing="ij")
    x, y, val, s = x2.ravel()[good], y2.ravel()[good], no2[good], math.hypot(u, v)
    xr, yr = (x * u + y * v) / s, (-x * v + y * u) / s
    w = (GX.ravel()[None, :] - xr[:, None]) ** 2 + (GY.ravel()[None, :] - yr[:, None]) ** 2 <= CELL_RADIUS_KM ** 2
    cnt = w.sum(0)
    f = np.where(cnt > 0, (w * val[:, None]).sum(0) / np.maximum(cnt, 1), np.nan).reshape(GX.shape)
    return f if np.isfinite(f[DISK]).mean() >= MIN_DISK_COVER else None


def _wedge(f: np.ndarray, mask: np.ndarray) -> float | None:
    x = f[mask]
    x = x[np.isfinite(x)]
    return float(x.mean()) / UNIT if x.size >= max(3, mask.sum() // 3) else None


def pick(scans: list, wx: dict) -> list[tuple]:
    """The clearest windy scans of a window. Chosen on ERA5 weather alone, never on the NO2."""
    ok = [(w[2], t, url, w) for t, url in scans if (w := _at(wx, t)) and math.hypot(w[0], w[1]) >= MIN_WIND
          and w[2] <= MAX_CLOUD]
    return [(url, w) for _, _, url, w in sorted(ok, key=lambda x: (x[0], x[1]))[:MAX_SCENES]]


LOCK, LOCK_STALE = "no2/.running", 900


async def refresh(only: str | None = None, minutes: float = 300, concurrency: int = 30) -> dict:
    """Fill in missing windows until done or out of time. A second run while one is going does
    nothing: both would write the same files. The lock is a file touched as work goes on, so one
    left by a killed run expires by itself."""
    if not os.environ.get("EARTHDATA_TOKEN", "").strip():
        return {"configured": False}
    lock = dc._path(LOCK)
    try:
        if time.time() - lock.stat().st_mtime < LOCK_STALE:
            log.info("no2: another run is filling the cache; leaving it to that one")
            return {"configured": True, "busy": True}
    except OSError:
        pass
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.touch()
    try:
        return await _fill(only, minutes, concurrency, lock)
    finally:
        lock.unlink(missing_ok=True)


async def _fill(only: str | None, minutes: float, concurrency: int, lock: Path) -> dict:
    tok = os.environ["EARTHDATA_TOKEN"].strip()
    stop = time.monotonic() + minutes * 60
    pts = points()
    order = {"signal": 0, "brief": 1, "one-window": 2}
    rank = {c.get("site"): order.get(c["no2"], 3) for c in _watch()}
    todo: dict[str, dict] = {}
    for i in sorted(pts, key=lambda i: (rank.get(i, 4), i)):
        if only in (None, i):
            todo.setdefault(_key(pts[i]), pts[i])
    if only is None:
        for q in controls(points(rough=True)):
            todo.setdefault(_key(q), q)
    wins = windows()
    sem, wsem = asyncio.Semaphore(concurrency), asyncio.Semaphore(2)
    lim = httpx.Limits(max_connections=concurrency + 4)
    ua, scans, done, failed = {"User-Agent": dc.UA}, {}, 0, 0

    async with httpx.AsyncClient(timeout=120, headers=ua, verify=dc.HTTPX_VERIFY) as pub, \
            httpx.AsyncClient(timeout=120, headers={**ua, "Authorization": f"Bearer {tok}"}, limits=lim,
                              verify=dc.HTTPX_VERIFY, follow_redirects=True) as c:
        async def listed(a, b):
            if a not in scans:
                scans[a] = asyncio.ensure_future(_scans(pub, a, b))
            return await scans[a]

        grid = None

        async def one(url, p, w):
            async with sem:
                try:
                    return await _scene(c, url, grid, p, w[0], w[1])
                except (httpx.HTTPError, ValueError) as e:
                    log.warning("no2 scene %s: %s", url[-45:], str(e)[:120])
                    return e

        async def fill(p, a, b, wx):
            nonlocal failed
            try:
                found = await listed(a, b)
            except (httpx.HTTPError, ValueError, KeyError) as e:        # one bad listing costs one window
                log.warning("no2 scans %s: %s", a, str(e)[:120])
                failed += 1
                return None
            if not found and b > dt.date.today() - dt.timedelta(days=LATE_DAYS):
                return None                       # not delivered yet: don't record it as empty
            got = await asyncio.gather(*(one(u, p, w) for u, w in pick(found, wx)))
            bad = sum(isinstance(f, Exception) for f in got)
            fs = [f for f in got if isinstance(f, np.ndarray)]
            if bad > max(2, len(got) // 5):       # a bad day at NASA: leave the window for next time
                failed += 1
                return None
            rec = {"n": len(fs)}
            if fs:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)     # cells no scene covered
                    F = np.nanmean(np.stack(fs), axis=0)
                d, up = _wedge(F, DOWN), _wedge(F, UP)
                if d is not None and up is not None:
                    rec.update(d=round(d, 3), u=round(up, 3), f=_pack(F))
            return a, rec

        # Points one after another, a few at a time: a stopped run leaves whole campuses finished.
        psem = asyncio.Semaphore(3)

        async def point(k, p):
            nonlocal done
            async with psem:
                need = [(a, b) for a, b in wins if k not in _window(a)]
                if not need or time.monotonic() > stop:
                    return
                try:
                    async with wsem:
                        wx = await _weather(pub, p, need[0][0], min(need[-1][1], dt.date.today()))
                except (httpx.HTTPError, ValueError, KeyError, Refused) as e:
                    log.warning("no2: no weather for %s (%s); trying again next run", k, str(e)[:120])
                    return
                for i in range(0, len(need), 12):
                    if time.monotonic() > stop:
                        return
                    for r in await asyncio.gather(*(fill(p, a, b, wx) for a, b in need[i:i + 12])):
                        if r:                     # no await between read and write, so no lost updates
                            dc._write(_file(r[0]), {**_window(r[0]), k: r[1]})
                            done += 1
                    lock.touch()
                log.info("no2: %s done (%d windows)", k, len(need))

        if any(k not in _window(a) for k in todo for a, _ in wins):
            for a, b in reversed(wins[-6:]):      # every scan has the same grid; the newest window may be empty
                try:
                    for _, g in (await listed(a, b))[:1]:
                        la, lo = (await _dap(c, g, "/latitude"))["latitude"], (await _dap(c, g, "/longitude"))["longitude"]
                        grid = (np.array(la), np.array(lo))
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    log.warning("no2 grid from %s: %s", a, str(e)[:120])
                if grid:
                    break
            if grid:
                await asyncio.gather(*(point(k, p) for k, p in todo.items()))
            else:
                log.warning("no2: no scans to read; keeping the cache as it is")
    left = sum(k not in _window(a) for k in todo for a, _ in wins)
    log.info("no2: %d windows added, %d left, %d put off after errors", done, left, failed)
    return {"configured": True, "added": done, "left": left}


# ── judging a series ──────────────────────────────────────────────────────────

def first_power(s: dict) -> dt.date | None:
    """When the campus first had power, from its timeline. None if unknown or still to come."""
    ds = [t["date"] for t in s.get("timeline") or [] if t.get("date") and (t.get("power_mw") or 0) > 0
          and not t.get("projected")]
    try:
        return dt.date.fromisoformat(min(ds)[:10]) if ds else None
    except ValueError:
        return None


def series(k: str) -> list[dict]:
    """The point's windows in order; `v` (downwind minus upwind) is None when a window isn't usable."""
    out = []
    for a, b in windows():
        r = _window(a).get(k)
        if r is not None:
            use = r["n"] >= MIN_SCENES and "d" in r
            out.append({"start": str(a), "end": str(b), "n": r["n"], "v": r["d"] - r["u"] if use else None})
    return out


def judge(rows: list[dict], powered: dt.date | None = None) -> dict:
    """Score a series against its own "before" period and apply the alert rule."""
    before = powered is not None and powered < BASE_MIN_END
    end = max(BASE_MIN_END, min(BASE_END, powered or BASE_END))
    base = [r["v"] for r in rows if r["v"] is not None and r["end"] <= str(end)]
    out = {"baseline_end": str(end), "baseline_n": len(base), "running_before": before, "alerts": [],
           "onset": None, "ongoing": False}
    # The newest windows may not be fetched yet: that is no reason to drop the rest of the record.
    if len(rows) < len(windows()) - 3:
        return {**out, "status": "pending"}
    if len(base) < MIN_BASE:
        return {**out, "status": "short"}
    mu, sd = statistics.mean(base), statistics.stdev(base)
    for r in rows:
        r["rise"] = None if r["v"] is None else round(r["v"] - mu, 3)
        r["z"] = None if r["v"] is None else round((r["v"] - mu) / sd, 2)
    post = [r for r in rows if r["z"] is not None and r["start"] >= str(end)]
    if len(post) < 6:
        return {**out, "status": "short"}
    hot = lambda r, m: r["z"] >= Z_ALERT and r["rise"] >= m                                     # noqa: E731
    # Only the latest episode counts, so a rise that comes back after a quiet spell is a new alert
    # with its own onset, and an old review doesn't cover it.
    status, alerts, first = "none", set(), 0
    for m, name in ((0.0, "small"), (MIN_RISE, "sustained")):
        at = sorted({j for i in range(first, len(post) - 1) if hot(post[i], m) and hot(post[i + 1], m) for j in (i, i + 1)})
        if at:
            if name == "small":
                first = at[0]
                for x, y in zip(at, at[1:]):
                    if y - x > EPISODE_GAP:
                        first = y
            at = [i for i in at if i >= first]
            status, alerts, out["onset"] = name, {post[i]["start"] for i in at}, post[at[0]]["start"]
    if status == "none" and any(hot(r, 0.0) for r in post):
        status = "single"
    peak = max(post, key=lambda r: r["z"])
    late = post[-RECENT:]
    # Winter NO2 lasts longer, so a site whose "before" has few readings from the alert's own season
    # can look like it rose. This doesn't change the rule; readers are told.
    season = lambda iso: int(iso[5:7]) % 12 // 3                                                # noqa: E731
    at = season(out["onset"] or peak["start"])
    same = sum(r["v"] is not None and r["end"] <= str(end) and season(r["start"]) == at for r in rows)
    # What a steady new source would have to add, on top of what was seen, to pass the rule.
    need = max(3 * sd, MIN_RISE)
    med = lambda k: sorted((min(x["rise"], y["rise"]) for x, y in zip(post, post[1:])), reverse=True)[k]  # noqa: E731
    return {**out, "status": status, "alerts": sorted(alerts), "sd": round(sd, 3),
            "season": ("winter", "spring", "summer", "autumn")[at], "season_n": same,
            "ongoing": any(r["start"] in alerts for r in post[-2:]),
            "peak": {k: peak[k] for k in ("start", "end", "z", "rise")},
            "latest": {**{k: post[-1][k] for k in ("start", "end", "z", "rise")},
                       "mean_rise": round(statistics.mean(r["rise"] for r in late), 3)},
            "detectable": round(need, 2), "would_alert": round(max(0.0, need - med(len(post) // 2)), 2)}


def reviews() -> dict[str, dict]:
    try:
        return {r["site"]: r for r in json.loads(REVIEWS.read_text())["reviews"]}
    except (OSError, ValueError, KeyError):
        return {}


def _review(site_id: str, v: dict) -> dict | None:
    """A person's verdict on an alert. It covers alerts up to the window it was made for, so a new
    episode needs a new look."""
    r = reviews().get(site_id)
    return r if r and v["onset"] and r.get("onset") == v["onset"] and r.get("status") == v["status"] else None


def _hold(v: dict, review: dict | None) -> bool:
    """On the public site an alert isn't shown until someone has reviewed it."""
    return dc.PUBLIC and v["status"] in ("sustained", "small") and review is None


def _held(site_id: str, pts: dict[str, dict]) -> bool:
    """Hold a campus for its own unreviewed alert, or for one at a campus that shares its measurement:
    the same series under another name would give it away."""
    if not dc.PUBLIC or site_id not in pts:
        return False
    k = _key(pts[site_id])
    return any(_hold(v, _review(i, v)) for i, q in pts.items() if _key(q) == k for v in (_view(i, q)[1],))


def watch(site_id: str) -> dict | None:
    """What the on-site gas watch list says about a campus. The entries name companies and some
    describe allegations, so the public site carries only those marked "reviewed"."""
    from . import watchlist
    for c in _watch():
        if site_id not in (c.get("site"), *c.get("also", []), *(c.get("osm") or [])):
            continue
        return {"tier": watchlist.campus_tier(c), "why": c["why"], "next": c["next"], "sources": c["sources"],
                "reviewed": bool(c.get("reviewed")),
                "plants": [{**{k: p.get(k) for k in ("name", "mw", "state", "mobile")},
                            "permit": watchlist.WORDS[p["permit"]], "controls": watchlist.WORDS[p["controls"]]}
                           for p in c["plants"]]}
    return None


def _maps(k: str, v: dict) -> dict | None:
    """The averaged wind-aligned fields: before, and the peak or latest RECENT windows."""
    rows = [(str(a), r) for a, _ in windows() if "f" in (r := _window(a).get(k, {})) and r["n"] >= MIN_SCENES]
    base = [r for a, r in rows if a < v["baseline_end"]]
    post = [(a, r) for a, r in rows if a >= v["baseline_end"]]
    if len(base) < MIN_BASE or len(post) < RECENT:
        return None

    def mean(rs):
        # Take the upwind level out of each window, so seasons and city haze don't tint the picture.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            f = np.nanmean(np.stack([_unpack(r["f"]) - r["u"] for r in rs]), axis=0)
        return [[None if not np.isfinite(x) else round(float(x), 2) for x in row] for row in f]
    pick_ = post[-RECENT:]
    if v["alerts"]:
        hot = [x for x in post if x[0] in v["alerts"]]
        pick_ = hot[-RECENT:]
    ends = {str(a): str(b) for a, b in windows()}
    return {"cell_km": GRID_KM, "half_km": KEEP_KM, "before": mean(base), "after": mean([r for _, r in pick_]),
            "after_from": pick_[0][0], "after_to": ends[pick_[-1][0]], "after_n": len(pick_), "during_alert": bool(v["alerts"])}


def _view(site_id: str, p: dict) -> tuple[list[dict], dict]:
    rows = series(_key(p))
    return rows, judge(rows, first_power(dc.get(site_id) or {}))


def _compare(site_id: str) -> float | None:
    """The recent rise at Colossus 2, the one published case, as a yardstick for other campuses."""
    ref = "epoch:colossus-2"
    pts = points()
    p = pts.get(ref)
    v = _view(ref, p)[1] if p and site_id != ref and not _held(ref, pts) else {}
    return v["latest"]["mean_rise"] if v.get("status") == "sustained" else None


def for_site(site_id: str) -> dict:
    """Everything the campus panel shows about two-week NO2."""
    s, pts = dc.get(site_id), points()
    p, w = pts.get(site_id), watch(site_id)
    if not s or s.get("lat") is None:
        return {"status": "uncovered", "watch": w}
    if not p:
        why = "approximate" if _covered(s["lat"], s["lon"]) and _rough(s) else "uncovered"
        return {"status": why, "watch": w}
    rows, v = _view(site_id, p)
    review = _review(site_id, v)
    if _held(site_id, pts):
        return {"status": "review", "watch": None}      # the watch list's tier and text can give the result away
    if dc.PUBLIC and v["status"] in ("pending", "short"):       # can't be judged yet, so no raw readings
        return {**v, "at": p["at"], "windows": [], "maps": None, "review": None, "watch": w}
    near = [{"name": x["name"], "km": round(_km(p, x), 1), "mw": x["operating_mw"], "fuel": x["fuel"],
             "first_year": x.get("first_year"), "last_year": x.get("last_year")}
            for x in _fossil() if _km(p, x) <= NEAR_KM]
    others = [{"id": i, "name": dc.get(i)["name"], "km": round(_km(p, q), 1)}
              for i, q in pts.items() if i != site_id and _km(p, q) <= NEAR_KM]
    return {**v, "lat": p["lat"], "lon": p["lon"], "at": p["at"], "windows": rows, "maps": _maps(_key(p), v),
            "review": review, "watch": w, "compare": _compare(site_id), "near": sorted(near, key=lambda x: x["km"])[:8], "campuses": sorted(others, key=lambda x: x["km"]),
            "rule": {"z": Z_ALERT, "rise": MIN_RISE, "min_scenes": MIN_SCENES}}


def summary() -> dict:
    """Every covered campus on one time axis, for the map layer, and how the controls did."""
    wins, out = windows(), []
    pts = points()
    for i, p in pts.items():
        s = dc.get(i)
        rows, v = _view(i, p)
        hold = _held(i, pts)
        by = {} if hold else {r["start"]: r for r in rows}
        w = None if hold else watch(i)
        out.append({"id": i, "tier": w and w["tier"], "name": s["name"], "operator": s.get("operator"), "power_mw": s.get("power_mw"),
                    "lat": s["lat"], "lon": s["lon"],
                    **{k: v.get(k) for k in ("status", "onset", "ongoing", "running_before", "peak", "latest", "season", "season_n")},
                    **({"status": "review", "onset": None, "ongoing": False, "peak": None, "latest": None, "season": None, "season_n": None} if hold else {}),
                    "reviewed": _review(i, v) is not None,
                    "z": [by.get(str(a), {}).get("z") for a, _ in wins],
                    "rise": [by.get(str(a), {}).get("rise") for a, _ in wins]})
    ctl = [judge(series(_key(q))) for q in controls(points(rough=True))]
    ctl = [v for v in ctl if v["status"] not in ("pending", "short")]
    token = bool(os.environ.get("EARTHDATA_TOKEN", "").strip())
    return {"configured": token or any(s["status"] != "pending" for s in out),
            "windows": [[str(a), str(b)] for a, b in wins], "sites": out,
            "controls": {"points": len(ctl), **{k: sum(v["status"] == k for v in ctl) for k in ("sustained", "small", "single", "none")}},
            "rule": {"z": Z_ALERT, "rise": MIN_RISE}}


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m engine.no2", description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", help="one campus id")
    ap.add_argument("--minutes", type=float, default=300, help="stop starting new work after this long")
    ap.add_argument("--concurrency", type=int, default=30)
    ap.add_argument("--report", action="store_true", help="print results from the cache only")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    dc._load()
    if not a.report:
        print(json.dumps(asyncio.run(refresh(a.site, a.minutes, a.concurrency))))
    s = summary()
    for x in sorted(s["sites"], key=lambda x: -((x["peak"] or {}).get("z") or -99)):
        if a.site in (None, x["id"]) and x["status"] != "pending":
            pk = x["peak"] or {}
            print(f'{x["id"]:46} {x["status"]:10} onset {x["onset"] or "-":10} ongoing {x["ongoing"]!s:5} '
                  f'peak z {pk.get("z")} rise {pk.get("rise")} ({pk.get("start")})')
            if x["status"] in ("sustained", "small"):       # what a reviewer needs (no2_reviews.json)
                d = for_site(x["id"])
                near = [f'{n["name"]} {n["mw"]:.0f} MW {n["fuel"]}, {n["km"]} km, since {n["first_year"]}' for n in d.get("near") or []]
                near += [f'{n["name"]} (campus), {n["km"]} km' for n in d.get("campuses") or []]
                print(f'    {"reviewed" if x["reviewed"] else "NEEDS REVIEW"}; {x["season_n"]} "before" readings from the same '
                      f'season ({x["season"]}); within {NEAR_KM:.0f} km: {"; ".join(near) or "nothing known"}')
    print("pending:", sum(x["status"] == "pending" for x in s["sites"]), "controls:", s["controls"])


if __name__ == "__main__":
    main()
