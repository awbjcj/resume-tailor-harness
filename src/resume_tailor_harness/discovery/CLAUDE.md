# Discovery pipeline developer reference

### Source priority — upgrade, not drop

When two sources see the same job, the canonical source wins over an aggregator.
The existing `Job` row is **mutated in place** (same id); user progress — status,
`Application`, `ResumeVersion`, `CoverLetter` — is never touched.

| Tier          | Sources                                                                                                                                                                                      |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Canonical** | `greenhouse`, `lever`, `ashby`, `workday`, `tesla`, `google`, `smartrecruiters`, `workable`, `recruitee`, `personio`, `breezy`, `jazzhr`, `bamboohr`, `companies`, `scrape`, `url`, `manual` |
| **Fallback**  | `adzuna`, `remoteok`, `linkedin`                                                                                                                                                             |

Higher-priority sources can replace the text of a `raw` row. Past `raw`, a
tier upgrade changes only URL and source, and needs an incoming URL.

Equal-tier matches usually keep the first copy. `merge.decide` also handles
distinct postings at different URLs on one source, stale company corrections,
and materially richer text from the same source and URL or a matching direct
detail page. `ingest.save_or_upgrade` blocks identity collisions and skips
text refresh for invested jobs. A richer refresh of an uninvested non-raw row
clears stale analysis and returns it to `raw`. See `tests/test_discovery_ingest.py`.

---

## Design notes

- **Discovery + tailor LLM calls run concurrently** via asyncio. Each phase keeps a sync public
  signature and runs `asyncio.run(gather_isolated(...))` internally: load rows → fan out the pure
  async LLM siblings (`aextract_job_criteria`, `ascore_fit`, `ajudge_relevance`, `arun_tailor_review`)
  → apply to the Session + commit on the single event-loop thread (no locks).
  The per-phase `asyncio.Semaphore(Settings.llm_concurrency)` is acquired at
  `llm_runner.acall` leaves so nested tailor fan-out cannot deadlock.
  `llm_limits.py` separately limits provider invocations across the process.
  `retry_kwargs()` disables Agno retries. `AgentRunner` handles transient
  errors and retries invalid structured output with bounded validation feedback.
  An explicit provider error bypasses parse recovery.
  A job whose LLM work fails is skipped (left in its prior status) and retried next run.
- **Industry normalization is scoped.** `_normalize_job_industries` walks only the
  just-extracted batch plus rows with a pending `_industry_candidate` or legacy SIC keys --
  never the whole table.

> ATS/job-board connector internals (detection, ATS readers, companies dispatch, Workday pagination, Tesla/Google portals, pooled HTTP, relevance gates) live in `src/resume_tailor_harness/discovery/connectors/CLAUDE.md`.
