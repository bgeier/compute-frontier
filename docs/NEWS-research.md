# Frontier news and independent research

## Hourly collection

After merge, manually run **Actions → frontier news → Run workflow** on `main`. The job then
is scheduled every hour at :17. GitHub delays and drops scheduled jobs: on a six-hour schedule
it ran only once or twice a day in December 2026, which let GDELT minutes expire from the
retry queue and let the 20-item DCD feed roll over between runs. Hourly scheduling keeps
coverage whole when runs are skipped, and each run then has less to fetch. The first run
creates an orphan `news` branch. Its only outputs are metadata and source health. Collection
requires no API key or LLM and never updates main, the data branch, or Pages.

- The [source registry](../.agents/skills/frontier-research/references/source_registry.json)
  configures GDELT's compressed Web NGrams article indexes (`.toc.json.gz`). The job
  filters headlines for data centers, related terms in several languages, and named
  operators. It keeps publisher URLs, titles, language and GDELT's indexing timestamp
  where available. Indexing time is stored as provenance and the publication field stays
  reserved for publisher dates. The collector downloads only the headline indexes.
- The first run looks back six hours. The newest eligible file is at least 15 minutes old
  so GDELT has time to publish a burst. Empty minutes normally return HTTP 404. Run
  health reports published files, unpublished minutes, total bytes, HTTP errors and the
  retry backlog. A 429 stops further requests to the bulk source for that run. Failed
  or deferred minutes are retried across runs for at most 48 hours. A run attempts up
  to 1,440 minutes (one day) within a bounded time budget and prioritizes recent minutes, so a
  run after a long gap can catch up before minutes expire.
- Google News searches in Chinese (mainland and Taiwan), Portuguese and English follow Chinese operators and their overseas sites. See "China-linked projects" in the evidence standards before using them.
- DCD, Data Center Knowledge, Utility Dive, Canary Media and Google News RSS continue
  alongside GDELT. Utility Dive and Canary Media filter headlines for data centers and
  related power coverage. Verify the publisher behind Google News redirect URLs during
  review. Search independently for coverage gaps and stories whose headline omits the
  relevant topic.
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
See its [Web NGrams documentation](https://blog.gdeltproject.org/using-the-new-web-ngrams-dataset-to-find-relevant-coverage/)
and [terms of use](https://www.gdeltproject.org/about.html). Source articles remain subject
to their publishers' terms. The optional `--gdelt-doc` switch selects the legacy DOC 2.0
query adapter for diagnostics. The main-branch December 11, 2026 run of that adapter was
rate-limited. In a separate one-hour live test, the bulk source supplied eight headline
indexes and 14 keyword matches in 3.1 MB, including leads absent from the RSS archive.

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

The review also covers satellite NO₂ alerts (step 3 of the skill). It drafts a verdict for each new alert in
`engine/data/no2_reviews.json`, and merging the PR approves it: the next refresh then shows the alert on the
public site. Until then the site says "Awaiting review".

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
