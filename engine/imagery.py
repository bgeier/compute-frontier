"""Yearly Sentinel-2 chips per campus, made from Copernicus data instead of EOX's NC-licensed tiles.

For a campus and a year: search Microsoft Planetary Computer's `sentinel-2-l2a` STAC collection
(keyless) for June-September scenes, read only a ~2.5 x 2.5 km window from each Cloud-Optimized
GeoTIFF, mask clouds with the scene classification layer (SCL), take a per-pixel median of
B04/B03/B02 and apply one fixed reflectance stretch so years compare. Output, under the atlas cache:

    imagery/<campus-slug>/<year>.webp
    imagery/<campus-slug>/index.json      scene ids, dates, cloud cover and clear fraction per year

ATLAS_IMAGERY_DIR moves the output (the imagery workflow writes straight to the data branch's imagery/).

Credit: "Contains modified Copernicus Sentinel data <year>". STAC responses are untrusted data:
only ids, dates, numbers and the asset hrefs (checked to be on Planetary Computer's blob host) are used.

    python -m engine.imagery --campus epoch:colossus-2 --years 2019-2026
    python -m engine.imagery --workers 4          # every Epoch campus, skipping chips already made
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import httpx
import numpy as np

from .config import HTTPX_VERIFY
from .datacenters import DIR as ATLAS_DIR, UA, get as get_site, ids as site_ids

log = logging.getLogger("atlas.imagery")

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-2-l2a"
BLOB_HOST = "sentinel2l2a01.blob.core.windows.net"
OUT = Path(os.environ["ATLAS_IMAGERY_DIR"]) if os.environ.get("ATLAS_IMAGERY_DIR") else ATLAS_DIR / "imagery"

SIZE_PX = 256            # 256 px x 10 m = 2.56 km on a side
RES_M = 10
SEASON = ("06-01", "09-30")
MAX_TILE_CLOUD = 60      # tile-level filter; the SCL mask decides per pixel
MAX_SCENES = 16          # least cloudy distinct dates per year
MIN_CLEAR = 0.5          # a scene counts only if this share of the window is clear
CLEAR_SCL = (4, 5, 6, 7, 11)   # vegetation, bare soil, water, unclassified, snow
STRETCH = (0.0, 0.30)    # surface reflectance mapped to 0..255, the same for every year
GAMMA = 1 / 1.6
FIRST_YEAR = 2017
PRECISE = ("epoch", "exact")   # geocode qualities precise enough for a 2.5 km chip
MOVED_DEG = 0.002              # ~200 m: a campus moved further than this gets its chips redone

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "3")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")
os.environ.setdefault("VSI_CACHE", "TRUE")

_token: dict = {}
_token_lock = threading.Lock()


def slug(campus_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", campus_id.lower()).strip("-")


def _client() -> httpx.Client:
    # retries: connection failures only (Planetary Computer drops the odd TLS handshake)
    return httpx.Client(timeout=60, verify=HTTPX_VERIFY, headers={"User-Agent": UA},
                        transport=httpx.HTTPTransport(retries=3, verify=HTTPX_VERIFY))


def _sas(c: httpx.Client) -> str:
    with _token_lock:   # campuses run in threads (--workers)
        if not _token or _token["exp"] - time.time() < 300:
            r = c.get(SAS).raise_for_status().json()
            _token.update(token=r["token"], exp=time.time() + 45 * 60)   # tokens last ~1 h; renew early
        return _token["token"]


def _signed(c: httpx.Client, href: str) -> str:
    u = urlparse(href)
    if u.scheme != "https" or u.hostname != BLOB_HOST:
        raise ValueError(f"unexpected asset host: {u.hostname}")
    return f"{href.split('?')[0]}?{_sas(c)}"


def _utm_grid(lat: float, lon: float):
    """The chip's grid: SIZE_PX square in the campus's UTM zone, centred on it, the same every year."""
    from rasterio.crs import CRS
    from rasterio.transform import from_origin
    from rasterio.warp import transform as warp_xy
    epsg = (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1
    crs = CRS.from_epsg(epsg)
    (x,), (y,) = warp_xy("EPSG:4326", crs, [lon], [lat])
    half = SIZE_PX * RES_M / 2
    # snap to the 10 m grid so the same pixels come back every year
    x0, y0 = round((x - half) / RES_M) * RES_M, round((y + half) / RES_M) * RES_M
    return crs, from_origin(x0, y0, RES_M, RES_M)


def search(c: httpx.Client, lat: float, lon: float, year: int) -> list[dict]:
    """Least cloudy scene per date over the campus, June-September."""
    body = {"collections": ["sentinel-2-l2a"],
            "intersects": {"type": "Point", "coordinates": [lon, lat]},
            "datetime": f"{year}-{SEASON[0]}T00:00:00Z/{year}-{SEASON[1]}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": MAX_TILE_CLOUD}},
            "limit": 200}
    feats, url = [], STAC
    while url and len(feats) < 1000:
        r = c.post(url, json=body).raise_for_status().json()
        feats += r.get("features", [])
        nxt = next((l for l in r.get("links", []) if l.get("rel") == "next"), None)
        url, body = (nxt["href"], nxt.get("body", body)) if nxt and nxt.get("method", "GET") == "POST" else (None, None)
    by_date: dict[str, dict] = {}
    for f in feats:
        p = f.get("properties", {})
        date = str(p.get("datetime", ""))[:10]
        cc = float(p.get("eo:cloud_cover", 100))
        if not date or any(b not in f.get("assets", {}) for b in ("B04", "B03", "B02", "SCL")):
            continue
        if date not in by_date or cc < by_date[date]["cloud_cover"]:
            by_date[date] = {"id": str(f.get("id"))[:120], "date": date, "cloud_cover": round(cc, 1),
                             "baseline": str(p.get("s2:processing_baseline", "")),
                             "offset": float(p.get("s2:boa_add_offset", 0) or 0),   # absent before baseline 04.00
                             "hrefs": {b: f["assets"][b]["href"] for b in ("B04", "B03", "B02", "SCL")}}
    return sorted(by_date.values(), key=lambda s: s["cloud_cover"])[:MAX_SCENES]


def _offset(scene: dict) -> float:
    # Baseline 04.00 (from 25 Jan 2022) adds +1000 to every DN; reflectance = (DN + offset) / 10000.
    if scene["offset"]:
        return scene["offset"]
    try:
        return -1000.0 if float(scene["baseline"]) >= 4.0 else 0.0
    except ValueError:
        return 0.0


def _read_scene(c: httpx.Client, scene: dict, crs, tf) -> tuple[np.ndarray, np.ndarray] | None:
    """(3, H, W) reflectance with NaN only where empty, and the clear mask."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    def band(name: str, resampling) -> np.ndarray:
        with rasterio.open(_signed(c, scene["hrefs"][name])) as src, \
                WarpedVRT(src, crs=crs, transform=tf, width=SIZE_PX, height=SIZE_PX,
                          resampling=resampling, src_nodata=0, nodata=0) as vrt:
            return vrt.read(1)

    scl = band("SCL", Resampling.nearest)
    clear = np.isin(scl, CLEAR_SCL)
    if clear.mean() < MIN_CLEAR:
        return None
    rgb = np.stack([band(b, Resampling.bilinear).astype("float32") for b in ("B04", "B03", "B02")])
    data = (rgb > 0).all(axis=0)
    rgb = (rgb + _offset(scene)) / 10000.0
    rgb[:, ~data] = np.nan
    return rgb, clear & data


def chip(campus_id: str, year: int, c: httpx.Client | None = None) -> dict:
    """Make one chip; returns its index entry."""
    from PIL import Image
    site = get_site(campus_id)
    if not site or site.get("lat") is None:
        raise ValueError(f"no location for {campus_id}")
    own = c is None
    c = c or _client()
    t0 = time.time()
    try:
        crs, tf = _utm_grid(site["lat"], site["lon"])
        scenes = search(c, site["lat"], site["lon"], year)
        _sas(c)   # once, before the threads share it
        with ThreadPoolExecutor(6) as pool:
            reads = list(pool.map(lambda s: _read_scene(c, s, crs, tf), scenes))
    finally:
        if own:
            c.close()
    used = [(s, r) for s, r in zip(scenes, reads) if r is not None]
    entry = {"year": year, "searched": len(scenes), "scenes": [], "clear_scenes": len(used),
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "crs": str(crs), "bounds": list(tf * (0, 0)) + list(tf * (SIZE_PX, SIZE_PX)),
             "credit": f"Contains modified Copernicus Sentinel data {year}"}
    for s, (_, valid) in used:
        entry["scenes"].append({k: s[k] for k in ("id", "date", "cloud_cover", "baseline")}
                               | {"clear": round(float(valid.mean()), 3)})
    entry["scenes"].sort(key=lambda s: s["date"])
    if not used:
        entry["seconds"] = round(time.time() - t0, 1)
        return entry
    stack = np.stack([r[0] for _, r in used])                  # (N, 3, H, W)
    clear = np.stack([r[1] for _, r in used])[:, None]         # (N, 1, H, W)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # all-NaN pixels stay NaN
        med = np.nanmedian(np.where(clear, stack, np.nan), axis=0)
        # Bright roofs are often classed as cloud in every scene: fill those from the unmasked median.
        hole = ~np.isfinite(med)
        entry["filled"] = round(1 - float(hole.any(axis=0).mean()), 3)   # share with a clear median
        med[hole] = np.nanmedian(stack, axis=0)[hole]
    lo, hi = STRETCH
    img = np.clip((np.nan_to_num(med, nan=0.0) - lo) / (hi - lo), 0, 1) ** GAMMA
    img = (img * 255 + 0.5).astype("uint8").transpose(1, 2, 0)
    d = OUT / slug(campus_id)
    d.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img, "RGB").save(d / f"{year}.webp", "WEBP", quality=82, method=6)
    entry["bytes"] = (d / f"{year}.webp").stat().st_size
    entry["seconds"] = round(time.time() - t0, 1)
    return entry


def _index(campus_id: str) -> dict:
    p = OUT / slug(campus_id) / "index.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {"campus": campus_id, "years": {}}


def _save_index(campus_id: str, idx: dict) -> None:
    p = OUT / slug(campus_id) / "index.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, indent=1, sort_keys=True))
    tmp.replace(p)


def _done(campus_id: str, year: int, idx: dict) -> bool:
    """A chip exists and was made after its season closed (an in-season chip is redone)."""
    e = idx["years"].get(str(year))
    if not e or not (OUT / slug(campus_id) / f"{year}.webp").exists():
        return False
    return e.get("generated_at", "") >= f"{year}-{SEASON[1]}"


def _campus(c: httpx.Client, cid: str, years: list[int], this_year: int, force: bool) -> int:
    """Make the missing chips of one campus; returns how many were made."""
    site = get_site(cid)
    if not site or site.get("lat") is None or site.get("geocode_quality") not in PRECISE:
        log.info("imagery %s: skipped, location %s", cid, (site or {}).get("geocode_quality", "unknown"))
        return 0
    idx = _index(cid)
    if idx.get("lat") is not None and (abs(idx["lat"] - site["lat"]) > MOVED_DEG or abs(idx["lon"] - site["lon"]) > MOVED_DEG):
        log.info("imagery %s: location moved, redoing every year", cid)
        force = True
    idx.update(campus=cid, lat=site["lat"], lon=site["lon"])
    made = 0
    for y in years:
        if y > this_year or (not force and _done(cid, y, idx)):
            continue
        try:
            e = chip(cid, y, c)
        except Exception as ex:   # noqa: BLE001: one bad year mustn't stop the rest
            log.warning("imagery %s %s failed: %s", cid, y, ex)
            continue
        log.info("imagery %s %s: %d/%d clear scenes, %.1fs", cid, y, e["clear_scenes"], e["searched"], e["seconds"])
        idx["years"][str(y)] = e
        _save_index(cid, idx)
        made += e.get("bytes", 0) > 0
    _save_index(cid, idx)
    return made


def refresh(campus_ids: list[str] | None = None, years: list[int] | None = None, force: bool = False,
            workers: int = 1) -> int:
    campus_ids = campus_ids or site_ids("epoch")
    this_year = time.gmtime().tm_year
    years = years or list(range(FIRST_YEAR, this_year + 1))
    with _client() as c:
        _sas(c)   # once, before the threads share it
        with ThreadPoolExecutor(max(1, workers)) as pool:
            made = sum(pool.map(lambda cid: _campus(c, cid, years, this_year, force), campus_ids))
    log.info("imagery: %d chips made for %d campuses", made, len(campus_ids))
    return made


def _years(s: str) -> list[int]:
    out: list[int] = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--campus", action="append", help="campus id, e.g. epoch:colossus-2 (repeatable; default all Epoch)")
    ap.add_argument("--years", type=_years, help="e.g. 2019-2026 or 2019,2023")
    ap.add_argument("--force", action="store_true", help="redo chips that already exist")
    ap.add_argument("--workers", type=int, default=1, help="campuses to work on at once")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    refresh(a.campus, a.years, a.force, a.workers)


if __name__ == "__main__":
    main()
