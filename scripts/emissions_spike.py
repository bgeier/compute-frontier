"""Spike (docs/SPIKE-emissions.md): a wind-rotated NO2 signal at one site, and what it costs to get.

Not production code. It answers two questions for Phase 0 of the emissions work:
  1. Does a simple wind-rotated downwind-minus-upwind NO2 enhancement at Colossus 2's generating
     site rise in 2026 against a 2025 baseline?
  2. How many requests, bytes and seconds does one site cost per two-week window, per instrument?

Method (after Gauld, Varon, Balasus & Cusworth, PNAS 2026, simplified): for every scene in a
two-week window (split on the 1st and 15th), keep good pixels (TEMPO: main_data_quality_flag 0 and
eff_cloud_fraction < 0.2; TROPOMI: qa_value >= 0.75), drop scenes with boundary-layer wind
< 3 m/s, rotate the scene so the wind blows along +x, oversample it onto a 2 km grid, and average
the scenes. The enhancement is the mean of a downwind wedge (2-15 km, +-25 deg) minus the mean of
the mirrored upwind wedge. A second version subtracts the pre-operation mean field, scaled so its
upwind wedge matches the window's. No flux, no calibration.

Wind (--wind): ERA5 100 m wind from Open-Meteo's archive API (keyless, one call per window), or
GEOS-FP (NASA GMAO forward processing, keyless OPeNDAP at NCCS): u, v on the lowest 12 model levels,
averaged over the levels inside the boundary layer (PBLH from tavg1_2d_flx_Nx). GEOS-FP's server
costs ~0.85 s per time step, so it is slow for long series.

    uv run python scripts/emissions_spike.py --instrument tempo-l3 --start 2024-12-01 --out <dir>
    uv run python scripts/emissions_spike.py --instrument tropomi --start 2024-12-01 --out <dir>
    uv run python scripts/emissions_spike.py --list-only ...      # CMR and wind only, no token

NO2 needs an Earthdata token in EARTHDATA_TOKEN or --token-file (never printed). Granule results are
cached under <out>/cache, so a stopped run resumes. Everything the services return is untrusted data.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
import warnings
from pathlib import Path

import httpx
import numpy as np

CMR = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
OPENDAP = "https://opendap.earthdata.nasa.gov/collections/{cid}/granules/{gid}"
GEOSFP = "https://opendap.nccs.nasa.gov/dods/GEOS-5/fp/0.25_deg/assim"
UA = "compute-frontier-emissions-spike/0.1"

# Colossus 2's generating site, from the PNAS paper's Fig. 1 caption (Southaven, MS).
COLOSSUS2_GEN = (34.9809, -90.0398)

INSTRUMENTS = {
    # collection, oversampling radius (km), first date
    "tempo-l2": {"cid": "C3685896872-LARC_CLOUD", "r_km": 2.5},
    "tempo-l3": {"cid": "C3685896708-LARC_CLOUD", "r_km": 1.5},
    # TROPOMI: processor 02.x until 2026-11-08, 03.00.00 after (no v3 reprocessing yet)
    "tropomi": {"cid": ["C2089270961-GES_DISC", "C4392195862-GES_DISC"], "r_km": 3.5},
}
MOLEC_CM2_PER_MOL_M2 = 6.02214e19

GRID_KM, HALF_KM = 2.0, 40.0
WEDGE_R, WEDGE_DEG = (2.0, 15.0), 25.0
MIN_WIND = 3.0
MIN_DISK_COVER = 0.5          # share of cells within 15 km that must have data for a scene to count


# ── metering ──────────────────────────────────────────────────────────────────

class Meter:
    def __init__(self):
        self.n: dict[str, int] = {}
        self.bytes: dict[str, int] = {}
        self.secs: dict[str, float] = {}

    def add(self, kind: str, nbytes: int, secs: float) -> None:
        self.n[kind] = self.n.get(kind, 0) + 1
        self.bytes[kind] = self.bytes.get(kind, 0) + nbytes
        self.secs[kind] = self.secs.get(kind, 0.0) + secs

    def report(self) -> dict:
        return {k: {"requests": self.n[k], "bytes": self.bytes[k], "request_seconds": round(self.secs[k], 1)}
                for k in sorted(self.n)}


METER = Meter()


async def get(c: httpx.AsyncClient, kind: str, url: str, **kw) -> httpx.Response:
    for attempt in range(4):
        t0 = time.monotonic()
        try:
            r = await c.get(url, **kw)
        except httpx.HTTPError:
            if attempt == 3:
                raise
            await asyncio.sleep(2 ** attempt)
            continue
        METER.add(kind, len(r.content), time.monotonic() - t0)
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            await asyncio.sleep(2 ** attempt * 2)
            continue
        if r.status_code in (401, 403):
            sys.exit(f"{kind}: HTTP {r.status_code}. Check the Earthdata token and that the GES DISC / "
                     "ASDC applications are approved in your Earthdata profile.")
        return r.raise_for_status()
    raise RuntimeError("unreachable")


# ── windows and granules ──────────────────────────────────────────────────────

def windows(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    """Complete two-week windows split on the 1st and the 15th, [a, b), with b <= end."""
    out = []
    d = start.replace(day=1 if start.day < 15 else 15)
    while True:
        nxt = d.replace(day=15) if d.day == 1 else (d.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
        if nxt > end:
            return out
        out.append((d, nxt))
        d = nxt


async def granules(c: httpx.AsyncClient, cid: str, a: dt.date, b: dt.date, lat: float, lon: float) -> list[dict]:
    bbox = f"{lon - 0.05:.4f},{lat - 0.05:.4f},{lon + 0.05:.4f},{lat + 0.05:.4f}"
    out, page = [], 1
    while True:
        r = await get(c, "cmr", CMR, params={"collection_concept_id": cid, "bounding_box": bbox,
                                             "temporal": f"{a}T00:00:00Z,{b}T00:00:00Z",
                                             "page_size": 2000, "page_num": page, "sort_key": "start_date"})
        items = r.json().get("items", [])
        for it in items:
            u = it["umm"]
            rng = u["TemporalExtent"]["RangeDateTime"]
            t0 = dt.datetime.fromisoformat(rng["BeginningDateTime"].replace("Z", "+00:00"))
            t1 = dt.datetime.fromisoformat(rng.get("EndingDateTime", rng["BeginningDateTime"]).replace("Z", "+00:00"))
            dap = next((x["URL"] for x in u.get("RelatedUrls", []) if x["URL"].startswith("https://opendap.")), None)
            if dap:
                out.append({"id": u["GranuleUR"], "url": dap, "t0": t0, "t1": t1})
        if len(items) < 2000:
            return out
        page += 1


def scene_time(g: dict, lon: float, instrument: str) -> dt.datetime:
    if instrument == "tropomi":     # sun-synchronous, ~13:30 local solar time; orbit granules span ~100 min
        mid = g["t0"] + (g["t1"] - g["t0"]) / 2
        base = dt.datetime.combine(mid.date(), dt.time(0), dt.timezone.utc) + dt.timedelta(hours=13.5 - lon / 15)
        return min((base + dt.timedelta(days=k) for k in (-1, 0, 1)), key=lambda t: abs(t - mid))
    return g["t0"] + (g["t1"] - g["t0"]) / 2


# ── wind: GEOS-FP boundary-layer mean ─────────────────────────────────────────

def _grads_sections(text: str) -> dict[str, list[float]]:
    """Values per variable from a GrADS/DAP2 .ascii response."""
    out: dict[str, list[float]] = {}
    cur = None
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and not parts[0].startswith("[") and parts[1].startswith("["):
            cur = parts[0]
            out[cur] = []
        elif cur and parts and parts[0].startswith("["):
            out[cur] += [float(p) for p in parts[1:] if p]
        elif cur and len(parts) >= 1 and parts[0] and not parts[0].startswith("["):
            try:                                  # 1-D coordinate rows: "1.0, 2.0, ..."
                out[cur] += [float(p) for p in parts if p]
            except ValueError:
                cur = None
    return out


def _grads_index(t: dt.datetime) -> float:
    """Fractional days in GrADS's 'days since 1-1-1' as served by NCCS (ordinal + 1)."""
    return t.toordinal() + 1 + (t.hour + t.minute / 60) / 24


async def _grads_chunks(c, url: str, vars_: list[str], k0: int, k1: int, tail: str, step: int = 40) -> dict:
    """The NCCS GrADS server spends ~0.85 s per time step and its gateway stops at 60 s: chunk."""
    out: dict[str, list[float]] = {v: [] for v in vars_}
    for a in range(k0, k1 + 1, step):
        b = min(k1, a + step - 1)
        q = ",".join(f"{v}[{a}:{b}]{tail}" for v in vars_)
        sec = _grads_sections((await get(c, "wind", f"{url}.ascii?{q}")).text)
        for v in vars_:
            out[v] += sec[v]
    return out


async def wind_series(c: httpx.AsyncClient, lat: float, lon: float, a: dt.date, b: dt.date, source: str) -> dict:
    """Boundary-layer wind (u, v) at the site for [a, b): GEOS-FP PBL mean or ERA5 100 m."""
    ta, tb = dt.datetime.combine(a, dt.time(0)), dt.datetime.combine(b, dt.time(0))
    if source == "era5":
        r = await get(c, "wind", "https://archive-api.open-meteo.com/v1/archive", params={
            "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "start_date": str(a),
            "end_date": str(b - dt.timedelta(days=1)), "hourly": "wind_speed_100m,wind_direction_100m",
            "wind_speed_unit": "ms", "timezone": "GMT", "models": "era5"})
        h = r.json()["hourly"]
        times, uu, vv = [], [], []
        for t, s, d in zip(h["time"], h["wind_speed_100m"], h["wind_direction_100m"]):
            if s is None or d is None:
                continue
            times.append(dt.datetime.fromisoformat(t))
            uu.append(-s * math.sin(math.radians(d)))      # direction the wind blows FROM
            vv.append(-s * math.cos(math.radians(d)))
        return {"t": times, "u": uu, "v": vv}
    t0 = 736665.0                              # 2017-12-01T00Z, first time step of both collections
    i_lat, i_lon = round((lat + 90) / 0.25), round((lon + 180) / 0.3125) % 1152
    k0, k1 = int((_grads_index(ta) - t0) * 8), int((_grads_index(tb) - t0) * 8)
    nv = await _grads_chunks(c, f"{GEOSFP}/inst3_3d_asm_Nv", ["u", "v", "h"], k0, k1,
                             f"[60:71][{i_lat}][{i_lon}]")
    pb = await _grads_chunks(c, f"{GEOSFP}/tavg1_2d_flx_Nx", ["pblh"], k0 * 3, k1 * 3,
                             f"[{i_lat}][{i_lon}]", step=60)
    nt = len(nv["u"]) // 12
    u = np.array(nv["u"][: nt * 12]).reshape(nt, 12)
    v = np.array(nv["v"][: nt * 12]).reshape(nt, 12)
    h = np.array(nv["h"][: nt * 12]).reshape(nt, 12)
    pblh = np.array(pb["pblh"])
    times = [ta + dt.timedelta(hours=3 * k) for k in range(nt)]
    uu, vv = [], []
    for k in range(nt):
        agl = h[k] - h[k, -1] + 60.0           # lowest model level is ~60 m above ground
        p = pblh[min(len(pblh) - 1, 3 * k)] if len(pblh) else 1000.0
        m = agl <= max(p, 150.0)
        m[-2:] = True                          # at least the two lowest levels
        uu.append(float(u[k, m].mean()))
        vv.append(float(v[k, m].mean()))
    return {"t": times, "u": uu, "v": vv}


def wind_at(ws: dict, t: dt.datetime) -> tuple[float, float]:
    t = t.replace(tzinfo=None)
    dt_s = (ws["t"][1] - ws["t"][0]).total_seconds() if len(ws["t"]) > 1 else 3600
    x = (t - ws["t"][0]).total_seconds() / dt_s
    k = max(0, min(len(ws["t"]) - 2, int(x)))
    f = min(1.0, max(0.0, x - k))
    return ws["u"][k] * (1 - f) + ws["u"][k + 1] * f, ws["v"][k] * (1 - f) + ws["v"][k + 1] * f


# ── NO2 through OPeNDAP (DAP4 CSV) ────────────────────────────────────────────

def _csv_values(text: str) -> list[float]:
    vals = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        for p in parts[1:]:
            try:
                vals.append(float(p))
            except ValueError:
                pass
    return vals


async def dap(c: httpx.AsyncClient, url: str, var: str, sel: str = "") -> list[float]:
    ce = urllib.parse.quote(f"/{var}{sel}", safe="/:")
    r = await get(c, "no2", f"{url}.dap.csv?dap4.ce={ce}")
    return _csv_values(r.text)


def _block(lat2d, lon2d, lat, lon, max_km):
    """Nearest point of a coarse (strided) swath grid; the caller widens the block by one stride."""
    d = (((lat2d - lat) * 110.57) ** 2 + ((lon2d - lon) * 111.32 * math.cos(math.radians(lat))) ** 2) ** 0.5
    if not np.isfinite(d).any() or np.nanmin(d) > max_km:
        return None
    i, j = np.unravel_index(np.nanargmin(d), d.shape)
    return int(i), int(j)


class Reader:
    """Fetch good NO2 pixels (lat, lon, molec/cm2) within ~HALF_KM of a point."""

    def __init__(self, instrument: str):
        self.inst = instrument
        self.l3_grid = None
        self.lock = asyncio.Lock()

    async def pixels(self, c, g, lat, lon):
        if self.inst == "tempo-l3":
            return await self._tempo_l3(c, g, lat, lon)
        if self.inst == "tempo-l2":
            return await self._swath(c, g, lat, lon, "geolocation/latitude", "geolocation/longitude",
                                     "mirror_step", 2048, (4, 32), (10, 22), tempo=True, max_km=60)
        return await self._swath(c, g, lat, lon, "PRODUCT/latitude", "PRODUCT/longitude",
                                 "PRODUCT/scanline", 450, (10, 15), (9, 14), tempo=False, max_km=60)

    async def _tempo_l3(self, c, g, lat, lon):
        async with self.lock:                  # the grid is the same in every granule: read it once
            if self.l3_grid is None:
                la = np.array(await dap(c, g["url"], "latitude"))
                lo = np.array(await dap(c, g["url"], "longitude"))
                self.l3_grid = (la, lo)
        la, lo = self.l3_grid
        i0, j0 = int(np.abs(la - lat).argmin()), int(np.abs(lo - lon).argmin())
        di = math.ceil(HALF_KM / 110.57 / abs(la[1] - la[0]))
        dj = math.ceil(HALF_KM / (111.32 * math.cos(math.radians(lat))) / abs(lo[1] - lo[0]))
        ia, ib, ja, jb = max(0, i0 - di), min(len(la) - 1, i0 + di), max(0, j0 - dj), min(len(lo) - 1, j0 + dj)
        sel = f"[0:0][{ia}:{ib}][{ja}:{jb}]"
        no2 = np.array(await dap(c, g["url"], "product/vertical_column_troposphere", sel))
        qa = np.array(await dap(c, g["url"], "product/main_data_quality_flag", sel))
        cf = np.array(await dap(c, g["url"], "support_data/eff_cloud_fraction", sel))
        shape = (ib - ia + 1, jb - ja + 1)
        if not (no2.size == qa.size == cf.size == shape[0] * shape[1]):
            raise ValueError(f"unexpected sizes {no2.size} {qa.size} {cf.size} for {shape}")
        lat2d, lon2d = np.meshgrid(la[ia:ib + 1], lo[ja:jb + 1], indexing="ij")
        good = (qa == 0) & (cf < 0.2) & (no2 > -1e20) & (no2 < 1e20) & np.isfinite(no2)
        return lat2d.ravel()[good], lon2d.ravel()[good], no2[good]

    async def _swath(self, c, g, lat, lon, vlat, vlon, vrow, ncol, stride, half, tempo, max_km):
        nrow = len(await dap(c, g["url"], vrow))
        if nrow < 2:
            return None
        cs = f"[0:{stride[0]}:{nrow - 1}][0:{stride[1]}:{ncol - 1}]"
        cs = cs if tempo else "[0:0]" + cs
        la = np.array(await dap(c, g["url"], vlat, cs))
        lo = np.array(await dap(c, g["url"], vlon, cs))
        shp = (len(range(0, nrow, stride[0])), len(range(0, ncol, stride[1])))
        if la.size != shp[0] * shp[1]:
            raise ValueError(f"coarse grid {la.size} != {shp}")
        la, lo = la.reshape(shp), lo.reshape(shp)
        bad = (np.abs(la) > 90) | (np.abs(lo) > 180)
        la[bad], lo[bad] = np.nan, np.nan
        hit = _block(la, lo, lat, lon, max_km)
        if hit is None:
            return None
        i0, j0 = hit[0] * stride[0], hit[1] * stride[1]
        ia, ib = max(0, i0 - half[0] - stride[0]), min(nrow - 1, i0 + half[0] + stride[0])
        ja, jb = max(0, j0 - half[1] - stride[1]), min(ncol - 1, j0 + half[1] + stride[1])
        sel = f"[{ia}:{ib}][{ja}:{jb}]" if tempo else f"[0:0][{ia}:{ib}][{ja}:{jb}]"
        n = (ib - ia + 1) * (jb - ja + 1)
        la = np.array(await dap(c, g["url"], vlat, sel))
        lo = np.array(await dap(c, g["url"], vlon, sel))
        if tempo:
            no2 = np.array(await dap(c, g["url"], "product/vertical_column_troposphere", sel))
            qa = np.array(await dap(c, g["url"], "product/main_data_quality_flag", sel))
            cf = np.array(await dap(c, g["url"], "support_data/eff_cloud_fraction", sel))
            ok = (qa == 0) & (cf < 0.2)
        else:
            no2 = np.array(await dap(c, g["url"], "PRODUCT/nitrogendioxide_tropospheric_column", sel))
            qa = np.array(await dap(c, g["url"], "PRODUCT/qa_value", sel))
            qa = qa * 0.01 if qa.size and np.nanmax(qa) > 1.5 else qa     # stored as uint8 x 0.01
            ok = qa >= 0.75
            no2 = no2 * MOLEC_CM2_PER_MOL_M2
        if not (la.size == lo.size == no2.size == qa.size == n):
            raise ValueError(f"unexpected sizes for block of {n}")
        ok &= np.isfinite(no2) & (np.abs(no2) < 1e20) & (np.abs(la) <= 90)
        return la[ok], lo[ok], no2[ok]


# ── rotation, oversampling, wedge ─────────────────────────────────────────────

CENTERS = np.arange(-HALF_KM + GRID_KM / 2, HALF_KM, GRID_KM)
GX, GY = np.meshgrid(CENTERS, CENTERS)           # x downwind, y crosswind
GR = np.hypot(GX, GY)
GTH = np.degrees(np.arctan2(GY, GX))
DOWN = (GR >= WEDGE_R[0]) & (GR <= WEDGE_R[1]) & (np.abs(GTH) <= WEDGE_DEG)
UP = (GR >= WEDGE_R[0]) & (GR <= WEDGE_R[1]) & (np.abs(GTH) >= 180 - WEDGE_DEG)
DISK = GR <= WEDGE_R[1]


def rotate_scene(plat, plon, val, lat, lon, u, v, r_km):
    """Mean field of one scene on the wind-aligned grid (NaN where no pixel within r_km)."""
    x = (plon - lon) * 111.32 * math.cos(math.radians(lat))
    y = (plat - lat) * 110.57
    s = math.hypot(u, v)
    xr, yr = (x * u + y * v) / s, (-x * v + y * u) / s
    keep = (np.abs(xr) < HALF_KM + r_km) & (np.abs(yr) < HALF_KM + r_km)
    xr, yr, val = xr[keep], yr[keep], val[keep]
    if not val.size:
        return None
    d2 = (GX.ravel()[None, :] - xr[:, None]) ** 2 + (GY.ravel()[None, :] - yr[:, None]) ** 2
    w = d2 <= r_km ** 2
    cnt = w.sum(0)
    tot = (w * val[:, None]).sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        f = np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan).reshape(GX.shape)
    if np.isfinite(f[DISK]).mean() < MIN_DISK_COVER:
        return None
    return f


def wedge(f, mask):
    x = f[mask]
    x = x[np.isfinite(x)]
    return float(x.mean()) if x.size >= max(3, mask.sum() // 3) else None


# ── run ───────────────────────────────────────────────────────────────────────

async def run(args) -> None:
    out = Path(args.out)
    cache = out / "cache" / args.instrument
    cache.mkdir(parents=True, exist_ok=True)
    inst = INSTRUMENTS[args.instrument]
    cids = inst["cid"] if isinstance(inst["cid"], list) else [inst["cid"]]
    lat, lon = args.lat, args.lon
    end = dt.date.fromisoformat(args.end) if args.end else dt.date.today()
    wins = windows(dt.date.fromisoformat(args.start), end)
    token = os.environ.get("EARTHDATA_TOKEN", "").strip()
    if args.token_file:
        token = Path(args.token_file).read_text().strip()
    if not token and not args.list_only:
        sys.exit("No Earthdata token: set EARTHDATA_TOKEN or pass --token-file, or use --list-only.")
    pub = httpx.AsyncClient(timeout=180, headers={"User-Agent": UA}, follow_redirects=True)
    auth = httpx.AsyncClient(timeout=180, follow_redirects=True,
                             headers={"User-Agent": UA, "Authorization": f"Bearer {token}"}) if token else None
    reader = Reader(args.instrument)
    sem = asyncio.Semaphore(args.concurrency)
    t_start = time.monotonic()
    results, fields = [], {}

    async def one(g, u, v):
        f_path = cache / (re.sub(r"[^A-Za-z0-9._-]", "_", g["id"]) + ".npy")
        if f_path.exists():
            arr = np.load(f_path)
            return None if arr.size == 1 else arr
        async with sem:
            try:
                px = await reader.pixels(auth, g, lat, lon)
            except (httpx.HTTPError, ValueError) as e:
                print(f"  skip {g['id'][-60:]}: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
                return None
        f = rotate_scene(*px, lat, lon, u, v, inst["r_km"]) if px and px[2].size else None
        np.save(f_path, f if f is not None else np.array([np.nan]))
        return f

    try:
        for a, b in wins:
            gs = []
            for cid in cids:
                gs += await granules(pub, cid, a, b, lat, lon)
            ws = await wind_series(pub, lat, lon, a, b, args.wind)
            todo, speeds = [], []
            for g in gs:
                u, v = wind_at(ws, scene_time(g, lon, args.instrument))
                s = math.hypot(u, v)
                if s >= MIN_WIND:
                    todo.append((g, u, v))
                    speeds.append(s)
            if args.max_scenes and len(todo) > args.max_scenes:      # spread evenly through the window
                step = len(todo) / args.max_scenes
                keep = [int(k * step) for k in range(args.max_scenes)]
                todo = [todo[k] for k in keep]
                speeds = [speeds[k] for k in keep]
            rec = {"start": str(a), "end": str(b), "granules": len(gs), "windy": len(todo),
                   "mean_wind": round(float(np.mean(speeds)), 2) if speeds else None}
            if not args.list_only and todo:
                fs = await asyncio.gather(*(one(g, u, v) for g, u, v in todo))
                fs = [f for f in fs if f is not None]
                rec["scenes"] = len(fs)
                if fs:
                    stack = np.stack(fs)
                    with np.errstate(invalid="ignore"), warnings.catch_warnings():
                        warnings.simplefilter("ignore", RuntimeWarning)
                        F = np.nanmean(stack, axis=0)
                    fields[str(a)] = F
                    d, up = wedge(F, DOWN), wedge(F, UP)
                    rec.update(down=d, up=up, enh=(d - up) if d is not None and up is not None else None)
            results.append(rec)
            print(json.dumps(rec), flush=True)
            (out / f"{args.instrument}.json").write_text(json.dumps(
                {"instrument": args.instrument, "lat": lat, "lon": lon, "windows": results,
                 "cost": METER.report(), "wall_seconds": round(time.monotonic() - t_start, 1)}, indent=1))
    finally:
        await pub.aclose()
        if auth:
            await auth.aclose()

    # Background-subtracted version and z-scores against the baseline windows.
    ba, bb = dt.date.fromisoformat(args.baseline[0]), dt.date.fromisoformat(args.baseline[1])
    base = [k for k in fields if ba <= dt.date.fromisoformat(k) < bb]
    if base:
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            B = np.nanmean(np.stack([fields[k] for k in base]), axis=0)
        ub = wedge(B, UP)
        for rec in results:
            F = fields.get(rec["start"])
            if F is None or not ub:
                continue
            uf = wedge(F, UP)
            if uf is None:
                continue
            R = F - (uf / ub) * B
            rec["enh_bg"] = wedge(R, DOWN)
        for key in ("enh", "enh_bg"):
            vals = [r[key] for r in results if r["start"] in base and r.get(key) is not None]
            if len(vals) >= 3:
                mu, sd = float(np.mean(vals)), float(np.std(vals, ddof=1))
                for r in results:
                    if r.get(key) is not None and sd > 0:
                        r[f"z_{key}"] = round((r[key] - mu) / sd, 2)
    summary = {"instrument": args.instrument, "lat": lat, "lon": lon, "baseline": args.baseline,
               "max_scenes": args.max_scenes, "wind": args.wind, "concurrency": args.concurrency, "windows": results,
               "cost": METER.report(), "wall_seconds": round(time.monotonic() - t_start, 1)}
    (out / f"{args.instrument}.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({"cost": summary["cost"], "wall_seconds": summary["wall_seconds"]}))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--instrument", choices=sorted(INSTRUMENTS), default="tempo-l3")
    p.add_argument("--lat", type=float, default=COLOSSUS2_GEN[0])
    p.add_argument("--lon", type=float, default=COLOSSUS2_GEN[1])
    p.add_argument("--start", default="2024-12-01")
    p.add_argument("--end", default=None, help="exclusive; default today")
    p.add_argument("--baseline", nargs=2, default=["2024-12-01", "2025-07-01"],
                   help="pre-operation windows [start, end) (the paper uses Dec 2024 to Jun 2025)")
    p.add_argument("--wind", choices=["era5", "geosfp"], default="era5",
                   help="ERA5 100 m via Open-Meteo (one fast call) or GEOS-FP PBL mean via NCCS (slow)")
    p.add_argument("--max-scenes", type=int, default=0, help="cap scenes per window (0 = all)")
    p.add_argument("--concurrency", type=int, default=6)
    p.add_argument("--token-file", default=None)
    p.add_argument("--list-only", action="store_true", help="CMR and wind only; no NO2, no token")
    p.add_argument("--out", required=True)
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
