# Public job pages and boards

Paste a public job link in the importer. To add a careers page you want to check
again later, choose browser extraction when you add a source. Links from
supported hiring platforms use the reader for that platform. Once the app
checks a single posting, it imports it. If the link points to a list of jobs,
the app shows up to three for you to check first.

Read the descriptions and check the location, pay range, and work arrangement.
Blank means the app could not fill in the field. Pay stays in the currency and
pay period shown on the website. You can see the original pay text and other
source details next to the preview and on saved jobs. If the page gives
conflicting information, decide what to keep before saving.

A correction changes one job and stays in place when you get jobs again. You
can mark a field as unknown. If you remove your correction, the app shows what
it read from the page again.

An import rule tells the app what to read next time. Pick text from the captured
page, or enter a CSS selector if you know one. Check changed rules before
approving them. Approval saves the source and selected sample jobs together.
If someone changed the draft or correction while you were editing, open the
latest version before trying again.

Sources bind to the normalized full URL, preserving meaningful query parameters
and fragments. Several boards on one host can have separate configurations.
You can get jobs again, refresh saved results, edit and preview the source,
turn it on or off, or restore older rules. If the page layout changes, ask the
app to learn the page again. It saves a draft for you to check and keeps the
approved rules in use. Jobs affected by layout problems stay available for review.

## Supported acquisition and limits

With `PUBLIC_BROWSER_ENABLED=false`, public source preview and re-pulls use
HTTP for static inline cards, linked details and hyperlink pagination. Set
`BROWSER_ENABLED=false` too to disable legacy browser connectors. LinkedIn
sources then use bounded public HTTP search/detail acquisition, subject to site
access and robots rules. JavaScript-only controls report capability unavailable
and preserve partial results. See [browser-free scraping research and live
coverage](browser-free-job-scraping.md) for verified sources and limitations.

The renderer handles linked details, inline cards, detail panels, next or
numbered pagination, load-more controls, and bounded scrolling through declared
browser actions. It does not execute generated code. It supports public GET/HEAD
requests and narrowly classified JSON job-search POST requests. Login,
challenges, application submission, GraphQL, and unclassified write requests
are unsupported. Some public sites require manual import.

Defaults are 10 listing pages, 50 details, and 300 seconds per run. User
controls are capped at 50 pages, 200 details, and 900 seconds. Network requests
and response bytes have independent budgets. Shared installations allow two
browser workers. Page acquisition for a host runs one at a time, followed by at
least three seconds plus jitter, or a longer robots delay. Resource requests
within that acquisition share its lease. Robots failures stop acquisition;
404/410 allow it. Rate limits use bounded retries and Retry-After. Cancellation
and exhausted budgets terminate the child browser and preserve partial results.

The workspace caches detail snapshots and extractions for 24 hours. Expired
static pages with validators use conditional requests. Dynamic pages render again
because an unchanged HTML shell does not prove unchanged jobs. An explicit
refresh bypasses cached detail extraction. Incomplete pulls never close or delete
existing jobs. Existing application progress remains intact.

## Local and hosted runtime

Install the locked dependencies and Chromium with `uv sync --frozen` and
`uv run playwright install chromium` (Linux also needs Playwright's system
dependencies). `PUBLIC_BROWSER_ENABLED=true` enables the isolated importer;
`BROWSER_ENABLED` separately controls legacy browser connectors.

The Docker image installs Chromium. Run the application as its existing
unprivileged runtime user. Chromium's sandbox remains enabled. Hosts that cannot
provide it must report browser capability unavailable. The app has no no-sandbox
fallback. Docker requires user-namespace system calls permitted by the supplied
`deploy/playwright-seccomp.json`, derived from the official Playwright 1.62.0
[Docker profile](https://github.com/microsoft/playwright/blob/v1.62.0/utils/docker/seccomp_profile.json).
See also the [Playwright container instructions](https://playwright.dev/docs/docker).

The controlled capability probe runs without outbound network access:

```powershell
docker run --rm --network none --init --security-opt seccomp=deploy/playwright-seccomp.json --user resume-tailor-harness --mount "type=bind,source=$PWD/scripts,target=/checks,readonly" --entrypoint python resume-agent-non-ats:test /checks/check_public_browser.py
```

Verify sandbox and proxy-only acquisition on the actual deployment host before
enabling public browser use. A local Docker probe does not verify a Railway
deployment. The parent performs DNS-pinned public requests. The child routes
responses through that gateway, blocks service workers and WebSockets, and uses
a denying proxy for unhandled traffic. Browser fixtures cover private subresource
blocking, delayed rendering, cancellation, and process cleanup.

## Persistence and verification

Drafts, immutable source revisions, snapshots, observations, and overrides are
workspace database records. They survive restarts and full workspace backups.
Settings bundles export portable URL, rule, and limit definitions without
observations or job corrections. Unverified candidates are not re-exported.
Imported settings and legacy recipes remain disabled and unverified until
reviewed. Resetting the Sources settings section removes scrape configurations,
drafts, and caches while preserving evidence and corrections attached to existing
jobs. Account or workspace reset clears all associated scraping state. Snapshots
remain until reset. The 24-hour cache lifetime controls freshness, not automatic
deletion of evidence.

Run the ordinary backend and frontend suites plus
`RUN_PUBLIC_BROWSER_TESTS=1` with `tests/scraper/test_browser_worker.py` and
`tests/scraper/test_public_flow.py`. `web/e2e/public-scrape.spec.ts` verifies the
review at mobile and desktop widths. These controlled fixtures do not measure
accuracy on arbitrary live sites or live LLM providers.
