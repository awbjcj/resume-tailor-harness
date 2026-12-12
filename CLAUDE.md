# Résumé Tailor Harness

Python services power the FastAPI app and CLI. React lives in `web/`.
Read the local `CLAUDE.md` for the area you change, including the
[core guide](src/resume_tailor_harness/CLAUDE.md) for shared infrastructure.
The [code map](docs/code-map.md) links the subsystem guides and entry points.
Use [domain terms](CONTEXT.md) and the [product glossary](GLOSSARY.md) as needed.
Plans, measurements and memory record past decisions. Check current source and tests before relying on them.

## Branching

Follow [AGENTS.md](AGENTS.md#branching). Branch from `dev` and target it by default.
Only `dev` promotions and urgent `hotfix/*` PRs go to `main`, the Railway deployment branch.
No direct or force pushes to `main`. Merge hotfixes back into `dev` immediately.
See [CI and branch protection](.github/CONTRIBUTING.md#ci) and [release instructions](docs/releases.md).

## Local checks

- `uv sync --frozen` installs Python dependencies. `uv run pytest tests` runs the offline suite with up to four workers. For a small selection use `uv run pytest -n 0 tests/api/test_app_health.py`.
- `uv run ruff check src tests evals sdk/python/src` and `uv run pyright --warnings` match Python CI.
- In `web/` use `npm ci`, `npm run lint`, `npm run test:run` and `npm run build`. [Contributing](.github/CONTRIBUTING.md) distinguishes `make verify` from full CI.
- Keep tests offline. Live [quality evals](evals/README.md) require provider credentials and may incur charges.

## Safeguards

- **Tenancy and spend.** Propagate the active `UserContext` through background work. Never cache `get_settings()` across requests. `tenancy/spend.py` owns funding and rechecks admission. Admins bypass individual allowances only. Preserve platform caps and BYOK accounting.
- **Network and storage.** Route user-influenced network access through `security/outbound.py`. Confine downloads with `tenancy/storage.py::artifact_path`. Bound archive extraction by resources as well as paths.
- **Fact-lock.** Trace claims to verified facts in the active profile. Inferred skills only guide emphasis. Preserve `provenance`, `skill-naming`, `numeric-evidence` and the conditional `layout-fit` gate. Their names are reserved. `fact-check` defaults to a hard, unscored gate and may be made advisory. `aggregate` alone constructs verdicts. Any failed gate blocks the round.
- **Skills.** A skilled task uses one approved `SkillRef` with its family and allowed use. Persist its provenance. Models select closed names, never paths. Verify SHA-256 and confinement against `skills-lock.json`. Keep runtime `skills/` independent of editor catalogs under `.agents/` or `.claude/`. If Windows installers replace runtime directories with junctions, see [skill repair](.github/CONTRIBUTING.md#runtime-skills).
- **Tools and approval.** Agent tools read or preview. Recheck evidence outside the loop. Apply proposed changes only through deterministic services with the required approval. Keep credentials, prompts and completions out of operational traces.
- **Job history.** Upgrade canonical sources in place without losing progress. Keep `has_progress` and batch pruning aligned on protected statuses, versions, letters, invested applications and active workspace notes. Opening a bare `ready` application alone does not count. Refuse deletion of invested jobs.
- **Redo.** Append attempts and retain history by default. Render the same run's version when tailoring and rendering together. Optional cleanup requires a usable replacement. Follow the [tracking retention rules](src/resume_tailor_harness/tracking/CLAUDE.md).
