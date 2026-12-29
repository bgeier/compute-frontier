# Compute Frontier: plan for a public site

Status: draft, November 2026; hosting moved to GitHub Pages on 28 November 2026. Builds on `docs/SPEC-poc.md` (what exists) and issue #1 (intent).
Tracked on GitHub as one north star issue (#10), one issue per milestone (M1–M7 below), and task
issues for the path to an automated site (M1–M3).

## North star

A free, trusted public atlas of the AI compute build-out: **where it is, how fast it is going up,
what it asks of local water and air, and how much of it is paid for with debt.** Refreshed weekly,
summarized monthly, every number traceable to a public source.

How we'll know it's working, 6 months after launch:

| Measure | Target |
|---|---|
| Data freshness | No source more than 8 days stale (SEC: within 7 days of a filing) |
| Monthly report subscribers | 1,000 |
| Returning visitors | 25% of monthly visitors |
| Citations | Cited or linked by 3+ news outlets, newsletters or papers |
| Donations | Cover the domain, email service and imagery processing (about $5–15 a month) |
| Corrections | Every reported error answered within 7 days |

## What changes from the PoC

The PoC is a local tool with an unauthenticated engine. A public site needs a smaller surface:

- **Static, read-only site.** Precompute everything into JSON and pre-render pages; no public engine.
  The FastAPI engine has no auth, so it stays private (or runs only as the refresh job).
- **Pages search engines can read.** `/atlas` is a client-rendered map. Add server-rendered pages:
  one per campus (`/site/stargate-abilene`), per company (`/company/meta`), the scorecard, the monthly
  reports and a methodology page.
- **Smaller payloads.** `/datacenters` is 2.7 MB of uncompressed GeoJSON. Serve it gzipped and split
  (campuses first, OSM by region), so a first visit is about 1 MB.
- **Sources we're allowed to republish** (see Legal).

## Architecture on GitHub Pages

The site is open source and non-profit, so it runs on free GitHub infrastructure: GitHub Pages
serves the static files and GitHub Actions runs the refresh. Nothing runs between refreshes.

```text
GitHub Actions "refresh" (cron: weekly; daily SEC check in filing season; manual)
   │  uv run python -m engine.export
   │    ├─ refresh: datacenters.py, surroundings.py, scalers.py (caches from the data branch)
   │    ├─ checks: row counts, moved campuses, debt jumps → fail = keep last good data
   │    └─ export: static JSON + change log (diff against the last snapshot)
   ▼
"data" branch: caches + published JSON, one commit per refresh (git history = versioned snapshots)
   │  on success
   ▼
GitHub Actions "deploy" (on push to main under site/, or after a refresh)
   │  build site/ (static atlas app) with data/ copied in
   ▼
GitHub Pages (CDN) ── bgeier.github.io/compute-frontier, later a custom domain

GitHub Actions "imagery" (cron: yearly, and when new campuses appear) → Sentinel-2 chips → data branch
Failures and token expiry → the workflow opens or updates an issue labelled "refresh"
Email: monthly report via a newsletter service (Buttondown or similar), archive pages on the site
```

- **Static atlas app in `site/`.** The Osiris overlay needs a Next.js server (its `/api/engine`
  and tile proxies), so the public atlas becomes a small standalone app (Astro, with the map as a
  React island so campus and company pages can be pre-rendered later). It ports
  `integrations/osiris/atlas-page.tsx` and reads `data/*.json` instead of the engine. The local
  Osiris overlay keeps working for development.
- **Static data, made by `engine/export.py`.** Everything the page fetched from the engine today
  becomes a file:

  | Engine endpoint today | Static file |
  |---|---|
  | `/datacenters` | `data/campuses.json` (Epoch) + `data/osm/<region>.json`, loaded after the campuses |
  | `/datacenters/site/<id>` | `data/sites/<id>.json` for campuses; OSM sites use their map properties |
  | `/datacenters/scalers` | `data/scalers.json` |
  | `/datacenters/status` | `data/status.json` (source dates, last refresh, checks) |
  | `/api/proxy-tiles` (EOX, Esri) | `data/imagery/<campus>/<year>.webp`, our own Sentinel-2 chips |

  A public build leaves out sources not cleared for republishing (see Legal): PeeringDB, Yahoo
  prices (so no market cap) and Esri.
- **Caches live in the `data` branch**, not in Actions caches (which expire after 7 days unused).
  Water cells, NO2 and air permits refresh incrementally, so a weekly run only fetches what changed.
  At about 7 MB of JSON per snapshot plus ~100 MB of imagery, the branch stays well under GitHub's
  limits; old imagery can move to release assets if it grows.
- **Secrets:** `EARTHDATA_TOKEN` as a repository secret (NO2 only). Every other source is keyless.
  SEC asks for a contact in the User-Agent: use a project address, not a personal one.
- **Basemap:** OpenFreeMap (free, keyless, no usage tiers) instead of Carto.
- **The repository must be public.** GitHub Pages on a private repo needs a paid plan, and Actions
  minutes are unlimited only for public repos. Before flipping it: audit history for secrets, keep
  `.devcontainer/.env` and `runs/` out, and add a README and license notes.

GitHub's limits that matter: a Pages site up to 1 GB, about 100 GB of bandwidth a month (soft),
jobs up to 6 hours, and scheduled workflows in public repos pause after 60 days without repository
activity (the weekly data commits should count; check after launch). If traffic outgrows Pages,
the same build deploys to Cloudflare Pages (unlimited bandwidth, free) without code changes.

### Deploying

`.github/workflows/deploy.yml` builds `site/` with the `data` branch's `published/` (and
`imagery/`, once it exists) copied into `site/public/data/`, and deploys it to Pages. It runs on a
push to `main` under `site/`, after each successful `refresh`, and by hand.

- **One-time setup:** Settings → Pages → Source: **GitHub Actions**. The `data` branch must exist
  (run `refresh` once) or the deploy fails with a message saying so.
- **Pages needs a public repo or a paid plan** (#13), so the first deploy waits for that.
- **Custom domain later:** add it under Settings → Pages (and a `CNAME` in `site/public/`), turn on
  HTTPS, and set `ATLAS_BASE` to `/`. Until then the site is bgeier.github.io/compute-frontier.

## Cost (per two weeks)

| Item | Quiet (2k visits) | Steady (25k visits) | Viral day (+200k visits) |
|---|---|---|---|
| GitHub Pages hosting and bandwidth | $0 | $0 | $0 (may hit the soft cap; move to Cloudflare Pages) |
| GitHub Actions refresh, deploy, imagery | $0 (public repo) | $0 | $0 |
| Data, tiles, imagery sources | $0 | $0 | $0 |
| Domain (optional, ~$12/yr) | ~$0.50 | ~$0.50 | ~$0.50 |
| Email service | $0 (free tier) | ~$4.50 | — |
| **Total per two weeks** | **~$0–0.50** | **~$5** | **~$0 extra** |

The real cost is time: about an hour every two weeks to read the refresh issue, plus fixing a source
when its format changes. The money risk is licensed tiles; using Carto, Esri or EOX tiles at scale
could cost $500+/month or need a license, which is why imagery and basemap move to our own files.

Google Cloud (Firebase Hosting, a Cloud Run job, a versioned bucket) stays the fallback if the
project needs private data or server-side features: about $1 per two weeks quiet, $8 steady,
plus about $30 per viral day.

## Keeping the data fresh

| Source | Changes | Refresh | What can break |
|---|---|---|---|
| Epoch AI campuses + timelines (CSV) | Weekly | Weekly | Column renames |
| Epoch map page (points, notes) | Weekly | Weekly | Page layout (it's scraped); ask Epoch for a feed |
| OpenStreetMap (Overpass) | Continuous | Monthly, region by region | Overpass capacity |
| SEC filings (capex, debt, cash flow) | Quarterly | Daily in filing season, else weekly | Companies switching XBRL tags |
| EPA ECHO air permits | Weekly | Weekly | — |
| WRI Aqueduct water stress | Every few years | On new version | Carto table names |
| NASA TEMPO NO2 (two-week change) | Hourly scans; a window closes twice a month | Weekly (30 min cap). First fill: run `refresh` with `only: no2` until nothing is left (about 2 hours in all, 140 min cap per run). New alerts wait for a review in `engine/data/no2_reviews.json` | Earthdata token expiry; Open-Meteo free tier (non-commercial use) |
| NASA HAQAST NO2 (annual) | Yearly (~March) | Monthly check | Earthdata token expiry (60 days; a repository secret) |
| Sentinel-2 yearly chips | Yearly | Yearly, plus new campuses | — |

Also needed:
- **Snapshots and a change log.** Keep every refresh as a commit on the `data` branch and diff it: new campuses,
  status changes, MW online, new permits, scorecard moves. This feeds the monthly report and a
  "What changed" page.
- **Checks before publishing.** Row counts, no campus moving more than 5 km, debt series without jumps
  over 50% unless a filing says so, and a refresh that fails keeps the last good data.
- **Alerts** as GitHub issues: the refresh workflow opens or updates one labelled `refresh` when a
  source fails twice in a row or a check blocks publishing, and 10 days before the Earthdata token
  expires.
- **A small manual queue:** new scalers and owner names, ticker changes, reader corrections.

## Automated refresh

`.github/workflows/refresh.yml` (#17, #20) runs the refresh on GitHub Actions:

- **When:** every Monday 06:00 UTC (everything), daily at 07:00 UTC during the SEC filing seasons
  (20 Jan–10 Mar, 20 Apr–15 May, 20 Jul–15 Aug, 20 Oct–15 Nov; `--only scalers`, skipped on
  Mondays), and by hand from the Actions tab with an `only` choice.
- **What:** checks out `main` and the `data` branch into `data/` (an orphan branch, created on the
  first run), restores each cache file's date from git history, runs
  `python -m engine.export --refresh` with `ATLAS_CACHE_DIR=data/cache` and `PUBLIC=1` into
  `data/next`, then `engine.checks` against `data/published`. On a pass it writes the change log
  (`engine.changes`), moves `next` to `published` and commits to `data` with the change log as the
  commit body; a full run also publishes a release `data-YYYY-MM-DD`. On a failure it commits the
  caches only, so the site keeps the last good export.
- **Alerts:** `.github/scripts/alert.py` opens or comments on one issue labelled `refresh` when a run
  doesn't publish (with the checks' summary and the run link) and closes it when a later run
  publishes; opens one 10 days before the Earthdata token's `exp` claim; and opens one when a
  source in `status.json` `source_dates` is older than its interval in `docs/SPIKE-data-sources.md`.

What the owner sets once:

- **Secret `EARTHDATA_TOKEN`** (Settings > Secrets and variables > Actions > Secrets): an
  Earthdata Login token, renewed every 60 days. Without it the NO₂ refresh is skipped.
- **Variable `ATLAS_CONTACT`** (same page, Variables): the project contact address for SEC's
  User-Agent, not a personal one.
- **Workflow permissions** (Settings > Actions > General): "Read and write permissions", so the
  workflow can push to `data`, create releases and open issues.
- **Schedules run only from the default branch.** The workflow has to be on `main` before the
  crons fire; a manual run needs it there too.

Notes:

- Pushes made with the workflow's `GITHUB_TOKEN` don't trigger other workflows, so the deploy
  should start on `workflow_run` of `refresh` (or be called from it), not on a push to `data`.
- The 60-day inactivity rule disables schedules in public repositories without activity. Whether
  bot commits to the `data` branch count is not documented; check after launch. GitHub emails the
  owner before it disables a schedule, and one click re-enables it.
- Per-source failure counts in `status.json` (open an issue when one source fails twice in a row)
  need engine support and are not done yet; today any failed run opens the issue.

## Why people come back and share

- **The monthly report** (email plus a page on the site): what came online, what broke ground, who
  borrowed how much, scorecard moves, and one before/after image of the month. Short, one chart,
  every number linked.
- **Shareable pages:** a permalink per campus and company, with a social card that shows the campus's
  before/after imagery and its MW.
- **Before/after slider** on each campus: the most shareable thing on the site.
- **Follow a campus or company** and get an email when it changes status or files.
- **Quarterly scorecard** timed to earnings season, with methodology and the ranks behind it.
- **Downloads:** CSV/JSON of the joined dataset, with a Zenodo DOI per quarterly snapshot so
  researchers can cite it. RSS for the change log.

### The monthly report

1. Headline: GW online across tracked campuses, change from last month.
2. New and changed campuses (status, MW, owner), with images.
3. Money: new debt and capex from filings this month; scorecard changes.
4. Siting: new campuses in high water-stress basins; new air permits near campuses.
5. One chart, one image, three links. Plain text alternative. Unsubscribe link and postal address.

## Donations

- A `/support` page: what it costs to run (live numbers from the budget), what donations pay for
  (hosting, imagery processing, time), and what they don't buy (no influence on rankings, no ads).
- GitHub Sponsors (no fees for individuals) plus one card option (Ko-fi or Stripe Payment Link).
- Say clearly that donations aren't tax-deductible, unless the project later joins a fiscal sponsor.
- No perks that make the site commercial, because several sources allow non-commercial use only.

## Legal

Not legal advice; the items marked **blocker** should be settled before launch. The public build
(`PUBLIC=1` and the static `site/`) already leaves out PeeringDB, Yahoo prices, EOX and Esri, so
those blockers hold only for the local app. Open gaps are tracked in the "Clear the public build
legally" issue.

| Topic | Issue | Plan |
|---|---|---|
| Code | The project started as a fork of an MIT-licensed project, whose original copyright notice stays in `LICENSE`; `integrations/osiris/` and the overlay patch derive from Osiris (MIT) | Add our copyright line to `LICENSE`; ship Osiris's MIT notice (e.g. `LICENSES/osiris.txt`) |
| **Commit history** (blocker) | Making the repo public publishes the author email of every commit, including a personal address on about 35 commits | Accept it, or publish a fresh repo with a squashed history; set GitHub's private commit email for future commits |
| **PeeringDB** (blocker) | AUP forbids passing data on in bulk without approval, and commercial use | Drop the layer at launch, or get written permission |
| **Yahoo Finance prices** (blocker) | Unofficial endpoint; its terms don't allow republishing | Drop market cap from the public site, or license a price feed |
| **EOX Sentinel-2 cloudless** (blocker) | Free tiles are CC BY-NC-SA, non-commercial; commercial use needs a license | Use our own Copernicus chips, or get EOX's written OK for a donation-funded, ad-free site |
| **Esri World Imagery** (blocker) | Keyless use in non-Esri apps is restricted; needs an ArcGIS account and limits | Drop, or use an ArcGIS Location Platform key within its free tier |
| Carto basemap | Needs a key; free tiers cap tile requests | Switch to OpenFreeMap / Protomaps |
| Epoch AI | The CSVs are CC-BY 4.0; the campus points come from the props of the map page, which the license doesn't clearly cover | Credit on every page; ask Epoch to confirm the points may be republished, or to publish them |
| OpenStreetMap | ODbL: attribution; derived databases we distribute stay ODbL | Credit; put an ODbL notice on the `data` branch covering `osm.json` and the OSM parts of `sites/`, separate from the code's MIT |
| SEC EDGAR | Public; fair-access rules ask for a declared User-Agent with contact | Use a project contact address (not a personal one); stay under 10 requests/s |
| NASA / Copernicus | Free; GES DISC asks for the dataset citation with "Copernicus Sentinel data processed by ESA" | Keep the citation (doi:10.5067/ACADNS5UBWPQ) |
| Sentinel-2 L2A chips (Planetary Computer) | Copernicus data is free and open, with attribution | Credit "Contains modified Copernicus Sentinel data [year]" wherever chips show |
| EIA-860M, EIA-861, FCC, Wikidata | US government works (public domain) and CC0 | No license duty; credit them in the footer anyway |
| WRI Aqueduct, EPA ECHO, Nominatim | CC-BY; public; Nominatim forbids heavy use | Precompute everything; never geocode per visitor |
| Statements about companies | Rankings of named companies can read as accusations | Neutral wording ("funding strain", not "toxic"), sources and methodology on every claim, a corrections process, "not investment advice" |
| **Reported users and planned projects** (blocker) | `reported_users.json` and `planned.json` tie named companies to sites; ByteDance at Malaysian campuses can read as an export-control accusation | Keep "reported" wording, a cited source per claim and the disputed flag; add a corrections contact and a methodology note to the site before launch |
| ArusGrid and other trackers | Unclear whether their tenant data may be reused or only linked | Link and cite only; copy nothing until reuse is cleared |
| Privacy | Email list (CAN-SPAM, GDPR for EU readers) | Double opt-in, unsubscribe, postal address, privacy policy, cookieless analytics |
| Critical infrastructure | Mapping data centers | Only data already public (OSM, filings, Epoch); no site security details |
| Donations | Personal income; not tax-deductible | Say so; consider a fiscal sponsor later |

## Audiences

1. **Energy and grid people:** utility planners, ISO analysts, energy consultants and researchers.
2. **Investors and credit analysts** following hyperscaler capex and debt, and neoclouds like CoreWeave.
3. **Journalists:** tech, climate, energy and local reporters (data center fights are local stories).
4. **Communities and advocates** near proposed campuses: water, air permits, power.
5. **AI policy and research:** compute governance, AI economics, Epoch's own readers.
6. **Curious public** drawn in by satellite before/after images.

## Expectations

Honest ranges for a niche data site with no budget:

- **Launch month:** a Show HN or a widely shared post can bring 10k–50k visits in a few days; without
  one, expect a few hundred.
- **Steady state after 6 months:** 3k–15k visits a month, mostly from search on campus names,
  newsletters and journalists; returning readers come through the monthly report.
- **Subscribers:** 1–3% of engaged visitors; 300–1,500 in the first year.
- **Donations:** typically 0.05–0.2% of visitors give, most $5–25. Expect $20–150 a month: enough for
  hosting, not for time. Bigger support would come from a grant or a sponsor (foundations funding
  energy or AI-governance research), which a citable dataset makes possible.

## Getting it in front of people

- **GitHub:** public repo with a clear README, screenshots, the methodology, a data dictionary and
  quarterly releases. Topics: `data-centers`, `ai-compute`, `satellite-imagery`, `open-data`.
- **Paper (arXiv):** a dataset and methods paper: building the atlas, the before/after imagery, the
  scorecard method and its limits, and findings (for example, no detectable NO2 change at most
  campuses at 1 km). Category cs.CY with a cross-list to econ.GN. A first-time submitter needs an
  endorsement from someone who has published in that category. Pair it with a Zenodo DOI.
- **LinkedIn and Bluesky/X:** one chart or before/after image per post, from the monthly report. Credit
  and tag Epoch AI and the reporters who cover this.
- **Direct outreach:** Epoch AI (credit, possible feed), energy and AI newsletters, data-center trade
  press, local reporters near new campuses, environmental law groups following permits.
- **Communities:** Show HN, r/dataisbeautiful, r/energy, r/datacenter, with the most striking image.

### Search

Ranking first for "data center" isn't realistic: that term belongs to Wikipedia, vendors and
operators. Aim for long-tail searches where this site can be the best answer:

- Campus names ("Stargate Abilene", "Meta Hyperion", "Colossus 2 satellite"), one page each.
- "AI data center map", "data centers in water-stressed areas", "hyperscaler capex vs debt".
- Company pages ("Meta data centers", "CoreWeave debt").

How: server-rendered pages with unique titles and descriptions, schema.org `Place` and `Dataset`
markup (also gets the data into Google Dataset Search), a sitemap, fast pages, Search Console, and
links from news, newsletters and the paper.

## Milestones

| # | Milestone | Done when |
|---|---|---|
| M1 | Sources cleared for public use | Every source on the site is licensed for it; blockers above resolved |
| M2 | Static site on GitHub Pages | Public repo; `engine/export.py` writes static JSON; the `site/` app deploys to Pages from Actions |
| M3 | Automated refresh and change log | Scheduled Actions refresh with checks, snapshots on the `data` branch, a change log, failure issues |
| M4 | Trust pages | Methodology, sources and credits, corrections, terms, privacy, disclaimers |
| M5 | Reasons to return and share | Monthly report, campus and company pages, before/after slider, follow alerts, downloads |
| M6 | Donations | `/support` page with costs, GitHub Sponsors and a card option |
| M7 | Launch and outreach | Search setup, Show HN, outreach list worked, arXiv paper submitted |

Order: M1 and M2 first (nothing goes public without them), then M3 and M4, then M5 and M6, then M7.
M1–M3 together are the automated state: a public site that refreshes, checks and redeploys itself,
and asks for a person only through a GitHub issue.

Task issues: M1 #11 (own Sentinel-2 chips), #12 (public build without uncleared sources);
M2 #13 (public repo), #14 (static JSON export), #15 (`site/` app), #16 (Pages deploy);
M3 #17 (refresh workflow and `data` branch), #18 (checks), #19 (weekly change log), #20 (alerts),
#21 (automated connections), #22 (spike: inputs and cadences, `docs/SPIKE-data-sources.md`).
