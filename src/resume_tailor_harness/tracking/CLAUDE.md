# Tracking / board developer reference

### Application continuation

`services/application_continuation.py` owns the read-only Application next step
used by Job detail, dashboard queues, and run results. Job processing status is
still a high-water mark. Application progression, submission timestamps, and
submitted events take precedence, even after a manual status reset. Exact resume
selection wins over newer alternatives; failed checks lead to review, and a
missing/confined-invalid PDF leads to render rather than Apply. Material eligibility
is shared with Application preparation. Selection/render/status changes invalidate
dashboard readiness as well as Job detail.

### Archive, delete, prune and redo

`Job.archived_at` (orthogonal to `status`) soft-hides a job; every view filters
`archived_at IS NULL` — including the dedupe lookup (`find_existing`), so an archived
(trash-binned) duplicate never blocks re-ingesting the same job as a fresh active row.
Restoring a previous copy preserves its application history. Inline observations
with that source identity follow the newest active job, so a restore cannot
redirect updates away from its replacement.
`has_progress(session, job_id)` — status in
{approved, tailored, rendered} OR any ResumeVersion/CoverLetter OR an
Application carrying real investment OR an active WorkspaceNote — is
the single gate for irreversible paths. `delete_job` refuses jobs with progress and
cascades incidental children in FK-safe order otherwise.

**An `Application` alone is not progress (ADR-0013.)** It counts when
`status != "ready"`, a submission timestamp survives a status reset, notes
are non-blank, it owns an event or notification, or a resume/cover-letter
pointer is set. `upsert_application` writes a row
unconditionally, so bare existence meant merely opening the Tracking tab
locked the job forever. The predicate is one shared SQLAlchemy expression,
`_application_investment_clause`, used verbatim by both `has_progress` and
`progressed_job_ids` — they are the same rule expressed twice, and a
divergence would let the batched path delete what the single path refuses.
Add any future `Application` child table there and both call sites update at
once. `prune_run` (config:
`config/prune.yaml`) archives rejected/low-fit/stale zero-progress jobs, reports
primary reason counts, then hard-deletes archived zero-progress jobs older than
`retention_days`. Surfaced via the web Triage page and
`resume-tailor-harness prune [--dry-run]`.

### Artifact deletion — orphan, never cascade

`delete_artifact_rows` (unguarded, mirroring `delete_job_row`) removes resume
versions and cover letters; `services/board.py`'s `delete_resume_versions` /
`delete_cover_letters` apply the gate above it. Four rules:

- **Never cascades.** A revision descended from a deleted version and a cover
  letter drafted from one are independent artifacts, so `CoverLetter.resume_version_id`,
  `ResumeVersion.parent_version_id`, `CoverLetter.parent_id`, and both
  `Application` pointers are set to `NULL` rather than followed. Nothing does
  this for us: the schema declares these as foreign keys but SQLite here runs
  **without `PRAGMA foreign_keys`**, so a dangling id would simply persist.
- **Refuses the applied artifact**, and `deselect_resume_version` /
  `deselect_cover_letter` (`DELETE /api/jobs/{id}/select-resume`,
  `.../select-cover-letter`) are the way past that gate. The guard is only safe
  because it is escapable.
- **All-or-nothing per request.** One unknown or in-use id fails the whole batch
  (`ArtifactDeleteResult.missing_ids` / `blocked_ids` → 404 / 409
  `ARTIFACT_IN_USE`); a partial delete would leave the caller unable to say what
  survived. `api/artifacts.py::raise_for_delete_result` is the one HTTP mapping.
- **Unlinks the PDF** through `tenancy/storage.py::delete_artifact_pdf`, the
  ADR-0008 chokepoint. Every unresolvable-path branch returns `False` instead of
  raising — aborting the row delete because a stored path is unusable (e.g.
  restored from an imported archive) would strand the row permanently.
  A PDF shared with a retained row stays on disk. `export_job_artifacts` owns
  `.content.json` sidecars and `manifest.json`. Manual workspace deletion and
  Redo cleanup refresh the job export and remove the deleted versions' sidecars.

Deleting every artifact does **not** make a job deletable — `has_progress` also
reads status, which is a high-water mark. Pinned by
`test_deleting_every_version_does_not_make_a_progressed_job_deletable`.

### Redo and resume retention

`services/redo.py` re-runs any stage (`pull`/`extract`/`tailor`/`render`) over
explicitly chosen jobs at any status. The automatic paths are deliberately
one-way for user-invested rows: `save_or_upgrade()` freezes a materially richer
`jd_text` replacement when `has_progress()` is true, and `reprocess()` skips the
same rows. For an unprogressed extracted/shortlisted row, accepting richer
source text clears its stale criteria and scoring and returns it to `raw`, so
the next discovery pass does not show metadata derived from the truncated copy.
Redo lets users explicitly rerun stages for progressed rows.

`tracking/stages.py::advance` keeps `JobStatus` at its high-water mark. A
rendered job stays rendered through a re-pull, extraction and tailoring. The
rejection gates rank below `raw`, so Redo can update fit scores while preserving
progress.

Tailor appends a new `attempt` and records `tailor_model`. When Redo also
includes Render, it renders the final round from this attempt. Render alone
uses the application's selection or falls back to the latest version.
A failed stage skips the remaining requested stages for that job. Other jobs
in the batch can continue.

Keeping prior versions is the default. `removePreviousVersions` requires Tailor
and captures eligible versions at launch. Cleanup rechecks that they are
generated versions with no application selection or links from revisions or
cover letters. It runs per job after the last requested stage succeeds and the
replacement passes fact-lock. Earlier PDFs require a replacement PDF before
removal. The run records the new version ID and IDs removed, and the application
keeps its exact selection. Cleanup holds the same workspace write lock as
selection and deletion. Run admission prevents overlapping Redo runs for the
same job and reserves cleanup candidates against in-flight revisions.

`ApplicationStatus` follows a progression (`ready < submitted < interview < offer`) that
advances forward only, plus a terminal set (`{rejected, closed}`) reachable
from *any* progression state including `offer`. A flat high-water mark would
block `interview -> rejected`, the most common transition in a job hunt, and
`offer -> rejected`, which is a rescinded offer. The rule lives in
`tracking/status_rules.py`; see ADR-0012. Do not add ordering comparisons
against `ApplicationStatus` members — the ordering lives in `PROGRESSION` and
nowhere else.

`repository.next_resume_attempt` owns attempt selection for internal and external
authors; `latest_resume_version_id` selects the re-render fallback when there is
no Application selection. Both query scalar maxima rather than loading historical
resume/critique JSON. They respect the caller's session and transaction; selecting
an attempt number alone does not reserve it. Internal and external authors
allocate the number and commit the attempt under the workspace write lock.

`StageScope(job_ids, any_status, never_regress)` is how the funnel stages in
`discovery/pipeline.py` run over explicit ids. `StageScope()` reproduces the
automatic funnel exactly — that default is the regression guard.

Re-pull deliberately bypasses `find_existing`/`decide`/`_apply` and refreshes
the row in place; a `dedup_key` that would collide with a sibling keeps the old
identity and takes only the text.

Per-job stage failures are durable: `services/errors.py::record_job_failure`
writes an `ErrorRecord` with `kind="job"` keyed `job:{id}:{stage}` (so repeats
coalesce into `count`), and `resolve_job_failures` closes it when that stage
later succeeds. `gather_isolated` no longer discards the exception — the cause
reaches the run result, the log, and the dashboard.

---

## Board query and bulk-action design notes

- **Boards page in SQL.** `tracking.board_query` selects only the returned page,
  and row projection happens afterward. `PipelineItem` ships a bounded
  `jdPreview`; the full `jd_text` is available only from `JobDetail`. Two costs
  the page read must not re-incur: `jd_text` stays `defer()`-ed on shortlist and
  triage (only `PipelineRow` reads it — pinned by
  `test_shortlist_and_triage_rows_never_touch_jd_text`), and the `companySize`/
  `skills` token-to-raw-value scans are derived once per request via
  `derive_filter_values` and passed to both `board_page` and
  `board_facet_counts`.
- **`dedup_key` is not unique — location guard.** `compute_dedup_key` stays
  `normalize(company)|normalize_title(title)`; `find_existing` additionally requires
  `locations_compatible` (blank = wildcard, else city-token subset) on its identical-JD,
  dedup_key, and keyless-fingerprint branches (URL match exempt). Multi-location
  same-title requisitions are sibling rows sharing a dedup_key. See
  `docs/adr/0001-dedup-key-plus-location-guard.md`.
- **Board bulk actions are transactional.** `bulk_apply` uses one batched load plus the
  `progressed_job_ids` gate, then one commit. `delete_job_row` is the unguarded cascade shared
  with guarded `delete_job` and prune.
- **Saved board views are workspace preferences, not copied filters.**
  `SavedBoardView` is unique by `(board, name)` and stores the canonical board URL
  query string produced by the web filter serializer. Applying a view feeds that
  string back through the same parser. Rows persist until explicitly deleted or
  the workspace is reset.
- **Run completions are the durable terminal ledger.** `RunCompletion` has one
  immutable outcome row per run id (`succeeded`, `failed`, or `cancelled`); only
  `read_at` changes after insertion. History is queried newest first and retained
  for the life of the workspace. It is intentionally separate from transient SSE
  state and from Gmail `Notification` rows.

---

## Application timeline and analytics

`ApplicationEvent` is the canonical employer-side history. Event kinds advance
`Application.status` through `tracking/status_rules.py`; manual overrides may
move the status independently, but deleting an event never rewinds it. All
event mutations go through `services/application_events.py`, which owns kind,
sequence, timezone, compensation, and ownership validation.

`timeline_pivot.py` is the single batched source for the `/applications` grid
and both CSV exports. The display caps technical-round columns at six and shows
overflow as `+N`; the wide export is deliberately uncapped. The long export
projects the same complete ordered event rows—never issue a second unrelated
event query for it.

`funnel.py` excludes custom, deadline, and terminal marker events from flow and
cycle-time math. Cycle times use fractional days and medians. Each result keeps
its sample size; the web chart theme always shows counts and `n=`, mutes rates
below 10, and suppresses percentages below 3.

Calendar downloads are finite, purpose-bound files rather than subscribable
feeds. The production app runs an immediate reminder pass and then one pass per
hour; the in-memory/test app never starts that background loop.
