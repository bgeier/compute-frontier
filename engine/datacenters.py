"""Data center atlas: every known data center, from free sources, with a dossier per site.

Sources (see docs/SPEC-poc.md):
  epoch      Epoch AI "AI data centers" (CC-BY 4.0): large AI campuses with rich facts + timeline.
             Locations come from the points on Epoch's own map page; a campus missing there is
             geocoded from its street address with Nominatim (cached forever).
  osm        OpenStreetMap data centers via Overpass, queried region by region with backoff.
  peeringdb  PeeringDB colocation facilities.
  underwater Hand-researched subsea deployments and historical pilots.

Everything is cached in runs/datacenters/. A refresh that fails keeps the last good cache, so a
flaky source never empties the map. Text from these sources is untrusted data.
"""
from __future__ import annotations

import asyncio
import csv
import html
import io
import json
import logging
import os
import re
import time
from pathlib import Path

import httpx

from .config import CONFIG, HTTPX_VERIFY

log = logging.getLogger("atlas.datacenters")

# ATLAS_CACHE_DIR lets the GitHub Actions refresh keep its caches on the data branch checkout.
DIR: Path = Path(os.environ["ATLAS_CACHE_DIR"]) if os.environ.get("ATLAS_CACHE_DIR") else CONFIG.runs_dir / "datacenters"
# SEC fair access asks for a contact in the User-Agent: a project address, never a personal one.
UA = f"compute-frontier/0.1 (+https://github.com/bgeier/compute-frontier{'; ' + os.environ['ATLAS_CONTACT'] if os.environ.get('ATLAS_CONTACT') else ''})"
# SEC refuses a User-Agent with a URL in it (403), and wants "Name contact" as in its examples.
SEC_UA = f"Compute Frontier {os.environ.get('ATLAS_CONTACT', '')}".strip()
# PUBLIC=1 leaves out sources not cleared for republishing (PeeringDB, Yahoo prices): see docs/PLAN-public.md.
PUBLIC = os.environ.get("PUBLIC") == "1"
MAX_AGE = 7 * 86400

EPOCH_SITES = "https://epoch.ai/data/data_centers/data_centers.csv"
EPOCH_TIMELINES = "https://epoch.ai/data/data_centers/data_center_timelines.csv"
EPOCH_MAP = "https://epoch.ai/data/ai-data-centers/map"
PEERINGDB = "https://www.peeringdb.com/api/fac?depth=0"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]

# Overpass regions (south, west, north, east), densest and most important first.
OSM_REGIONS: list[tuple[str, tuple[float, float, float, float]]] = [
    ("us-n-virginia", (38.5, -78.2, 39.4, -77.0)),
    ("us-east", (24.0, -90.0, 50.0, -66.0)),
    ("us-central", (24.0, -105.0, 50.0, -90.0)),
    ("us-west", (24.0, -125.0, 50.0, -105.0)),
    ("canada-alaska", (50.0, -170.0, 72.0, -50.0)),
    ("latin-america", (-56.0, -120.0, 24.0, -30.0)),
    ("europe-west", (35.0, -11.0, 72.0, 10.0)),
    ("europe-east", (35.0, 10.0, 72.0, 40.0)),
    ("middle-east-africa", (-36.0, -20.0, 35.0, 60.0)),
    ("russia-central-asia", (35.0, 40.0, 78.0, 180.0)),
    ("china", (18.0, 73.0, 35.0, 125.0)),
    ("south-asia", (5.0, 60.0, 35.0, 73.0)),
    ("east-asia", (20.0, 125.0, 46.0, 150.0)),
    ("southeast-asia", (-11.0, 92.0, 18.0, 141.0)),
    ("oceania", (-48.0, 110.0, -11.0, 180.0)),
]

_sites: dict[str, dict] = {}       # id -> full record
_task: asyncio.Task | None = None
_lock = asyncio.Lock()


# ── cache helpers ─────────────────────────────────────────────────────────────

def _path(name: str) -> Path:
    return DIR / name


def _read(name: str, default):
    try:
        return json.loads(_path(name).read_text())
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> None:
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(p)


def _stale(name: str) -> bool:
    try:
        return time.time() - _path(name).stat().st_mtime > MAX_AGE
    except OSError:
        return True


def _num(s) -> float | None:
    try:
        v = float(str(s).replace(",", ""))
        return v if v == v else None   # NaN -> None
    except (TypeError, ValueError):
        return None


# ── Epoch AI ──────────────────────────────────────────────────────────────────

_TAG = re.compile(r"\s*#(\w+)\s*$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
# Words Epoch uses when a timeline entry is its own judgment rather than something reported or seen.
_INFERRED = re.compile(r"\b(based on|assum\w*|estimat\w*|suggest\w*|expect\w*|likely|probabl\w*|believe\w*|"
                       r"suspect\w*|presum\w*|infer\w*|we think|appears? to|implies)\b", re.I)


def _basis(t: dict, today: str) -> dict:
    """How a timeline entry is supported: links it cites, and whether it's Epoch's inference.

    basis: "inferred" (Epoch reasoning from several signals, links or not), "cited" (states what
    the linked sources say), or "observed" (no link: Epoch's own observation, usually imagery).
    """
    text = " ".join(x for x in (t.get("status"), t.get("notes")) if x)
    links, seen = [], set()
    for title, url in _LINK.findall(text):
        if url not in seen:
            seen.add(url)
            links.append({"title": title, "url": url})
    basis = "inferred" if _INFERRED.search(text) else "cited" if links else "observed"
    return {"basis": basis, "links": links, "projected": bool(t.get("date")) and t["date"] > today}


def _tagged(s: str) -> list[dict]:
    out = []
    for part in (s or "").split(","):
        part = part.strip()
        if not part:
            continue
        m = _TAG.search(part)
        out.append({"name": _TAG.sub("", part).strip(), "confidence": m.group(1) if m else None})
    return out


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _status(s: str) -> str:
    s = (s or "").lower()
    if "operat" in s:
        return "operational"
    if "construct" in s or "build" in s:
        return "under construction"
    if "plan" in s or "announc" in s or "permit" in s:
        return "planned"
    return "unknown"


async def _fetch_epoch(c: httpx.AsyncClient) -> None:
    sites = (await c.get(EPOCH_SITES)).raise_for_status().text
    tl = (await c.get(EPOCH_TIMELINES)).raise_for_status().text
    timelines: dict[str, list] = {}
    for r in csv.DictReader(io.StringIO(tl)):
        timelines.setdefault(r.get("Data center", ""), []).append({
            "date": r.get("Date", ""),
            "status": r.get("Construction status", ""),
            "buildings": _num(r.get("Buildings operational")),
            "it_power_mw": _num(r.get("IT power (MW)")),
            "power_mw": _num(r.get("Power (MW)")),
            "h100e": _num(r.get("H100 equivalents")),
            "capex_usd_bn": _num(r.get("Total capital cost (2025 USD billions)")),
            "water_mgd": _num(r.get("Water use (MGD)")),
        })
    out = []
    for r in csv.DictReader(io.StringIO(sites)):
        name = (r.get("Name") or "").strip()
        if not name:
            continue
        tline = sorted(timelines.get(name, []), key=lambda x: x["date"])
        today = time.strftime("%Y-%m-%d", time.gmtime())
        past = [t for t in tline if t["date"] and t["date"] <= today]
        out.append({
            "id": f"epoch:{_slug(name)}",
            "source": "epoch",
            "name": name,
            "operator": ", ".join(o["name"] for o in _tagged(r.get("Owner", ""))),
            "owners": _tagged(r.get("Owner", "")),
            "users": _tagged(r.get("Users", "")),
            "project": r.get("Project") or None,
            "country": r.get("Country") or None,
            "address": r.get("Address") or None,
            "power_mw": _num(r.get("Current power (MW)")),
            "h100e": _num(r.get("Current H100 equivalents")),
            "capex_usd_bn": _num(r.get("Current total capital cost (2025 USD billions)")),
            "chips": [x.strip() for x in (r.get("All chip types") or "").split(",") if x.strip()],
            "investors": _tagged(r.get("Investors", "")),
            "builders": _tagged(r.get("Construction companies", "")),
            "energy": _tagged(r.get("Energy companies", "")),
            "status": _status(past[-1]["status"]) if past else ("planned" if tline else "unknown"),
            "timeline": tline,
            "sources": [{"title": t, "url": u} for t, u in _LINK.findall(r.get("Selected Sources") or "")],
            "calc_sheet": r.get("Calculations sheet") or None,
        })
    _write("epoch.json", {"fetched_at": time.time(), "sites": out})
    log.info("epoch: %d campuses", len(out))


_ISLAND = re.compile(r'<astro-island[^>]*?component-url="[^"]*SearchFilterMap[^"]*"[^>]*?props="([^"]*)"')


def _astro(v):
    """Undo Astro's island-prop encoding: every value is [kind, value]; 0 = plain, 1 = array."""
    if isinstance(v, list) and len(v) == 2 and isinstance(v[0], int):
        kind, x = v
        if kind == 1 and isinstance(x, list):
            return [_astro(i) for i in x]
        return _astro(x) if isinstance(x, dict) else x
    if isinstance(v, dict):
        return {k: _astro(x) for k, x in v.items()}
    return v


async def _fetch_epoch_map(c: httpx.AsyncClient) -> None:
    """Epoch's map page embeds a point and dated notes per campus; far better than geocoding."""
    page = (await c.get(EPOCH_MAP)).raise_for_status().text
    m = _ISLAND.search(page)
    if not m:
        raise ValueError("no SearchFilterMap data on the Epoch map page (layout changed?)")
    out = {}
    for d in _astro(json.loads(html.unescape(m.group(1)))).get("dataCenters", []):
        ll = d.get("lngLat") or []
        if not d.get("id") or len(ll) != 2 or not all(isinstance(x, (int, float)) for x in ll):
            continue
        out[d["id"]] = {"lat": float(ll[1]), "lon": float(ll[0]),
                        "notes": {t["date"]: t["notes"] for t in d.get("timeline") or []
                                  if isinstance(t, dict) and t.get("date") and t.get("notes")}}
    if not out:
        raise ValueError("Epoch map page had no campus points")
    _write("epoch_map.json", {"fetched_at": time.time(), "sites": out})
    log.info("epoch map: %d campus points", len(out))


async def _geocode_epoch(c: httpx.AsyncClient) -> None:
    """Nominatim for campuses Epoch's map has no point for: 1 request/s, each address once."""
    cache: dict = _read("geocode.json", {})
    epoch = _read("epoch.json", {}).get("sites", [])
    pts = _read("epoch_map.json", {}).get("sites", {})
    todo = [s for s in epoch if s["name"] not in pts and s.get("address") and s["address"] not in cache]
    for s in todo:
        addr = s["address"]
        tries = [(addr, "exact")]
        parts = [p.strip() for p in addr.split(",") if p.strip()]
        if len(parts) >= 2:
            tries.append((", ".join(parts[-2:] + ([s["country"]] if s.get("country") else [])), "approximate"))
        if s.get("country"):
            tries.append((f'{s["name"]}, {s["country"]}', "approximate"))
        hit = {"quality": "failed"}
        for q, quality in tries:
            await asyncio.sleep(1.1)
            try:
                r = await c.get(NOMINATIM, params={"q": q, "format": "jsonv2", "limit": 1})
                res = r.json() if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                res = []
            if res:
                hit = {"lat": float(res[0]["lat"]), "lon": float(res[0]["lon"]), "quality": quality,
                       "query": q}
                break
        cache[addr] = hit
        _write("geocode.json", cache)
        if len(cache) % 5 == 0:
            _load()                   # put campuses on the map as they are found
    if todo:
        ok = sum(1 for s in todo if cache[s["address"]]["quality"] != "failed")
        log.info("geocoded %d/%d new Epoch addresses", ok, len(todo))


# ── PeeringDB ─────────────────────────────────────────────────────────────────

async def _fetch_peeringdb(c: httpx.AsyncClient) -> None:
    data = (await c.get(PEERINGDB, timeout=120)).raise_for_status().json().get("data", [])
    out = []
    for f in data:
        lat, lon = _num(f.get("latitude")), _num(f.get("longitude"))
        if lat is None or lon is None or (lat == 0 and lon == 0):
            continue
        out.append({
            "id": f"pdb:{f['id']}",
            "source": "peeringdb",
            "name": f.get("name") or "",
            "operator": f.get("org_name") or None,
            "country": f.get("country") or None,
            "address": ", ".join(x for x in (f.get("address1"), f.get("city"), f.get("state"),
                                             f.get("country")) if x) or None,
            "lat": lat, "lon": lon,
            "status": "operational",
            "sources": [{"title": "PeeringDB", "url": f"https://www.peeringdb.com/fac/{f['id']}"}]
                       + ([{"title": "Website", "url": f["website"]}] if f.get("website") else []),
            "tags": {k: f.get(k) for k in ("aka", "clli", "net_count", "ix_count", "carrier_count",
                                           "available_voltage_services", "diverse_serving_substations",
                                           "property") if f.get(k) not in (None, "", [])},
        })
    _write("peeringdb.json", {"fetched_at": time.time(), "sites": out})
    log.info("peeringdb: %d facilities", len(out))


# ── OpenStreetMap ─────────────────────────────────────────────────────────────

async def _overpass(c: httpx.AsyncClient, bbox: tuple[float, float, float, float]) -> list | None:
    b = ",".join(str(x) for x in bbox)
    q = (f'[out:json][timeout:170];(nwr["telecom"="data_center"]({b});'
         f'nwr["building"="data_center"]({b});'
         f'nwr["construction"="data_center"]({b});'     # building=construction + construction=data_center
         f'nwr["proposed"="data_center"]({b}););out center tags;')
    delay = 30
    for attempt in range(4):
        url = OVERPASS[attempt % len(OVERPASS)]
        try:
            r = await c.post(url, data={"data": q}, timeout=190)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                return r.json().get("elements", [])
            log.info("overpass %s busy (%s); retry in %ds", url.split("/")[2], r.status_code, delay)
        except httpx.HTTPError as e:
            log.info("overpass %s failed (%s); retry in %ds", url.split("/")[2], type(e).__name__, delay)
        await asyncio.sleep(delay)
        delay *= 2
    return None


def _osm_site(e: dict) -> dict | None:
    t = e.get("tags", {})
    lat = e.get("lat") or e.get("center", {}).get("lat")
    lon = e.get("lon") or e.get("center", {}).get("lon")
    if lat is None or lon is None:
        return None
    construction = t.get("construction") or t.get("building") == "construction"
    proposed = t.get("proposed") == "data_center" and not construction
    return {
        "id": f"osm:{e['type']}/{e['id']}",
        "source": "osm",
        "name": t.get("name") or t.get("alt_name") or t.get("operator") or "Data center",
        "operator": t.get("operator") or t.get("owner") or None,
        "country": t.get("addr:country") or None,
        "address": ", ".join(x for x in (" ".join(filter(None, (t.get("addr:housenumber"), t.get("addr:street")))),
                                         t.get("addr:city"), t.get("addr:state")) if x) or None,
        "lat": lat, "lon": lon,
        "power_mw": _num(t.get("it_power", "").replace("MW", "").strip()) if t.get("it_power") else None,
        "status": "planned" if proposed else "under construction" if construction else "operational",
        "sources": [{"title": "OpenStreetMap", "url": f"https://www.openstreetmap.org/{e['type']}/{e['id']}"}],
        "tags": t,
    }


async def _fetch_osm(c: httpx.AsyncClient) -> None:
    for name, bbox in OSM_REGIONS:
        fname = f"osm/{name}.json"
        if not _stale(fname):
            continue
        els = await _overpass(c, bbox)
        if els is None:
            log.warning("osm region %s: Overpass unavailable, keeping last cache", name)
            continue
        sites = [s for s in (_osm_site(e) for e in els) if s]
        _write(fname, {"fetched_at": time.time(), "region": name, "sites": sites})
        log.info("osm %s: %d sites", name, len(sites))
        _load()                       # show each region as soon as it lands
        await asyncio.sleep(10)       # be gentle with the public servers


# ── index + API helpers ───────────────────────────────────────────────────────

_dedup: dict = {}


def _planned() -> list[dict]:
    """Hand-researched planned projects (engine/data/planned.json), shown as their own source."""
    try:
        data = json.loads((Path(__file__).parent / "data" / "planned.json").read_text())
    except (OSError, ValueError) as e:
        log.warning("planned.json unreadable: %s", e)
        return []
    out = []
    for p in data.get("projects", []):
        if p.get("id") and p.get("lat") is not None and p.get("lon") is not None:
            stage = p.get("stage")
            out.append({**p, "source": "pipeline", "operator": p.get("developer"),
                        "status": stage if stage in ("under construction", "stalled", "cancelled") else "planned"})
    return out


def _load() -> None:
    from . import campus_research

    research = campus_research.load()
    sites: dict[str, dict] = {}
    geo = _read("geocode.json", {})
    pts = _read("epoch_map.json", {}).get("sites", {})
    epoch = _read("epoch.json", {})
    today = time.strftime("%Y-%m-%d", time.gmtime())
    retrieved = time.strftime("%Y-%m-%d", time.gmtime(epoch["fetched_at"])) if epoch.get("fetched_at") else None
    for s in epoch.get("sites", []):
        s = campus_research.not_built(s, today)
        p = pts.get(s["name"])
        if p:
            notes = p.get("notes") or {}
            g = {"lat": p["lat"], "lon": p["lon"], "quality": "epoch"}
            s = {**s, "timeline": [{**t, "notes": notes.get(t["date"])} for t in s.get("timeline") or []]}
        else:
            g = geo.get(s.get("address") or "", {})
        s = {**s, "lat": g.get("lat"), "lon": g.get("lon"),
             "geocode_quality": g.get("quality", "pending" if s.get("address") else "failed")}
        if s.get("timeline"):
            s = {**s, "timeline": [{**t, **_basis(t, today)} for t in s["timeline"]], "retrieved": retrieved}
        sites[s["id"]] = campus_research.apply(s, research[s["id"]], today, _status) if s["id"] in research else s
    if epoch.get("sites"):
        for site_id in sorted(research.keys() - sites.keys()):
            log.warning("Epoch research references missing campus %s", site_id)
    for s in ([] if PUBLIC else _read("peeringdb.json", {}).get("sites", [])):   # AUP: no bulk redistribution
        sites[s["id"]] = s
    for s in _planned():
        if s.get("epoch_id") not in sites:
            sites[s["id"]] = s
    for s in json.loads((Path(__file__).parent / "data" / "underwater.json").read_text()):
        sites[s["id"]] = {**s, "source": "underwater"}
    for f in sorted((DIR / "osm").glob("*.json")) if (DIR / "osm").exists() else []:
        try:
            for s in json.loads(f.read_text()).get("sites", []):
                sites[s["id"]] = s
        except (OSError, ValueError):
            continue
    from . import dedup
    _dedup.clear()
    _dedup.update(dedup.apply(sites))   # OSM buildings inside Epoch campuses, and OSM sites mapped twice
    _sites.clear()
    _sites.update(sites)


def geojson() -> dict:
    if not _sites:
        _load()
    from . import surroundings
    cells = _read("surroundings/water_cells.json", {})
    feats = []
    for s in _sites.values():
        if s.get("lat") is None or s.get("lon") is None:
            continue
        ws, wr = (None, None) if s["source"] == "underwater" else surroundings.water_of(s["lat"], s["lon"], cells)
        feats.append({"type": "Feature",
                      "geometry": {"type": "Point", "coordinates": [round(s["lon"], 5), round(s["lat"], 5)]},
                      "properties": {**{k: s.get(k) for k in ("id", "source", "name", "operator", "country",
                                                              "power_mw", "status")},
                                     "ws": ws, "wr": wr,     # water stress / overall water risk, 0-4
                                     **({"part_of": s["part_of"]} if s.get("part_of") else {}),
                                     **({"dup_of": s["dup_of"]} if s.get("dup_of") else {})}})
    return {"type": "FeatureCollection", "features": feats}


def get(site_id: str) -> dict | None:
    if not _sites:
        _load()
    return _sites.get(site_id)


def all_sites() -> list[dict]:
    if not _sites:
        _load()
    return list(_sites.values())


def ids(source: str) -> list[str]:
    if not _sites:
        _load()
    return [i for i, s in _sites.items() if s["source"] == source]


def dossier(site_id: str) -> dict | None:
    """The full record, plus what surrounds an Epoch campus (water, air permits, NO2)."""
    s = get(site_id)
    if s and s["source"] == "epoch":
        from . import surroundings
        from . import connections, power, utility
        s = {**s, "surroundings": surroundings.for_site(site_id), "reported_users": connections.reported_for(site_id),
             "power": power.for_site(s), "utility": utility.for_site(s)}
    if s and s["source"] in ("epoch", "pipeline", "osm"):
        from . import no2
        if s["source"] != "osm" or site_id in no2.points():
            s = {**s, "no2": no2.for_site(site_id)}
    return s


def status() -> dict:
    if not _sites:
        _load()
    by: dict[str, dict] = {}
    for s in _sites.values():
        b = by.setdefault(s["source"], {"sites": 0, "mapped": 0})
        b["sites"] += 1
        b["mapped"] += s.get("lat") is not None
    osm_regions = {f.stem: json.loads(f.read_text()).get("fetched_at")
                   for f in (DIR / "osm").glob("*.json")} if (DIR / "osm").exists() else {}
    return {"sources": by, "dedup": dict(_dedup), "osm_regions_cached": sorted(osm_regions),
            "osm_regions_missing": [n for n, _ in OSM_REGIONS if n not in osm_regions],
            "refreshing": _lock.locked()}


async def refresh(force: bool = False) -> None:
    if _lock.locked():
        return
    async with _lock:
        async with httpx.AsyncClient(verify=HTTPX_VERIFY, timeout=60, headers={"User-Agent": UA},
                                     follow_redirects=True) as c:
            for name, step in (("epoch.json", _fetch_epoch), ("epoch_map.json", _fetch_epoch_map),
                               ("peeringdb.json", _fetch_peeringdb)):
                if name == "peeringdb.json" and PUBLIC:
                    continue
                if force or _stale(name):
                    try:
                        await step(c)
                    except Exception as e:  # noqa: BLE001 — keep the last cache
                        log.warning("%s refresh failed (%s: %s); keeping last cache", name, type(e).__name__, e)
            _load()
            try:
                await _geocode_epoch(c)
            except Exception as e:  # noqa: BLE001
                log.warning("geocoding failed: %s", e)
            _load()
            from . import scalers, surroundings
            try:
                await scalers.refresh()
            except Exception as e:  # noqa: BLE001
                log.warning("scaler refresh failed: %s", e)
            try:
                await surroundings.refresh()
            except Exception as e:  # noqa: BLE001
                log.warning("surroundings refresh failed: %s", e)
            from . import power
            try:
                await power.refresh()
            except Exception as e:  # noqa: BLE001
                log.warning("power refresh failed (%s: %s); keeping last cache", type(e).__name__, e)
            from . import utility
            try:
                await utility.refresh()
            except Exception as e:  # noqa: BLE001
                log.warning("utility refresh failed (%s: %s); keeping last cache", type(e).__name__, e)
            from . import companies
            try:
                await companies.refresh(force=force)
            except Exception as e:  # noqa: BLE001
                log.warning("wikidata companies refresh failed (%s: %s); keeping last cache", type(e).__name__, e)
            await _fetch_osm(c)
            _load()
    # Outside the lock: the first fill takes hours, and nothing above should wait for it.
    from . import no2
    try:
        await no2.refresh(minutes=float(os.environ.get("NO2_MINUTES") or 300))
    except Exception as e:  # noqa: BLE001
        log.warning("no2 refresh failed (%s: %s); keeping last cache", type(e).__name__, e)


async def _loop() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            await refresh()
        except Exception as e:  # noqa: BLE001
            log.warning("datacenter refresh failed: %s", e)
        await asyncio.sleep(6 * 3600)   # re-check; each source only refetches when 7 days old


def start() -> None:
    global _task
    _load()
    if _task is None:
        _task = asyncio.create_task(_loop(), name="datacenters-loop")
