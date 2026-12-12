# Contributing to Résumé Tailor Harness

Thanks for your interest in contributing! This guide covers local setup and the
checks your change must pass.

## Prerequisites

- **Python 3.13** and [`uv`](https://docs.astral.sh/uv/)
- **Node 22** and `npm`

## Setup

```bash
uv run --no-project scripts/bootstrap.py
make setup           # equivalent short alias
make setup-browser   # optional: Playwright Chromium, for browser fixtures and scraping
```

## Running the app

```bash
uv run python scripts/dev.py  # works on Windows, macOS, and Linux
make dev                     # equivalent short alias
```

## Before you open a PR

`make verify` runs Ruff, ESLint, the **API subset** of pytest, Vitest and the
production web build. Use `make test-py` for the full Python suite. Without
Make, run the checks from the repository root after setup.

```bash
uv run ruff check src tests evals sdk/python/src
uv run pyright --warnings
uv run pytest tests
npm --prefix web run lint
npm --prefix web run test:run
npm --prefix web run build
```

Tests use offline fixtures and need no provider keys. Keep live calls out of
the suite. Browser-specific checks may need an installed Chromium. The
[public browser workflow](workflows/public-browser.yml) runs the opt-in fixtures.
`make eval` runs live evaluations and may incur charges.

## Runtime skills

`skills/` contains approved application procedures. Editor skill installers
can replace Windows directories with junctions into `.agents/skills/`, which
escape the configured root. Inspect affected paths before running
`uv run python scripts/repair_skill_junctions.py`. The script replaces those
junctions with independent copies and leaves the targets in place. Keep the
manifest and hash checks enabled and verify with
`uv run pytest -n 0 tests/test_career_skill_registry.py`.

When revising an approved procedure, keep its upstream attribution, family,
allowed uses and visibility. Check examples against the candidate's evidence.
A missing measurement calls for a concrete description of the work. Never
estimate a result. Update `localVersion` and `computedHash` in `skills-lock.json`
using SHA-256 of the UTF-8 text with LF line endings. Set `reviewedRef` to the
commit containing the reviewed skill file and verify that the file at that
revision reproduces the hash. Keep that commit in the branch history.

## Ground rules

- **Fact-lock is sacred.** Every bullet a tailored resume produces must trace to a
  fact in the profile. Do not add code paths that let agents invent experience,
  and do not weaken the `fact-check` review gate.
- Match the surrounding code's style, naming, and structure.
- Keep commits focused; write a clear commit message.

## CI

[Main CI](workflows/ci-main.yml) runs on pushes and PRs to `main`. Its
[shared workflow](workflows/_reusable-ci.yml) runs the full Python and web
checks above, Railway infrastructure tests, and blocking dependency audits.
Pyright warnings fail CI. The audits use the committed locks and fail on
Python findings or high/critical npm findings. To check the Railway definition
locally, run `npm --prefix .railway ci --ignore-scripts` and `npm --prefix .railway test`.

Matching PRs also exercise [context recovery](workflows/context-regressions.yml)
on `dev`, [public browser fixtures](workflows/public-browser.yml) on `main`,
and [release tooling](workflows/release-checks.yml) on both branches.

## Branch protection

Follow [the branch rules](../AGENTS.md#branching). Dependabot also targets
`dev`. The [PR source check](workflows/require-dev-base.yml) checks the head
branch name on PRs into `main`. Review the actual source repository as well.

A rebase merge can give the promoted commits new hashes. After a push to
`main`, [the sync job](workflows/sync-dev-with-main.yml) joins the histories
only if both trees already match, then pushes a normal fast-forward to `dev`.
If the trees differ, reconcile them manually. In particular, merge urgent
hotfixes back into `dev` immediately. Never force the branches into sync.
