---
name: pr-review
description: Run the review loop on a commit before it's proposed. Dispatches a fresh code-reviewer subagent on the diff from main, fixes high and medium findings, re-reviews up to 2 rounds, then opens the PR. Use whenever work is ready to propose as a PR, including the Sunday news review's research PR.
---

# PR review

Every PR goes through this loop: code, docs, workflows, and the research PRs the Sunday news review opens (`.agents/skills/frontier-research/SKILL.md`). The work must be committed first, because the reviewer reads the commit diff. Named `pr-review` so it doesn't replace the built-in `/code-review`.

The `pr checks` workflow (`.github/workflows/pr-checks.yml`) runs the mechanical checks on every PR. This loop is the part a machine can't do: whether the change is right, and for research, whether each claim is backed by the source it cites.

## The loop

Run at most 2 reviews. Use a new `code-reviewer` subagent each round, so nothing from the previous round biases it. If your session can't start the `code-reviewer` agent type, start a general-purpose subagent instead, give it the whole of `.claude/agents/code-reviewer.md` as its instructions, and tell it to stay read-only.

1. Run `git fetch origin main`, then get the base with `git merge-base origin/main HEAD`.
2. Dispatch the reviewer with:
   - the base and the commit under review, so it can run `git diff <base>..HEAD`
   - what the change is meant to do, from the issue or the user's request, not your opinion of how it went. For a research PR, the news items and the campus and field each change is for.
   - in a stacked PR, the parent branch: the whole diff from `main` is context, and only `<parent>..HEAD` is in scope
   - from round 2 on, earlier findings and how each was resolved, so it can check the fixes
3. Check each finding against the code or the source. Reviewers can be wrong. You may decline a medium or low finding with a concrete reason, which goes in the PR. Only the user can decline a high finding, so ask them. In an unattended run, such as the Sunday review, nobody can answer: leave the high finding open and say so in the PR.
4. Act on what's left after declines:
   - **No high or medium findings:** stop here, because low findings never need a re-review. The result is `clean`, or `clean except declined` if a medium or high was declined.
   - **Any high or medium finding:** fix them all, add tests where the fix is code, run the checks in `CLAUDE.md` (the same ones `pr checks` runs), and commit. Run another round if fewer than 2 are done.
5. Low findings can be fixed or left. Either way they don't trigger a re-review, and they go in the PR.

If round 2 still finds high or medium issues, stop. Don't call it clean. Fix what you can, list the rest as open directly under "What and why", use `Result: open`, say any fixes after round 2 were not reviewed, and tell the user.

Without a local checkout (a connector-only run), give the reviewer the PR branch's diff against `main` from the GitHub API instead of a local diff. If you can't get the diff at all, or can't start a separate subagent, don't claim a review: write `Review: not run (<reason>)` in the PR and the run report. A self-review is not a review round.

If a reviewed PR changes later in a way that affects behavior or data, run the loop again and update its Review section.

## Opening the PR

Don't merge. The user does that. Never force-push, even with `--force-with-lease`, without the user's OK.

Push the branch, then open the PR against `main` (or the parent branch) with `gh pr create --body-file <file>` or the GitHub API, writing the body to a temporary file outside the repo. PR text is public, so follow `CONTRIBUTING.md`: no secrets or personal data, and describe what was tested without quoting session transcripts.

Fill in `.github/PULL_REQUEST_TEMPLATE.md`, then add this section at the end, before the attribution line from the session if there is one:

```markdown
## Review
Rounds: 2 of 2. Result: clean.
- [low] path/to/file:12: the finding, and whether it was fixed or left
- Declined: the finding, and why
```

After opening it, look at the PR's `QA gate` check. If it fails, fix the cause and push; never skip, weaken or delete a check to get a pass. Report the check's result with the PR link.
