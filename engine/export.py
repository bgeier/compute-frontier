"""Write everything the atlas page reads from the engine as static files (issue #14).

    uv run python -m engine.export --out site/public/data            # from the caches
    uv run python -m engine.export --out ... --refresh               # refresh sources first
    uv run python -m engine.export --out ... --refresh --only scalers
    PUBLIC=1 uv run python -m engine.export --out ...                # public build: no PeeringDB, no prices

Set ATLAS_CACHE_DIR to keep the caches somewhere other than runs/datacenters (the GitHub Actions
refresh points it at the data branch), and ATLAS_CONTACT to a project contact for SEC's
User-Agent. The web server doesn't need to be running.

Files written (paths match the engine endpoints the page used):

    campuses.json          GeoJSON: Epoch campuses and researched pipeline projects
    underwater.json        GeoJSON: researched subsea data centers
    osm.json               GeoJSON: OpenStreetMap sites (light properties)
    peeringdb.json         GeoJSON: PeeringDB facilities (not in a public build)
    sites/<source>/<slug>.json   one dossier per Epoch campus, pipeline project and underwater site
    scalers.json           growth panel and scorecard
    connections.json       owner/user lines to headquarters
    power.json             US power plants of 20 MW or more
    no2.json               two-week NO2 change per campus (unreviewed alerts are held back in a public build)
    status.json            source counts, dedup counts, export time and build flags
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
from pathlib import Path

from . import datacenters as dc

log = logging.getLogger("atlas.export")
DOSSIER_SOURCES = ("epoch", "pipeline", "underwater")


def site_path(site_id: str) -> str:
    """'epoch:meta-hyperion' -> 'sites/epoch/meta-hyperion.json' (the static app uses the same rule)."""
    source, slug = site_id.split(":", 1)
    return f"sites/{source}/{slug.replace('/', '_')}.json"


def _dump(out: Path, rel: str, data) -> int:
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False, default=str)
    path.write_text(text)
    return len(text)


async def _refresh(only: str | None) -> None:
    from . import no2, power, scalers, surroundings, utility
    if only == "scalers":
        await scalers.refresh()
    elif only == "power":
        await power.refresh()
    elif only == "utility":
        await utility.refresh()
    elif only == "surroundings":
        await surroundings.refresh()
    elif only == "no2":
        dc._load()
        await no2.refresh(minutes=float(os.environ.get("NO2_MINUTES") or 300))
    else:
        await dc.refresh()          # Epoch, OSM, geocoding, then scalers, surroundings, power and utility


def export(out: Path) -> dict:
    from . import connections, no2, power, scalers
    dc._load()
    geo = dc.geojson()
    by: dict[str, list] = {}
    for f in geo["features"]:
        by.setdefault(f["properties"]["source"], []).append(f)
    sizes = {}
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}   # noqa: E731
    sizes["campuses.json"] = _dump(out, "campuses.json", fc(by.get("epoch", []) + by.get("pipeline", [])))
    sizes["underwater.json"] = _dump(out, "underwater.json", fc(by.get("underwater", [])))
    sizes["osm.json"] = _dump(out, "osm.json", fc(by.get("osm", [])))
    if not dc.PUBLIC:
        sizes["peeringdb.json"] = _dump(out, "peeringdb.json", fc(by.get("peeringdb", [])))
    n = 0
    for s in dc.all_sites():
        if s["source"] in DOSSIER_SOURCES:
            _dump(out, site_path(s["id"]), dc.dossier(s["id"]))
            n += 1
    sizes["scalers.json"] = _dump(out, "scalers.json", scalers.summary())
    sizes["connections.json"] = _dump(out, "connections.json", connections.geojson())
    sizes["power.json"] = _dump(out, "power.json", power.geojson())
    sizes["no2.json"] = _dump(out, "no2.json", no2.summary())
    status = {**dc.status(), "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "public": dc.PUBLIC, "dossiers": n, "power_totals": scalers.power_totals(),
              "source_dates": _source_dates()}
    status.pop("refreshing", None)
    sizes["status.json"] = _dump(out, "status.json", status)
    (out / "NOTICE.md").write_text(NOTICE)
    return {"dossiers": n, "bytes": sizes}


# Shipped with every export, so the data branch and the site carry each source's terms. OSM's ODbL
# requires that a database derived from OSM and passed on stays under the ODbL.
NOTICE = """# Compute Frontier data

These files are an export of Compute Frontier (https://github.com/bgeier/compute-frontier). The code
that makes them is MIT-licensed; the data stays under each source's own terms:

- `osm.json`, and the OpenStreetMap parts of `campuses.json` and `sites/`: © OpenStreetMap
  contributors, available under the Open Database License (ODbL) 1.0,
  https://opendatacommons.org/licenses/odbl/1-0/. If you pass on a database made from these
  files, it must stay under the ODbL.
- Epoch AI, "AI data centers": CC BY 4.0, https://epoch.ai/data/ai-data-centers
- WRI Aqueduct 4.0: CC BY 4.0
- NASA HAQAST / Copernicus Sentinel-5P NO2: Goldberg (GWU), 2024, NASA GES DISC,
  doi:10.5067/ACADNS5UBWPQ (contains modified Copernicus Sentinel data)
- NASA TEMPO NO2 (L3 V04), NASA ASDC, doi:10.5067/IS-40E/TEMPO/NO2_L3.004: free to use with attribution.
  Turned to the wind with ERA5 (contains modified Copernicus Climate Change Service information;
  neither the European Commission nor ECMWF is responsible for this use) from Open-Meteo.com, CC BY 4.0
- `imagery/` (on the data branch and the site): our yearly chips of each campus, made from
  Copernicus Sentinel-2 Level-2A data; contains modified Copernicus Sentinel data (year as in each
  image), free to use with this attribution
- Wikidata: CC0
- US Energy Information Administration (EIA-860M, EIA-861), SEC EDGAR, EPA ECHO and the FCC
  Census Block API: US government works, public domain
- `engine/data/planned.json`, `engine/data/underwater.json`, `engine/data/reported_users.json` and `engine/data/epoch_research.json`: our own
  research, each entry citing the pages it comes from

Claims about companies cite their sources, and unconfirmed ones say "reported". Corrections:
https://github.com/bgeier/compute-frontier/issues. Not investment advice.
"""


def _source_dates() -> dict:
    """When each cached source was last fetched, for the site's freshness line and the checks."""
    out = {}
    for name in ("epoch.json", "epoch_map.json", "peeringdb.json", "power/plants.json", "utility/territory.json",
                 "surroundings/air.json", "surroundings/no2.json", "surroundings/water.json",
                 "wikidata/companies.json"):
        p = dc._path(name)
        if p.exists() and not (dc.PUBLIC and name == "peeringdb.json"):
            out[name] = time.strftime("%Y-%m-%d", time.gmtime(p.stat().st_mtime))
    # The two-week NO2 cache is one file per window: the window's end is the honest date.
    from . import no2
    have = [str(b) for a, b in no2.windows() if dc._path(no2._file(a)).exists()]
    if have:
        out["no2 (latest window ends)"] = have[-1]
    osm = sorted((dc.DIR / "osm").glob("*.json")) if (dc.DIR / "osm").exists() else []
    if osm:
        out["osm (oldest region)"] = time.strftime("%Y-%m-%d", time.gmtime(min(p.stat().st_mtime for p in osm)))
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m engine.export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, type=Path, help="directory to write the static data into")
    ap.add_argument("--refresh", action="store_true", help="refresh sources before exporting")
    ap.add_argument("--only", choices=["scalers", "power", "utility", "surroundings", "no2"], help="refresh just this part")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(name)s %(levelname)s %(message)s")
    if args.refresh:
        asyncio.run(_refresh(args.only))
    args.out.mkdir(parents=True, exist_ok=True)
    r = export(args.out)
    print(json.dumps({"out": str(args.out), "public": dc.PUBLIC, **r}))


if __name__ == "__main__":
    main()
