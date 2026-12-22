# Security boundary developer reference

### Public network trust boundary (ADR-0008)

Custom mailbox sockets use `security/mail_transport.py`: reuse
`outbound.resolve_public_url`'s public-address validation, connect to the
validated IP, and verify TLS with the original server hostname. IMAP/SMTP
never authenticate before TLS; IMAP literals are size-limited. Microsoft Graph
mailbox continuations are limited to the fixed Graph origin and inbox delta
path, with redirects disabled so bearer tokens cannot follow another origin.

The historical threat model and review live in
`docs/resume-tailor-harness-threat-model.md` and
`docs/security_best_practices_report.md`. ADR-0008 defines the controls for
user-influenced fetches, downloads, rendering and archive imports.

- **One egress gateway for user-influenced URLs.** `security/outbound.py`'s
  `fetch_public_text`/`fetch_public_bytes`/`resolve_public_url` is the only place
  allowed to make an HTTP(S) request to a URL a user supplied. It rejects non-`http(s)` schemes,
  embedded credentials, and any resolved address that is not globally routable
  (`ip_address(...).is_global`), then **pins the connection to the address it
  validated** while preserving the original `Host`/SNI — so a second,
  attacker-controlled DNS answer after the check (rebinding) can't steer the
  real request at a private address. Every redirect hop is revalidated the
  same way (`follow_redirects=False`, manual hop loop, capped at 5), and the
  response is capped by declared and actual byte count with a content-type
  allowlist (`text/*`, `application/xhtml+xml`). `profile/intake.py`,
  `discovery/url_ingest/fetch.py::fetch_static`, and
  `discovery/connectors/detect.py::_get_html` all call through it instead of a
  bare `httpx.get`; `services/sources.py` re-exports its resolver rather than
  keeping its own copy. A bare `httpx.get`/`.get(follow_redirects=True)` on a
  user-supplied URL anywhere in the codebase is a regression.
- **The public scraper's browser worker is parent-brokered and read-only.**
  `security/browser_gateway.py::BrowserGateway` applies robots decisions,
  cross-worker host leases, pacing, request/byte limits, redirect revalidation,
  throttling, and a closed method policy before each request delegates to
  `outbound.fetch_public_bytes`. The Playwright child in
  `discovery/scraper/browser_worker.py` routes requests over bounded IPC, blocks
  service workers and WebSockets, and uses a deny proxy for anything that misses
  interception. It supports GET/HEAD and narrowly classified JSON job-search
  POSTs only. Never add direct browser egress, a no-sandbox fallback, generated
  actions/code, form submission, or a new method exception outside the gateway.
- **Tenant-confined artifact and render paths.** `tenancy/storage.py::artifact_path`
  is the only way a download route may turn a stored `pdf_path` into a
  `FileResponse` target. In multi-user mode (a tenancy context is active) it
  resolves the path beneath the tenant's own `output/` directory and raises
  `TenantPathError` for anything that resolves outside it — including an
  absolute path or `..` restored from an **imported** workspace archive, which
  is the actual attack: a tenant controls their own exported/re-imported
  `resume_versions`/`cover_letters` rows, so a sink that trusts stored paths
  verbatim lets an import plant a path pointing at another tenant's (or the
  host's) files. `api/routers/account.py::_validate_workspace_stage` normalizes
  every `pdf_path` in an imported database to a tenant-relative `output/...`
  value _before_ the atomic swap and refuses the import outright
  (`INVALID_ARCHIVE`) if a row can't be normalized; `resumes.py` and
  `cover_letters.py`'s download handlers resolve through `artifact_path` and
  treat `TenantPathError` as "not found," never as a 500. `render/service.py`
  and `cover_letter/render.py` write new artifacts under the active tenant's
  `context.paths.output_dir` rather than `RenderConfig.output_dir`, and
  `render/templates.py::template_path_for` refuses a legacy `template_path` in
  multi-user mode (`TemplateNotFoundError`) except the one literal legacy
  value that maps to the bundled `classic` template — a persisted or imported
  custom path can no longer select an arbitrary file. Local single-user mode
  (no tenancy context) keeps the historical explicit-path behavior for all of
  the above unchanged.
- **Callback and cookie decisions read configuration, never forwarded
  headers.** `api/public_url.py::public_url` builds the Google sign-in and
  Gmail OAuth redirect URIs from `Settings.app_base_url` when set, never from
  `X-Forwarded-Host`/`-Proto` — those are attacker-controlled unless a proxy
  strips them, and Railway's default Uvicorn setup does not declare a trusted
  proxy policy. `Settings.secure_cookies` forces the session cookie's `Secure`
  flag independent of `request.url.scheme` (also proxy-dependent);
  `Settings.allowed_hosts` wires `TrustedHostMiddleware`; `Settings.disable_api_docs`
  hides `/docs`, `/redoc`, and `/openapi.json`. In hosted mode the container
  entrypoint (`container_runtime.py`) forces secure cookies and disables API
  docs by default. Secure cookies require an HTTPS `APP_BASE_URL` at startup.
  Set `ALLOWED_HOSTS` in production (see `docs/deploy-railway.md`). The local
  container defaults both flags to false.
- **Archive extraction is resource-bounded, not just path-validated.**
  `services/backup.py::_extract_validated` streams `tarfile` members instead of
  materializing `getmembers()`, and rejects an archive during the scan (before
  `extractall`) once it exceeds `max_members` (10,000), any single member's
  size (512 MB), total expanded bytes (2 GB), or a >200:1 compression ratio
  against the compressed file's own size. `services/settings_bundle.py`'s
  bundle extractor now delegates to the same function with its own tighter
  bundle-sized limits instead of duplicating the size/member checks — one
  compression-bomb policy, two configured budgets.

---

## Recheck the scope of historical findings

Check the relevant routes and storage code before relying on a finding from
the reports above. For example, `api/routers/application_accounts.py::_guard`
checks Origin for cookie-authenticated mutations. This route-specific check
does not establish application-wide CSRF protection. When changing sensitive
paths, also verify process isolation for parsing, rendering and transcription,
provider-key storage in `secrets.env`, and security audit-event coverage.
