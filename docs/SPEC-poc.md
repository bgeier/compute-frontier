# Compute Frontier: PoC spec

Status: draft for the first proof of concept. Background and findings: issue #1 (spike).

## Goal

One page that answers **"where is the world's AI compute, and is it being built?"**: a map of every
known data center, where clicking a site opens a dossier with its facts, sources and yearly
overhead imagery.

The PoC proves three things:

1. Free sources give enough coverage to be worth looking at: the large AI campuses in detail, plus
   thousands of ordinary data centers for context.
2. A dossier per site is useful: who owns it, who uses it, how big it is, and when it grew.
3. Free yearly satellite mosaics make construction visible, without paid imagery.

## Users

One person (the repo owner) running it locally in the dev container. No accounts, no hosting.

## Scope

### In

- **Data pipeline** in the engine (`engine/datacenters.py`): fetch, normalize, cache.
- **API**: `GET /datacenters` (all sites, light) and `GET /datacenters/{id}` (full dossier).
- **`/atlas` page** in the Osiris overlay: a map with a dot per site, source toggles, search, and a
  dossier panel with a yearly imagery strip.

### Out (later phases)

- Automatic construction-progress scoring and alerts.
- Power, permits, FAA filings, hiring, land and water signals.
- Financials: capex, debt, bonds, spreads.
- LLM features (forecasts, Q&A) about sites.
- Merging duplicates across sources (the PoC shows sources as separate layers).

## Data sources

| Source | What | Access | License / terms | Refresh |
|---|---|---|---|---|
| Epoch AI "AI data centers" | 96 large AI campuses: owner, users, power, H100e, capital cost, chips, investors, builders, energy companies, sources, timeline | CSV: `epoch.ai/data/data_centers/data_centers.csv` and `data_center_timelines.csv`; a point and dated notes per campus from the props embedded in `epoch.ai/data/ai-data-centers/map` | CC-BY 4.0; credit "Epoch AI, 'AI data centers'" | Weekly |
| OpenStreetMap | Data center buildings and sites worldwide, often with `operator` | Overpass API, regional queries, `nwr[telecom=data_center]` and `nwr[building=data_center]`, `out center tags` | ODbL; credit "© OpenStreetMap contributors" | Weekly |
| PeeringDB | ~5.9k colocation facilities with lat/lng | `peeringdb.com/api/fac` (keyless) | PeeringDB AUP; credit PeeringDB | Weekly |
| Nominatim | Geocoding Epoch's street addresses, only for campuses Epoch's map has no point for | `nominatim.openstreetmap.org/search`, max 1 request/s, identifying User-Agent, results cached forever | ODbL | Only new addresses |
| EOX Sentinel-2 cloudless | Yearly cloud-free mosaics 2018–2025 (2017 is blank at site zoom), 10 m source, tiles to z16 | WMTS `tiles.maps.eox.at/wmts/1.0.0/s2cloudless-{year}_3857/default/g/{z}/{y}/{x}.jpg` | 2016 CC-BY 4.0, later years CC BY-NC-SA 4.0 (non-commercial: fine here); credit "Sentinel-2 cloudless – s2maps.eu by EOX IT Services GmbH (contains modified Copernicus Sentinel data)" | Loaded live in the browser |
| Esri World Imagery | One sharp, undated current view | Tiles (already used by Osiris) | Esri terms; credit "Esri, Maxar, Earthstar Geographics" | Live |

| WRI Aqueduct 4.0 | Baseline water stress, depletion and drought risk of each campus's river basin | Resource Watch public Carto SQL (`wri-rw.carto.com/api/v2/sql`), point-in-basin, keyless | CC-BY 4.0; credit WRI | Once per campus location |
| EPA ECHO | Air-permitted facilities within 3 miles of each US campus; data centers (NAICS 518210) and power plants flagged | `echodata.epa.gov/echo/air_rest_services`, keyless; radius search plus the national 518210 and 221112 lists, since the radius search misses some (xAI's Colossus permit) | US public data | Weekly |
| NASA HAQAST TROPOMI NO2 | Yearly tropospheric NO2 within 3 km of each US campus against a 15–30 km ring | `HAQ_TROPOMI_NO2_CONUS_A_L3` v2.4 (0.01°, 2019–), NASA cloud OPeNDAP; needs a free Earthdata token (`EARTHDATA_TOKEN`) | NASA open data; contains Copernicus Sentinel-5P data | New years only |

Not used: commercial directories (datacentermap.com etc.): no free API, scraping prohibited.

## Data model

One record per site, per source (no cross-source merge in the PoC):

```text
Site
  id            "epoch:<slug>" | "osm:<type>/<id>" | "pdb:<id>"
  source        epoch | osm | peeringdb
  name
  operator      owner/operator as given by the source
  users         list (Epoch only), each with a confidence tag (#confident, #likely, #speculative)
  country, address
  lat, lon      from the source, or Epoch's map, or geocoded (geocode_quality: epoch | exact | approximate | failed)
  power_mw, h100e, capex_usd_bn            (Epoch only)
  chips, investors, builders, energy        (Epoch only)
  status        operational | under construction | planned | unknown
  timeline      [{date, status, power_mw, h100e, capex_usd_bn, buildings, water_mgd}]  (Epoch only)
  sources       [{title, url}]
  tags          raw source tags (OSM / PeeringDB), for the dossier
```

`GET /datacenters` returns GeoJSON points with `id, source, name, operator, country, power_mw, status`
only. `GET /datacenters/{id}` returns the full record.

## Pipeline

- Runs inside the engine on start (if the cache is older than 7 days) and weekly after that, as a
  background task like the other engine loops. Never blocks startup; the API serves the last cache.
- Cache in `runs/datacenters/` (gitignored): one JSON per source plus `geocode.json`.
- **Overpass**: the public servers were at capacity during the spike. Query by region boxes
  (continents split into tiles), one at a time, with exponential backoff and a polite User-Agent; keep
  the last good result per region if a refresh fails.
- **Epoch locations**: take each campus's point from Epoch's map page. During the PoC, geocoding
  the addresses put 28 of 96 at city level and three thousands of km off, while the map page has a
  point for all 96. The page is not a documented API, so if its layout changes the last cache stays
  and geocoding covers new campuses.
- **Nominatim**: geocode only addresses not in `geocode.json`, 1 per second. If the full address fails,
  retry with city + country and mark it approximate.
- A source that fails never empties the map: the last good cache stays.

## Surroundings (added after the first PoC review)

Each Epoch campus's dossier also shows what surrounds it (`engine/surroundings.py`, cached in
`runs/datacenters/surroundings/`):

- **Water**: the campus's water use from Epoch's timeline, and its river basin's baseline water
  stress (1979–2019). That is exposure, where the campus is sited, not an effect of the campus.
- **Air permits** (US): nearby air-permitted facilities, data centers and power plants first, each
  linked to its ECHO facility report. Permits show what a site may emit, not what it does.
- **NO2 from orbit** (continental US): the yearly excess of NO2 at the campus over its
  surroundings, so regional trends cancel. A rising excess suggests a local source such as on-site
  turbines, though roads and nearby industry count too. Off until `EARTHDATA_TOKEN` is set.

Electricity prices were considered and left out: retail rates are set per utility, not per
neighborhood, and the data center effect is spread across whole grids and delayed by rate cases.
Wholesale prices at grid nodes (PJM first) are the better signal for a later phase.

## Scaler growth panel

A button on `/atlas` opens a panel (`engine/scalers.py`, `GET /datacenters/scalers`) comparing how
fast each scaler builds with what it spends and borrows, by calendar quarter:

- **Build** (Epoch AI timelines, by owner): power online, MW added (absolute and % q/q), campuses
  with power. Quarters not yet over are Epoch's projections and drawn dashed.
- **Money** (SEC EDGAR XBRL company facts, keyless, generic User-Agent): capex, debt, finance
  leases and interest per quarter for Microsoft, Alphabet, Amazon, Meta, Oracle and CoreWeave.
  Flows are derived from 3-month, year-to-date and annual spans; balance sheet items use one
  consistent field per company, filling gaps only from fields that agree with it.
- **Ratios** over trailing four quarters: MW added per $10B of capex, and per $10B of new debt plus
  finance leases.
- **Environment against growth**, by year: GW online, GW sited in basins with high or extremely
  high baseline water stress (exposure, not effect),
  and the mean NO2 excess over the campuses measured.

**Scorecard** (the panel's first tab): ranks nine scalers (the six above, SpaceX / xAI, OpenAI and
Anthropic; AI labs are credited with the campuses Epoch lists them as using) by rank product over
three equally weighted families, over trailing four quarters to the last completed quarter:

- **Build** (higher is better): MW added in the last 4 quarters; MW Epoch expects online in the next 4.
- **Funding strain** (lower is better): new debt plus finance leases as a share of capex; debt plus
  leases ÷ operating cash flow; interest ÷ operating cash flow. Cash flow, not market cap or growth %,
  because whether debt turns toxic depends on paying for it, and growth % punishes a low starting point.
- **Siting risk** (lower is better): share of MW in high or extremely high water-stress basins.

Each metric ranks the scalers that report it (1 = best), stretched to 1–N when only some report it; a
family's score is the geometric mean of its ranks and the overall score the geometric mean of the
families. The panel shows each scaler's position range when any one family is left out, and how many
families it is scored on (OpenAI and Anthropic have no SEC filings; SpaceX has under a year).

Shown as context, not scored: debt ÷ market cap (moves with sentiment, so debt looks smallest when
risk is building; price from Yahoo's chart endpoint × diluted shares from filings), Epoch-tracked MW
per $10B capex (Epoch covers ~100 frontier campuses, not whole fleets), and the change in NO2 excess
after construction (at ~1 km it can't isolate a campus from roads and industry).

Limits: Epoch covers only frontier campuses, while the money is company-wide, so the ratios are a
trend, not a unit cost. Off-balance-sheet vehicles (Meta's Hyperion financing) and operating leases
are not in the debt figures. Private builders (OpenAI, SpaceXAI) show build-out only.

## Water filter

Every site on the map (OSM and PeeringDB too) gets Aqueduct's baseline water stress and overall
water risk, looked up per ~1 km cell in batches of 400 through the same Carto API. A control on
`/atlas` shows only sites in high or extremely high basins, by either measure. It shows where data
centers are, not their effect on water.

## UI: `/atlas`

- Full-screen MapLibre map, dark basemap, globe or flat.
- Dots: **Epoch campuses** large, sized by power and colored by status; **OSM** small; **PeeringDB**
  smaller still. A toggle per source, with counts.
- Search box (name, operator, country) that flies to the site.
- Click a dot: dossier panel on the right.
  - Header: name, operator, country, address, source, and how the location was found.
  - Facts (Epoch): power, H100e, capital cost, chips, users with confidence, investors, builders,
    energy companies.
  - Timeline table and a small power-over-time chart (Epoch).
  - **Imagery strip**: the site's Sentinel-2 cloudless tile for each year 2018–2025 side by side,
    plus the current Esri view; click one to enlarge.
  - Sources as links; raw tags for OSM/PeeringDB.
  - Attribution for every source shown.
- Reachable at `http://localhost:3020/atlas`.

## Acceptance criteria

1. `/atlas` shows all 96 Epoch campuses, all placed on the map (from Epoch's own points).
2. At least one OSM region (Northern Virginia) and all PeeringDB facilities are on the map; more
   OSM regions fill in as Overpass allows.
3. Clicking an Epoch campus (e.g. Colossus 2, Memphis) shows its facts, timeline, sources and 8 yearly
   images, and the images show visible change for a campus built since 2023.
4. The page loads in under 3 s warm, and a failed source leaves the last cache on the map.
5. No API keys needed; every source is credited on the page.

## Risks

- **Locations**: Epoch's map page is scraped, not an API; a layout change falls back to geocoding,
  whose dots are often approximate.
- **Overpass capacity**: global coverage may take several refreshes to fill in.
- **Licenses**: Sentinel-2 cloudless 2017+ is non-commercial; fine for personal use, but it needs
  revisiting if this ever becomes a product.
- **China**: Epoch lists 5 Chinese campuses; OSM coverage there is thin. Announced-project tracking
  comes later.

## After the PoC

1. Construction-progress scores per campus from Sentinel-2 change detection (bare earth to roof),
   with alerts.
2. Merge sources into one site per campus; add neoclouds and Chinese projects by hand where sources
   miss them.
3. Power and permits: interconnection queues, gas turbine air permits, FAA crane filings.
4. Money: hyperscaler capex, debt and bond issuance from EDGAR; Treasury rates and FRED spreads;
   link each site to its owner's financials.
5. Forecasting, retargeted at the build-out.
