# Contributing to Compute Frontier

Thanks for helping. The most useful contributions are better sources: a filing, permit, utility
document or credible report that confirms, corrects or adds to what a campus dossier says.

## Corrections and new sites

Open an issue with the site, what is wrong or missing, and a link to the source. Please link pages
that are publicly readable. We cite only pages we have read, so a claim without a link can't go in.

## Ground rules for changes

1. **Every claim has a source.** Hand-kept data (`engine/data/planned.json`,
   `engine/data/reported_users.json`, `engine/data/power_source.json`) lists the pages each entry comes from. Unconfirmed claims say
   "reported", and disputed ones are flagged.
2. **Only data we may republish goes on the public site.** Check the source's license or terms before
   adding it, and gate anything that isn't cleared behind `PUBLIC` (see `engine/export.py`).
3. **No secrets or personal data.** Never commit `.env`, `.devcontainer/.env`, keys or tokens.
4. **Small, focused PRs.** One feature, fix or source per PR.

## Dev setup

Everything runs in the dev container. See [.devcontainer/README.md](.devcontainer/README.md) and
the "Run it locally" section of the [README](README.md). Don't run `uv sync` or `npm install` on the
host.

Before opening a PR, check these locally. The `pr checks` workflow runs the same checks on every
pull request (the `QA gate` check), except the export checks, which need the data cache:

- The research tests and validator pass:
  `python3 -m unittest discover -s .agents/skills/frontier-research/scripts -p 'test_*.py'` and
  `python3 .agents/skills/frontier-research/scripts/validate_updates.py`.
- The engine compiles and imports: `uv run python -m compileall -q engine scripts .github/scripts` and
  `uv run python -c "import engine.server"`.
- The site type-checks and builds: `cd site && npm run build`.
- An export still passes the checks against the last one:
  `python -m engine.checks --new <new export> --old <old export>`.

The maintainer can make the `QA gate` check block merging by requiring it on `main` under
Settings → Rules.
