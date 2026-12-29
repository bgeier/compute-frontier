"""Compute Frontier API: the data center atlas (sites, dossiers, scalers, connections, power plants)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import CONFIG

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("atlas.server")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from . import datacenters
    datacenters.start()  # the data center atlas: Epoch AI, OpenStreetMap, PeeringDB (weekly)
    log.info("Compute Frontier engine up on %s:%s", CONFIG.engine_host, CONFIG.engine_port)
    yield


app = FastAPI(title="Compute Frontier engine", version=__version__, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=CONFIG.cors_origins, allow_methods=["*"], allow_headers=["*"])


def _hostname(hostport: str) -> str:
    """'example.com:8088' -> 'example.com', '[::1]:8088' -> '::1'."""
    try:
        return (urlsplit("//" + hostport).hostname or "").lower()
    except ValueError:
        return ""


@app.middleware("http")
async def network_guard(request: Request, call_next):
    """The API has no auth, so refuse what a hostile web page could send:
    - a Host header we don't know (DNS rebinding: evil.example resolving to 127.0.0.1);
    - a cross-origin browser request (any page in your browser calling localhost:8088).
    Requests without an Origin header (the UI's server-side proxy, scripts, curl)
    and same-origin pages (the engine's own /docs) pass. Registered last, so it runs first."""
    host = request.headers.get("host", "")
    if "*" not in CONFIG.allowed_hosts and _hostname(host) not in CONFIG.allowed_hosts:
        return JSONResponse({"error": "host not allowed", "hint": "set ENGINE_ALLOWED_HOSTS"}, status_code=403)
    origin = request.headers.get("origin")
    if origin:
        same_origin = urlsplit(origin).netloc.lower() == host.lower()
        allowed = "*" in CONFIG.cors_origins or origin.lower().rstrip("/") in CONFIG.cors_origins
        if not (same_origin or allowed):
            return JSONResponse({"error": "origin not allowed", "hint": "set ENGINE_CORS_ORIGINS"}, status_code=403)
    return await call_next(request)


@app.get("/datacenters")
async def datacenters_list():
    """Every mapped data center as GeoJSON points (light properties only)."""
    from . import datacenters
    return datacenters.geojson()


@app.get("/datacenters/status")
async def datacenters_status():
    """Per-source counts, which OSM regions are cached, whether a refresh is running, and the tracked
    companies' power totals (the public build has them in status.json, from engine/export.py)."""
    from . import datacenters, scalers
    return {**datacenters.status(), "power_totals": await asyncio.to_thread(scalers.power_totals)}


@app.post("/datacenters/refresh")
async def datacenters_refresh():
    """Refetch Epoch AI and PeeringDB now, and any OSM region older than a week."""
    from . import datacenters
    asyncio.create_task(datacenters.refresh(force=True))
    return {"status": "started"}


@app.get("/datacenters/scalers")
async def datacenters_scalers():
    """Quarterly build-out (Epoch AI) against capex, debt and leases (SEC filings), per scaler."""
    from . import scalers
    return await asyncio.to_thread(scalers.summary)


@app.get("/datacenters/connections")
async def datacenters_connections(osm: bool = False):
    """Lines from each AI campus to its owners' and users' headquarters, with evidence strength, and
    parent lines between headquarters (Wikidata). osm=true adds operator lines from OSM sites."""
    from . import connections
    return await asyncio.to_thread(connections.geojson, osm)


@app.get("/datacenters/power")
async def datacenters_power():
    """US power plants of 20 MW or more (operating or planned), from EIA-860M."""
    from . import power
    return await asyncio.to_thread(power.geojson)


@app.get("/datacenters/no2")
async def datacenters_no2():
    """Two-week satellite NO2 change at every covered campus, on one time axis (engine/no2.py)."""
    from . import no2
    return await asyncio.to_thread(no2.summary)


@app.get("/datacenters/site/{site_id:path}")
async def datacenters_site(site_id: str):
    """One site's full dossier record (ids look like epoch:colossus-2, osm:way/123, pdb:45)."""
    from . import datacenters
    s = datacenters.dossier(site_id)
    if s is None:
        raise HTTPException(404, "unknown site")
    return s


@app.get("/health")
async def health():
    return {"status": "ok", "service": "compute-atlas", "version": __version__}
