# Frontier news and independent research

## Six-hour collection

After merge, manually run **Actions → frontier news → Run workflow** on `main`. The job then
runs at 00:17, 06:17, 12:17 and 18:17 UTC. GitHub can delay scheduled jobs. The first run
creates an orphan `news` branch. Its only outputs are metadata and source health. Collection
requires no API key or LLM and never updates main, the data branch, or Pages.

- The [source registry](../.agents/skills/frontier-research/references/source_registry.json)
  configures GDELT DOC 2.0 ArticleList queries for new sites, starts, setbacks, financing,
  permits, power, contracts, international terminology and named operators including Nscale.
  DOC searches GDELT's monitored multilingual coverage using machine translation. Its
  documentation describes double-quoted phrases and parenthesized OR groups, the rolling
  search window, RSS and JSON formats, and the 250-article maximum. The collector uses JSON
  for direct publisher URLs and for language, source country and the GDELT indexing timestamp
  where available. It does not put indexing time in the publication field.
- Each query starts with a twelve-hour lookback. Later runs also retry unresolved windows,
  with a one-hour overlap when recovering and at most 48 hours of backfill. A capped window
  is split up to two levels in time. Capped or failed windows stay visible in run health with
  the affected UTC times. A gap older than the recovery window is flagged explicitly. A
  decoded, uncapped response describes the query's returned results, with no guarantee that
  GDELT indexed every story. Requests are spaced six seconds or more apart, with a bounded
  budget and one retry for rate limits and transient failures. A long Retry-After or repeated
  429 stops GDELT for that run and lets RSS proceed. Plain text or HTML error bodies, even
  with HTTP 200, fail JSON validation.
- DCD, Data Center Knowledge, Utility Dive and Canary Media run alongside GDELT. The latter
  two filter titles for data centers and related power coverage. Google News RSS is a
  fallback for incomplete GDELT coverage. Its redirect URLs need publisher verification
  during review. SEC and regulator-specific feeds are complementary follow-up work.
- `news:index.json` lists dates, counts, and recent source health. `days/YYYY-MM-DD.json`
  holds titles, URLs, first-seen times and any RSS publication date, with source/query
  provenance. The ID is the SHA-256 of the normalized URL. Matching URLs share a row across
  sources and runs. Publisher aliases, Google News redirects, syndicated copies and variants
  with materially different URLs require review. The archive stores neither article bodies
  nor images. It grows over time and keeps the first discovery date stable.
- `runs/*.json` retains coverage for every run. Read it alongside latest health when checking
  gaps. Partial availability archives the results and reports the gaps. When every source
  fails, the workflow attempts to archive health before failing visibly. A fresh worktree and
  a non-forced push protect the remote archive from overlapping writes.

GDELT discovery data is attributed to [The GDELT Project](https://www.gdeltproject.org/).
See its [DOC 2.0 documentation](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)
and [terms of use](https://www.gdeltproject.org/about.html). Source articles remain subject
to their publishers' terms. A December 11, 2026 live probe from the development environment
returned HTTP 503 with an upstream connection timeout for both JSON and RSS. In the full
collector smoke test, seven GDELT queries failed with HTTP 503 and three reached the run
budget. All four publisher RSS feeds parsed (180 raw entries, 77 topic matches). One
Google fallback parsed 100 entries and two returned HTTP 429. The archive retained 177
unique URLs and the review command emitted all 177. Verify the actual GitHub Actions runner
after merge and check its query/window report before relying on GDELT coverage.

## Sunday review setup

Configure a separate research-capable agent to run **Sunday at 8:00 a.m. America/New_York**,
with public web access and access to `bgeier/compute-frontier` to read branches and open
pull requests. Give it repository contents and PR write access scoped to this repo, plus
permission to create a review branch. A checkout and Python are recommended for the queue,
validator and export. No deployment or merge permissions are needed.

> In bgeier/compute-frontier, read main:.agents/skills/frontier-research/SKILL.md and follow it.
> Pin the news and data snapshots, verify material events at original sources, search for gaps,
> and open a PR for supported changes. Report source health, backlog, and checks. Never merge.

This PR does not activate the external scheduler. First manually dispatch the collector on
main and confirm GitHub Actions can push to `news`. Then dry-run the agent and check that it
can read the queue, run the validator, and open a review PR. Connect its run status or
failure output to the scheduler's notifications. Review and merge eligible research PRs
before the Monday refresh at **06:00 UTC** (1:00 a.m. EST, 2:00 a.m. EDT). The Monday
refresh and deployment consume the reviewed changes through their existing paths. Remaining
Sunday items stay in the queue.

## Epoch research data

`engine/data/epoch_research.json` is keyed by existing `epoch:` campus IDs. Every record has
a stable event `id`, evidence date `date`, review date `as_of`, original `summary`, and
`sources` with titles and URLs. Two types of entry are supported.

- **Status override.** Provide `status` and the `upstream_status` actually observed. Only the
  latest dated independent status applies, and only when the current upstream state still
  matches and there is no newer effective Epoch milestone. The map and dossier show the
  effective status. The dossier retains Epoch's original status and the citation for the
  override. Recheck the override when Epoch updates or identifiers change.
- **Timeline revision.** Leave `status` out. Date the entry to when the schedule revision or
  milestone was reported. Document any forward-looking target as such in the summary. To
  supersede a specific Epoch forecast, provide a `supersedes` list of its Epoch `date` and
  a distinguishing prefix of its existing Epoch status text (`status_prefix`). A matching
  inferred milestone remains visible with a supersession label and cannot become a
  confirmed status or generate a projected-milestone-passed report. Epoch values still
  feed the explicitly Epoch-based power and scaler estimates. Disagreement between a
  delivery target and an operational estimate supplies no replacement numeric estimate.

Overlays use the existing campus ID and preserve the original Epoch cache, source links,
and numeric estimates. For a verified pipeline-to-Epoch match use `epoch_id` on the
pipeline row to retain it as a fallback when that Epoch campus is missing. Review identity
against the current upstream snapshot. Automatic fuzzy matching is intentionally absent.
Marble is a status correction sourced to Core Scientific's May filing, while Barber Lake
is a timeline revision sourced to Cipher's amended schedule. Both report on the existing
campuses. Monarch was absent from the checked Epoch directory, and its separate pipeline
proposal is [PR #72](https://github.com/bgeier/compute-frontier/pull/72).

## Local checks

```sh
python3 -m unittest discover -s .agents/skills/frontier-research/scripts -p 'test_*.py'
python3 .agents/skills/frontier-research/scripts/validate_updates.py
python3 .agents/skills/frontier-research/scripts/collect_news.py --store /path/to/scratch/news
python3 .agents/skills/frontier-research/scripts/prepare_review.py --store /path/to/scratch/news
```

The first two checks are offline. For an end-to-end report check, export from a checkout of
the `data` branch cache and run `engine.checks`, `engine.changes`, and
`engine.post_draft` against its published export as in `.github/workflows/refresh.yml`.
