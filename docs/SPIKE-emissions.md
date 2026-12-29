# Spike: satellite NO₂ signals at AI campuses

Status: spike (Phase 0), 20 December 2026. No production code. It covers what it costs to watch
every tracked campus for a satellite NO₂ signal of on-site combustion, which data to use, and
whether a simple version of the method shows Colossus 2. It closes with the decisions that Phase 1
waits on. Prototype: [`scripts/emissions_spike.py`](../scripts/emissions_spike.py), with
[`emissions_spike_report.py`](../scripts/emissions_spike_report.py) for the tables below and
[`emissions_spike_harmony.py`](../scripts/emissions_spike_harmony.py) for the Harmony timing.

## The short version

- **Colossus 2 shows clearly in both instruments.** The downwind-minus-upwind NO₂ enhancement at
  its generating site is flat through 2025. It rises in the window starting 15 December 2025, the
  month the PNAS paper first detects it, and stays above z = 3 in every TEMPO window since. The
  peak is in August–September 2026 (z ≈ 15 in TEMPO, ≈ 9 in TROPOMI). The same months a year
  earlier sit near zero.
- **TROPOMI sees it too, with far fewer scenes** (median 6 valid scenes per window, against 63 for
  TEMPO). That makes a global version credible, but the "≥ 8 valid scenes" gate in the plan would
  silence TROPOMI entirely. The gate has to be set per instrument.
- **Three grid-served negative controls** (Microsoft Fairwater Atlanta, Google Fort Wayne, Meta
  Eagle Mountain, TROPOMI) never meet the rising rule (z ≥ 3 in two consecutive windows). Fort
  Wayne has isolated single-window spikes up to z 4.7, which is why the rule needs two windows and
  a review gate.
- **Cost:** TEMPO L3 through OPeNDAP costs 442 requests, 9.1 MB and 49 s per site per two-week
  window at concurrency 8. TROPOMI costs 88 requests, 4.7 MB and 21 s at concurrency 4. A weekly
  refresh of every site needs about **80 minutes**, so it fits a GitHub Actions job (6 h), but as
  its own job rather than inside the current 180-minute refresh. The historical backfill does not
  fit one job (TEMPO from 2023-08: ~35 h with scenes capped), so it runs as resumable manual
  dispatches.
- **Use TEMPO L3 V04 and TROPOMI L2 (GES DISC), both through NASA's cloud OPeNDAP with the
  existing Earthdata token,** and ERA5 100 m wind through Open-Meteo for every instrument (keyless,
  one call per site per window). Skip Harmony (12 minutes queued for one day of one site) and
  GEOS-FP (0.85 s per time step, gateway timeouts).
- **Sentinel-4 L2 NO₂ is not public yet** (no Sentinel-4 collection in EUMETSAT's Data Store on
  20 Dec 2026). It gets a stub. **GEMS** works without a login, but has no subsetting API, so it
  should come later behind a flag.

## What the prototype computes, and how it differs from the paper

The reference is Gauld, Varon, Balasus & Cusworth, "Quantifying AI data center nitrogen oxide
(NOx) emissions from space", PNAS 123(51) e2629795123 (2026), [arXiv:2608.22153](https://arxiv.org/abs/2608.22153).
The final version (v6, 9 Dec 2026) matches the plan's description. v1 differed (a calibration
slope of 2.17 ± 0.07 from 4 plants, and 10 m wind), so cite v6 or the PNAS version. Code and data:
[Zenodo 10.5281/zenodo.24574891](https://zenodo.org/records/24574891) (CC BY 4.0), from
`github.com/Varon-Lab/TEMPO-Time-Average` v1.0.0. Not read for this spike; see Phase 4.

| Step | Paper (v6) | Spike |
|---|---|---|
| NO₂ | TEMPO L2 V04, QA = 0, effective cloud < 0.2 | Same filters. TEMPO **L3** V04 (L2 compared on 4 windows); TROPOMI L2 qa_value ≥ 0.75 |
| Windows | Two weeks, split on the 1st and 15th | Same |
| Wind | HRRR PBL wind at the source, scenes < 3 m/s dropped | ERA5 100 m wind (Open-Meteo), scenes < 3 m/s dropped |
| Rotation | Each scene rotated to the wind, then averaged | Same, oversampled onto a 2 km grid out to ±40 km (pixel radius 1.5 km L3, 2.5 km L2, 3.5 km TROPOMI); a scene counts if ≥ 50% of the 15 km disk has data |
| Background | Pre-operation rotated field (Dec 2024–Jun 2025), scaled to match upwind columns | Two indices: (a) downwind wedge minus the mirrored upwind wedge; (b) the window minus the scaled pre-operation field, in the downwind wedge |
| Plume | Total-variation filter, 2–3σ mask, ±25° wedge | Fixed wedge, 2–15 km, ±25° |
| Output | Cross-sectional flux × 1.38 NOx/NO₂ × CEMS slope 1.78 ± 0.14 (7 plants), kg/h | Enhancement in molec/cm² and z against the pre-operation windows; no flux |

The site is the generating plant in the paper's Fig. 1 (34.9809 N, −90.0398 E, Southaven, MS),
about 0.9 km south of the Epoch campus point. The TVA Southaven combined-cycle plant, about 1.5 km north,
runs through the whole record (CEMS ~21 kg/h, per the paper), so it sits in the baseline.

## Colossus 2 result

Enhancement = mean column in the downwind wedge minus the mirrored upwind wedge, ×10¹⁵ molec/cm².
z is against the 14 pre-operation windows (1 Dec 2024 to 30 Jun 2025): TEMPO mean 0.52, SD 0.20;
TROPOMI mean 0.46, SD 0.32. Selected windows (all 49 per instrument are in the run outputs):

| Window | TEMPO scenes | TEMPO enh. | TEMPO z | TROPOMI scenes | TROPOMI enh. | TROPOMI z |
|---|---:|---:|---:|---:|---:|---:|
| 2025-01-15 | 71 | 0.87 | 1.7 | 13 | 0.79 | 1.0 |
| 2025-04-01 | 86 | 0.52 | 0.0 | 8 | 0.32 | −0.4 |
| 2025-08-15 | 86 | −0.15 | −3.3 | 7 | −0.06 | −1.6 |
| 2025-11-15 | 48 | 0.50 | −0.1 | 6 | 0.39 | −0.2 |
| 2025-12-01 | 33 | 0.76 | 1.2 | 3 | 0.64 | 0.6 |
| **2025-12-15** | 63 | **1.33** | **4.0** | 10 | **1.51** | **3.2** |
| 2026-01-01 | 52 | 1.33 | 4.0 | 7 | 1.38 | 2.9 |
| 2026-02-15 | 45 | 1.50 | 4.8 | 5 | 1.88 | 4.4 |
| 2026-04-15 | 78 | 2.07 | 7.6 | 5 | 1.47 | 3.1 |
| 2026-06-01 | 109 | 2.10 | 7.8 | 7 | 1.82 | 4.2 |
| 2026-08-15 | 72 | 3.46 | 14.5 | 8 | 3.25 | 8.6 |
| 2026-09-01 | 43 | 3.77 | 16.1 | 1 | 2.96 | 7.7 |
| 2026-11-15 | 88 | 1.96 | 7.1 | 7 | 3.27 | 8.7 |
| 2026-12-01 | 39 | 2.68 | 10.7 | 5 | 2.20 | 5.4 |

- **The rise lines up with the paper.** The paper first detects emissions in December 2025, and
  the peak is in August 2026. Against the same months a year earlier: TEMPO −0.05, −0.15 and 0.17
  (1 Aug, 15 Aug, 1 Sep 2025) against 2.97, 3.46 and 3.77 (2026); TROPOMI 0.11, −0.06, −0.03
  against 2.66, 3.25, 2.96.
- **The background-subtracted index (b)** gives the same picture (TEMPO z 3.7 at 15 Dec 2025,
  11–15 in Aug–Sep 2026). It removes the mean offset but not the seasonal swing.
- **Seasonality is the main source of false structure.** In late summer 2025, before operations,
  the TEMPO enhancement fell to −0.15 (z −3.3): slow winds and the Memphis urban plume. A baseline
  built only from Dec–Jun windows biases the rest of the year, so the baseline has to be matched by
  season (decision below).
- **When the rising rule fires:** z ≥ 3 in two consecutive windows. With a gate of ≥ 8 scenes, it
  fires on TEMPO's 1 Jan 2026 window (known about 20 January, after ERA5's ~5-day lag). It never
  fires on TROPOMI with that gate. With ≥ 5 scenes it fires on 15 Apr 2026, with ≥ 3 on 15 Feb 2026.

## Negative controls (TROPOMI, same method and dates)

Operational campuses with no ECHO power-plant permit within 3 miles and no EIA-860M plant ≥ 20 MW
within 10 km. Not yet checked for on-site generation permits in ECHO's full facility list; that is
Phase 3's backtest.

| Campus | Valid scenes | Windows with z ≥ 3 after Jul 2025 | Longest run of z ≥ 3 | Max z | Rule fires (gate 3 / 5 / 8) |
|---|---:|---:|---:|---:|---|
| Microsoft Fairwater Atlanta | 275 | 0 | 0 | 1.9 | no / no / no |
| Google Fort Wayne | 272 | 2 | 1 | 4.7 | no / no / no |
| Meta Eagle Mountain | 194 | 0 | 0 | 2.5 | no / no / no |
| *Colossus 2 (for scale)* | 288 | 17 of 35 | 9 | 8.7 | yes / yes / no |

Three negatives and one positive are not a backtest. They show the method doesn't fire on quiet,
grid-served sites, including one on an urban background. They don't tune the thresholds.

## Data sources

All collection IDs were checked in NASA CMR on 20 Dec 2026.

| Source | Collection (ID) | Coverage | Latency | Access | Licence and attribution |
|---|---|---|---|---|---|
| TEMPO NO₂ L3 V04 | `TEMPO_NO2_L3` V04 (`C3685896708-LARC_CLOUD`), 0.02° grid, one file per hourly scan | 2023-08-02 to now; North America | ~2 h after the scan | Cloud OPeNDAP, Earthdata token | NASA data, no restrictions. Cite DOI 10.5067/IS-40e/TEMPO/NO2_L3.004 (NASA Langley ASDC). Validation status "provisional" |
| TEMPO NO₂ L2 V04 | `TEMPO_NO2_L2` V04 (`C3685896872-LARC_CLOUD`) | Same | ~2 h | Cloud OPeNDAP; Harmony L2 subsetter | DOI 10.5067/IS-40e/TEMPO/NO2_L2.004 |
| TEMPO V03 and NRT V02 | `C2930725014-LARC_CLOUD` (ends 2025-09-16); NRT `C3685668972-LARC_CLOUD` | — | — | — | **Not needed:** V04 is a full reprocessing back to 2023-08 and lands within hours. NRT keeps only about two weeks |
| TROPOMI NO₂ L2 (HiR) | v2: `S5P_L2__NO2____HiR` 2 (`C2089270961-GES_DISC`), processors 02.x, 2018-04-30 to 2026-11-08. v3: version 3 (`C4392195862-GES_DISC`), processor 03.00.00, from 2026-11-08 | Global, daily, ~5.5 × 3.5 km | ~2 days (OFFL) | Cloud OPeNDAP, same token. No Harmony service | "Contains modified Copernicus Sentinel data [year]", from the Sentinel data legal notice, for modified data |
| TROPOMI NRT | `S5P_L2__NO2____HiR_NRT` 3 (`C4392195910-GES_DISC`) | Rolling ~1 week | ~1 h | Same | Same. **Not needed:** OFFL lags only ~2 days |
| ERA5 wind | ERA5 0.25° through Open-Meteo's archive API, `wind_speed_100m`, `wind_direction_100m` | 1940 to ~5 days ago, global | ~5 days | Keyless; free tier for non-commercial use, < 10,000 calls a day | Open-Meteo data CC BY 4.0. ERA5 is Copernicus Climate Change Service information: credit "Generated using Copernicus Climate Change Service information [year]" plus Open-Meteo |
| GEOS-FP (tested, not recommended) | NCCS OPeNDAP `GEOS-5/fp/0.25_deg/assim/inst3_3d_asm_Nv`, `tavg1_2d_flx_Nx` | 2017-12-01 to ~12 h ago | ~12 h | Keyless | NASA GMAO |
| MERRA-2 (fallback) | `M2I3NVASM` 5.12.4 (`C1276812900-GES_DISC`), `M2T1NXSLV` (`C1276812863-GES_DISC`) | 1980 to ~2–3 weeks ago | 2–3 weeks | GES DISC, same token | NASA GMAO |
| GEMS NO₂ L2 v4.0.1 | NIER ESC, nesc.nier.go.kr | East and Southeast Asia, hourly | Not checked | Web download without login, up to 20 GB / 40 files per request; SFTP needs a written application | NIER's recommended credit: "This study was conducted using the GEMS(Geostationary Environment Monitoring Spectrometer) data provided by the Environmental Satellite Center of the National Institute of Environmental Research (NIER)." ESC-owned data is free to use; KOGL Type 1 data needs the source shown. Which mark the NO₂ files carry is unverified |
| Sentinel-4 L2 NO₂ | EUMETSAT. Data guides published 14–15 Oct 2026 | Europe and North Africa | — | **Not in the Data Store** (203 collections, 20 Dec 2026) | Stub until released |
| EPA CAMPD | Hourly CEMS NOx, api.data.gov key (`CAMPD_API_KEY`) | US plants | — | Phase 4 only | US government work |

**TROPOMI processor changes.** 02.08.00 ran from 2024-11-16, 02.09.01 from 2025-11-22, and
03.00.00 from 2026-11-08. The S5P product readme (v3.0, 2026-11-11) says 03.00.00 changes
tropospheric columns "typically up to 5–10%" (a new MONKI air-mass-factor table, larger at high
solar zenith angles) and 02.09.01's effect is "small". It announces no reprocessing to v3. A
downwind-minus-upwind difference cancels most of a multiplicative change. Still, the cache should
record the processor version per window and flag windows that straddle a change. Note that
02.09.01 began the week Colossus 2 started.

## Cost per site per two-week window

Measured at Colossus 2 over 49 windows (Dec 2024 to Dec 2026). NO₂ requests go only to windy
scenes: wind is fetched first and calm scenes are skipped, which saves about 30%.

| Route | Granules listed / windy | NO₂ requests | NO₂ bytes | Request-seconds | Wall time (concurrency) |
|---|---|---:|---:|---:|---:|
| TEMPO L3, OPeNDAP DAP4 CSV | 208 / 148 | 442 (3 per scan) | 9.1 MB (61 kB per scan) | 363 | 49 s (8) |
| TEMPO L2, OPeNDAP DAP4 CSV | 208 / 147 | 8.0 per granule | 205 kB per granule | 5.3 per granule (~780 per window) | ~2.2× L3 (see below) |
| TEMPO L2, Harmony subsetter | 17 per day | 1 job per request | 1.2 MB for one day (71 kB per granule, NetCDF-4) | — | **12.2 min for one day** (job queued) |
| TROPOMI L2, OPeNDAP DAP4 CSV | 19 / 13 | 88 (6.8 per orbit) | 4.7 MB (363 kB per orbit) | 69 | 21 s (4) |
| ERA5 wind, Open-Meteo | — | 1 | 10 kB | 0.2 | < 1 s |
| GEOS-FP wind, NCCS OPeNDAP | — | ~12 (chunked) | small | ~0.85 s per time step | ~6 min; 504 and 502 errors |
| CMR granule search | — | 1–2 | 1.2 MB (TEMPO), 0.16 MB (TROPOMI) | < 1 | < 1 s |

Over 21,674 TEMPO and 4,295 TROPOMI requests at concurrency 8 and 4, NASA returned no 429s and no
failed granules. Not measured: DAP4 binary instead of CSV (likely 2–3× fewer bytes) and one
multi-variable constraint per scan instead of three requests. Both are easy wins for Phase 2.

### Does it fit in GitHub Actions?

Sites: 85 under TEMPO (79 Epoch campuses in the US and 6 pipeline sites) and 112 under TROPOMI
(101 Epoch plus 11 pipeline). Each weekly run has at most one new window per site.

| Job | Arithmetic | At concurrency 8 |
|---|---|---:|
| Weekly, TEMPO | 85 sites × 363 request-s | 64 min |
| Weekly, TROPOMI | 112 × 69 request-s | 16 min |
| Weekly, wind + CMR | ~310 small calls | ~2 min |
| **Weekly total** | | **~80 min** (~40 min at 16) |
| Backfill TEMPO from 2023-08 (81 windows), all windy scenes | 85 × 81 × 363 | 87 h |
| Backfill TEMPO from 2023-08, capped at 60 scenes per window | ×0.4 | ~35 h |
| Backfill TROPOMI from 2023-01 (96 windows) | 112 × 96 × 69 | 26 h |
| Backfill TROPOMI from 2019-01 (192 windows) | 112 × 192 × 69 | 51 h |

The weekly run fits in one job, but not inside today's `refresh` job (180-minute timeout, already
doing everything else). Give it its own job in `refresh.yml`, `--only emissions` with a 300-minute
timeout, which also keeps a NASA outage from blocking the rest of the refresh. The backfill runs
as manual dispatches of ≤ 5 h each that resume from the cache (7 for TEMPO, 5 for TROPOMI from
2023). Downloads are transient: ~63 GB for the TEMPO backfill and ~50 GB for TROPOMI, never
stored. Stored: per-window metrics (~0.3 kB × ~18,000 site-windows ≈ 5 MB of JSON) plus one
rotated baseline field per site and instrument (~8 kB each). The spike's per-granule cache (64 MB
for one TEMPO site) is a spike convenience, not a design.

## TEMPO L2 or L3

Both runs used the same four windows at Colossus 2, two before operations and two after, with 30
windy scenes per window spread evenly, concurrency 4.

| Window | L2 scenes | L2 enh. | L3 scenes | L3 enh. |
|---|---:|---:|---:|---:|
| 2025-06-01 | 10 | 0.26 | 10 | 0.30 |
| 2025-06-15 | 16 | 0.55 | 18 | 0.59 |
| 2026-08-01 | 15 | 2.53 | 17 | 2.35 |
| 2026-08-15 | 15 | 3.04 | 16 | 3.57 |

| Per scene | L2 | L3 |
|---|---:|---:|
| Requests | 8.0 (row count, 2 coarse geolocation, 5 block variables) | 3.0 (plus the grid, once per run) |
| Bytes | 205 kB | 63 kB |
| Request-seconds | 5.3 | 2.4 |

**Recommendation: L3 V04.** The two agree within sampling noise. L3 costs about a third of the
bytes and half the request time, and its fixed grid means no geolocation reads. That's what makes
the weekly refresh fit. L2 stays the reference for Phase 4's flux, where the paper's native
pixels matter, and for spot checks of a flagged site.

## Coverage of tracked campuses

From the published `campuses.json` on the data branch. Footprints are approximate; Phase 1 should
set each site's flags from a CMR granule search at the site, because CMR's TEMPO box (10–80 N,
170–10 W) is looser than the instrument's field of regard.

| | Epoch campuses | Pipeline sites |
|---|---:|---:|
| TEMPO and TROPOMI | 79 (all US) | 6 |
| GEMS and TROPOMI | 12 (China 7, Malaysia 4, Indonesia 1) | 3 (South Korea 2, Andhra Pradesh) |
| Sentinel-4 area and TROPOMI | 7 (UK, France, Portugal, Norway, Sweden, Finland, Iceland) | 0 |
| TROPOMI only | 3 (UAE, Melbourne, Narvik above 65 N) | 2 (Gujarat, Brazil) |

Analysis should centre on the generating site when one is known (Phase 1's
`power_sources.json`), otherwise on the campus point. For Colossus 2 the two are 0.9 km apart,
which matters at a 2 km inner radius.

## Gaps and risks

- **Seasonality and urban backgrounds** make a single pooled baseline misleading (Memphis, late
  summer 2025). Seasonal matching needs ≥ 12 months before operations, which TEMPO lacks for
  campuses operating before about mid-2024.
- **Few TROPOMI scenes** (median 6, minimum 1 per window). Single-window spikes like Fort Wayne's
  are expected. Pool to 4 weeks, or require consecutive windows with an instrument-specific gate.
- **Neighbouring sources inside 15 km** look like the campus: power plants, refineries,
  highways, and other campuses (Colossus 1 is 13.7 km from Colossus 2's turbines). The
  confounder flag in Phase 2 matters as much as the threshold.
- **Wind:** a single 100 m wind is a proxy for the paper's PBL-mean HRRR wind. Direction errors
  rotate plumes out of the ±25° wedge and bias the index low, not high.
- **Detection limit:** the paper says the permitted rate (~47 kg/h) would be undetectable. Read a
  quiet campus as "nothing large and poorly controlled", never as "no emissions".
- **TEMPO V04 is still "provisional"**, and TROPOMI's processor changed mid-record.
- **Open-Meteo** is a third party with non-commercial terms and rate limits. MERRA-2 is the
  fallback on the same token, but its 2–3 week lag delays every alert by about two weeks.
- **Not done here:** Colossus 1 and Stargate Abilene (Phase 3 positives), the HRRR comparison, any
  flux or kg/h, and DAP4 binary.

## Open decisions (recommendations)

1. **Review gate on, or publish unreviewed signals marked as such?** Recommend **on**, with
   `PUBLIC_UNREVIEWED_ALERTS` off by default as planned. The spike shows why: single-window spikes
   at a quiet site (Fort Wayne, z 4.7), seasonal swings of ±3σ before operations, and processor
   changes. A wrong public signal about a named company costs more than a delay of a week. Route
   unreviewed alerts to the `emissions` issue and the Sunday queue.
2. **Wind source?** Recommend **ERA5 (100 m) through Open-Meteo for every instrument:** global
   and consistent, keyless, ~5 days behind, and one call per site-window (~200 calls a run against
   a 10,000-a-day limit). Keep **MERRA-2** (same Earthdata token) as the coded fallback. Drop
   GEOS-FP: its server costs 0.85 s per time step and timed out. ERA5 straight from the Copernicus
   CDS only earns its extra key and queued jobs if we later need PBL-mean wind from model levels.
   HRRR stays optional, for a US comparison with the paper in Phase 4. Judgment call for you:
   Open-Meteo's free tier is for non-commercial use. That fits the project today; revisit if it
   ever takes sponsorship or ads.
3. **GEMS now or later?** Recommend **later, behind a flag** (`EMISSIONS_GEMS=0`). Its 12 Epoch
   and 3 pipeline sites already get daily TROPOMI. GEMS has no subsetting API (whole-scene files,
   ≤ 40 per web request), so per-site cost would be orders of magnitude above OPeNDAP, and the
   redistribution mark (KOGL) on the NO₂ files is unverified. Add it once TROPOMI's Asian sites have
   a season of results.
4. **Backfill depth?** Recommend **TEMPO from 2023-08 (mission start) for TEMPO sites, capped at
   60 scenes per window for the backfill (all scenes for new windows), and TROPOMI from 2023-01
   for every site**, both as resumable manual dispatches (~7 + 5 runs). That gives most campuses
   ≥ 12 months before operations, and covers Colossus 1's 2024 turbine period. Deeper TROPOMI
   history (to 2018) on demand for single sites; full depth is 51 h for little gain. Campuses
   operating before the record starts get "no pre-operation baseline".
5. **kg/h or index only?** Recommend **the enhancement index only** for now. kg/h needs the
   paper's flux step and a CEMS calibration (Phase 4). Even then, publish it only for sites that
   pass the quality gates, with ± uncertainty, starting with Colossus 2, where the PNAS numbers
   are a check.

Other judgment calls the later phases need from you:

- **TEMPO L3 rather than L2** (see above).
- **Per-instrument scene gates and window length:** TEMPO ≥ 8 scenes per two weeks; TROPOMI either
  ≥ 3–5 or four-week windows. Tune both in the Phase 3 backtest.
- **Seasonally matched baselines** (same half-month ± one window in earlier years) when ≥ 12 months
  of pre-operation data exist, otherwise the pooled baseline with a flag.
- **Record TROPOMI's processor version per window** and flag windows across a change.

## Reproduce

Inside the dev container, from the repo root. NO₂ needs an Earthdata token in a file outside git,
or in `EARTHDATA_TOKEN`. In Earthdata Login, approve the "NASA GESDISC DATA ARCHIVE" application.

```sh
uv run python scripts/emissions_spike.py --instrument tempo-l3 --start 2024-12-01 \
  --concurrency 8 --token-file <token file> --out runs/emissions-spike/full
uv run python scripts/emissions_spike.py --instrument tropomi --start 2024-12-01 \
  --concurrency 4 --token-file <token file> --out runs/emissions-spike/full
uv run python scripts/emissions_spike.py --instrument tropomi --lat 33.457 --lon -84.525 \
  --start 2024-12-01 --token-file <token file> --out runs/emissions-spike/neg/fairwater-atlanta
python3 scripts/emissions_spike_report.py runs/emissions-spike/full/*.json
uv run python scripts/emissions_spike_harmony.py --token-file <token file> --day 2025-07-02 \
  --out runs/emissions-spike/harmony
uv run python scripts/emissions_spike.py --list-only ...   # CMR and wind only, no token
```

Runs on 20 Dec 2026 took 40 min (TEMPO L3), 17 min (TROPOMI) and ~20 min for each negative control.
