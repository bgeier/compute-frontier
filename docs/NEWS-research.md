# Frontier news and independent research

Related: #21, #25. Collection and research are deliberately separate. No LLM API or external secrets are needed for collection.

## Daily collection

After merge, manually run Actions → frontier news → Run workflow (main), then the schedule runs at 00:17, 06:17, 12:17 and 18:17 UTC. GitHub can delay scheduled jobs. The workflow creates a dedicated news branch on first run and only writes there. It does not modify main or the data branch or deploy.

- The registry is in .agents/skills/frontier-research/references/source_registry.json. Initial sources: DCD, Data Center Knowledge, three Google News RSS searches. Feed URLs are seed candidates; live availability and coverage need checking on the first run. Google News links may be redirects; find the publisher's original page during review.
- news:index.json records archive dates, counts and latest source health; news:days/YYYY-MM-DD.json records each newly discovered article's URL, title, publisher, raw publication date, first seen timestamp and SHA-256 of canonical URL. No article bodies or descriptions. Exact URL dedup strips tracking parameters; syndicated stories require agent-level grouping.
- news:runs/*.json retains per-run source outcomes. Partial failures are visible in the job summary; total failure fails the workflow after attempting to archive its health record. The archive grows indefinitely in v1; review storage usage periodically. Do not clear unreviewed material.
- Add company/regulator feeds and GDELT/SEC discovery adapters in follow-up PRs once their coverage and terms are checked. RSS v1 is English-heavy, not comprehensive.

## Sunday review

Schedule a research-capable agent with GitHub read/write and web access for Sunday 08:00 America/New_York. Prompt:

> In bgeier/compute-frontier, read main:.agents/skills/frontier-research/SKILL.md and follow it. Review news branch, corroborate material events, update curated inputs and the review ledger, and open a PR; never merge. Report outages, backlog and unresolved changes. Use connector equivalents if shell is unavailable.

This schedule is external to GitHub Actions and is not activated by this PR. A connector-only agent can read dated files with the GitHub API and apply the same decision rules as prepare_review.py. A shell-capable agent can use a read-only worktree and the supplied scripts. Review decisions persist only when the PR is merged; deferred decisions are revisited. A human merges before Monday 06:00 UTC for inclusion in the normal refresh. Sunday's later news remains pending for the next review.

## Limits

The current engine has no independently sourced status override for Epoch campuses: record verified contradictory developments in the review report and an issue, and defer ledger decisions until supported. Do not add a second marker for an Epoch campus. Implement a reviewed override layer separately. The collector cannot guarantee complete news coverage or independently establish an event's truth. No automated publication from feeds.

## Local checks

From repository root: python3 -m unittest discover -s .agents/skills/frontier-research/scripts -p 'test_*.py' ; python3 .agents/skills/frontier-research/scripts/validate_updates.py. Both are offline and use the standard library.
