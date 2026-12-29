# Compute Frontier

**Where is the world's AI compute, who is building it, and is it actually getting built?**

Compute Frontier is a map and monitor of the AI data center build-out. It puts every known AI campus
on one globe, gives each a dossier with sources, and refreshes itself every week, with a change log
of what moved since the last run.

Status: early. The static site is ready to deploy on GitHub Pages at
[`https://bgeier.github.io/compute-frontier/`](https://bgeier.github.io/compute-frontier/) once the first data refresh has run (see
[Publishing](#publishing)). The plan is in [docs/PLAN-public.md](docs/PLAN-public.md).

## What's on the map

| Layer | What | Source |
|---|---|---|
| AI campuses | About 100 of the largest AI data centers: owner, users, power (MW), H100-equivalents, capital cost and a dated construction timeline | [Epoch AI, AI data centers](https://epoch.ai/data/ai-data-centers) |
| Pipeline | Announced projects Epoch doesn't track yet, each with its stage and the pages it was read from | Hand-researched, `engine/data/planned.json` |
| Underwater data centers | Submerged computing facilities and historical pilots, with approximate offshore locations and capacity where reported | Project records and public reports cited in each dossier |
| Other data centers | About 5,000 buildings and sites tagged as data centers, under construction or proposed | OpenStreetMap |
| Owner and user links | Optional lines from each campus to the headquarters of its owners and users, styled by strength of evidence | Epoch, plus our reported users in `engine/data/reported_users.json` |
| Power plants | Optional layer: US plants of 20 MW or more, colored by fuel, planned capacity shown hollow | EIA-860M |

Each campus dossier shows:

- **Timeline:** each entry is marked as cited (with a link), inferred from several sources, observed, or
  projected, so readers can see what rests on what.
- **Owners and users:** Epoch's confidence for each, and our separately sourced reported users. Disputed
  claims are flagged.
- **Power nearby:** generation within 10 and 50 km by fuel, plants next to the campus and when they
  came online, and what is planned. A plant is called "possibly built for the campus" only when its
  name or timing points that way. That is a timing and location match, not proof of a contract.
- **Utility:** candidate utilities for the county and their commercial and industrial prices against the
  state average (EIA-861).
- **Surroundings:** water stress of the river basin (WRI Aqueduct), air quality and yearly NO₂.
- **NO₂ change:** a satellite reading every two weeks for each North American campus, with an alert when the
  air downwind of it holds clearly more NO₂ than before (`engine/no2.py`). It can spot large new gas
  plants. It can't measure emissions or show that a rule was broken.
- **The money:** a scorecard of the public companies paying for the build-out, from their SEC filings.

## How it stays current

A GitHub Actions workflow ([`refresh.yml`](.github/workflows/refresh.yml)) refreshes the data every
Monday, plus SEC filings daily during filing seasons:

1. `python -m engine.export --refresh` pulls each source and writes static JSON.
2. `engine.checks` compares the new export with the last published one and holds it back if
   something looks broken. For example, a source losing more than 10% of its rows, or a campus
   moving more than 5 km or disappearing.
3. `engine.changes` writes the change log, as `changes.json` and an RSS feed: status changes (a
   campus going operational, say), new and removed campuses, new timeline entries, changed owner
   and user links, and new company filings.
4. The export is committed to the `data` branch, and [`deploy.yml`](.github/workflows/deploy.yml) builds
   `site/` with it and publishes to GitHub Pages.

Anything that goes wrong opens an issue labelled `refresh`. Which inputs update by API and which by
hand, and how often, is in [docs/SPIKE-data-sources.md](docs/SPIKE-data-sources.md).

## Analytics

The site counts visits with [GoatCounter](https://www.goatcounter.com): no cookies, no personal
data, nothing stored in the browser, so there is no consent banner. It counts page views (the page
a visitor lands on, and each campus opened in the map as a view of that campus's page) and where
visitors came from, read from the referrer or from a `?ref=` tag on a link (for example
`https://bgeier.github.io/compute-frontier/?ref=hn`).

It is off by default. The deploy adds GoatCounter's script only when the repository variable
`ATLAS_GOATCOUNTER` (Settings, Secrets and variables, Actions, Variables) is set to a GoatCounter
site code, such as `computeatlas` for `computeatlas.goatcounter.com`. Forks and local builds count
nothing.

## Monday email

Readers can subscribe to a weekly email of what moved. [Buttondown](https://buttondown.com) keeps the
addresses and sends it. The Monday refresh saves the email as a draft (`engine/newsletter.py`), and a
person reads and sends it. A week with nothing notable makes no draft.

It is off by default. To turn it on:

1. Create a Buttondown newsletter.
   - Under Settings → General, set the newsletter's name. The confirmation email uses it.
   - Under Settings → Email, fill in the author name and mailing address, and add
     `{{ newsletter.address }}` to the footer, or the address won't show. US law requires a postal
     address in commercial email. It is public, so a PO box is better than a home address.
   - Leave double opt-in on, and open and click tracking off.
2. Add its API key as the repository secret `BUTTONDOWN_API_KEY`. The Monday refresh then saves drafts.
   Saving drafts works on the free plan.
3. Send yourself a test email, and check that it shows the postal address and an unsubscribe link.
4. Set the repository variable `ATLAS_BUTTONDOWN` to the newsletter's username, and run the `deploy`
   workflow. The Subscribe button appears.

To see this week's email without saving it: `python3 -m engine.newsletter --changes <changes.json>`.

## Run it locally

**The static site** (what GitHub Pages serves). Run this inside the dev container:

```bash
uv run python -m engine.export --refresh --out site/public/data
cd site && npm ci && ATLAS_BASE=/ npm run dev
```

Set `PUBLIC=1` to export only what the public site may republish. That leaves out PeeringDB and
market prices.

**The full local app** (engine API and the atlas on a 3D globe, with PeeringDB colocation and
satellite imagery layers):

```bash
.devcontainer/compose up -d
```

Then open http://localhost:3020/atlas. The engine API is at http://localhost:8098/docs. Setup
and settings are in [.devcontainer/README.md](.devcontainer/README.md).

## Layout

| Path | What |
|---|---|
| `engine/datacenters.py` | The atlas pipeline: fetches and merges the sources, with a cache in `runs/datacenters/` |
| `engine/export.py` | Writes the static data the site reads |
| `engine/checks.py`, `engine/changes.py` | Pre-publish checks and the weekly change log |
| `engine/power.py`, `engine/utility.py`, `engine/surroundings.py`, `engine/scalers.py` | Power, utility, surroundings and company scorecard |
| `engine/connections.py`, `engine/companies.py`, `engine/dedup.py` | Owner and user links, company headquarters, and OSM-to-Epoch dedup |
| `engine/imagery.py` | Yearly Sentinel-2 chips per campus, made monthly by `.github/workflows/imagery.yml` |
| `engine/data/` | Hand-kept data: planned projects, reported users, company headquarters |
| `site/` | The static site (Vite, React, MapLibre) |
| `integrations/osiris/` | The atlas page for the local globe app |
| `docs/` | Plan, spec and data source inventory |

## Sources and credits

Epoch AI, "AI data centers" (CC BY 4.0) · © OpenStreetMap contributors (ODbL) · US Energy
Information Administration, EIA-860M and EIA-861 · SEC EDGAR · WRI Aqueduct 4.0 (CC BY 4.0) ·
EPA ECHO · NASA and Copernicus Sentinel-5P · yearly campus images made from Copernicus Sentinel-2
(contains modified Copernicus Sentinel data), via Microsoft Planetary Computer · Wikidata (CC0) · FCC Census Block API · basemap by
OpenFreeMap and OpenMapTiles.

The local app also uses PeeringDB, Sentinel-2 cloudless by EOX IT Services GmbH (contains modified
Copernicus Sentinel data) and Esri World Imagery. Their terms don't allow them on the public site.

OSM-derived data published on the `data` branch stays under the ODbL.

## Corrections

Every claim about a company carries its source, and claims we couldn't confirm say "reported". If
something is wrong or out of date, [open an issue](https://github.com/bgeier/compute-frontier/issues/new)
with a link to a better source. Nothing here is investment advice.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Code: [MIT](LICENSE). Data: under each source's own license, above.
