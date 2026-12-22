# Résumé Tailor Harness

Before non-trivial changes, read [CLAUDE.md](CLAUDE.md) for project safeguards
and commands. Read the relevant subsystem guide when working in that area.

## Branching

- Create every branch from `dev` and target `dev` for ordinary PRs, including
  dependency updates. Only `main` deploys to Railway.
- Promote `dev` to `main` by PR only. The sole exception is an urgent
  `hotfix/*` PR into `main`. Merge the hotfix back into `dev` immediately.
- Never push or force-push to `main`. Required checks are `ci / python-quality`,
  `ci / web-quality`, `ci / security-audit` and `require-dev-base`.

See [Contributing](.github/CONTRIBUTING.md#branch-protection) for CI and history synchronization.
