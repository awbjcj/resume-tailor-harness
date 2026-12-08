"""Run launch endpoints + GET run. Each launch returns 202 with the run record.

Every launch goes through the shared seam in ``api/runs/launch.py``: ``launch``
submits and maps the launch-time errors, and ``session_work`` owns the one
threading invariant — the worker opens its OWN session bound to the app engine,
never the request session (not safe to share across threads) — so
`create_app(db_url=...)` and in-memory test databases are honored.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile
from sse_starlette.sse import EventSourceResponse

from resume_tailor_harness.api.deps import (
    get_data_dir,
    get_engine,
    get_run_manager,
    get_sse_user_context,
)
from resume_tailor_harness.api.errors import ApiException
from resume_tailor_harness.api.mappers import to_page
from resume_tailor_harness.api.runs import gmail_approval
from resume_tailor_harness.api.runs.launch import launch, session_work
from resume_tailor_harness.api.runs.manager import RunManager
from resume_tailor_harness.api.runs.sse import record_to_run, run_events
from resume_tailor_harness.api.runs.stream_sse import stream_events
from resume_tailor_harness.api.runs.agui import agui_stream
from resume_tailor_harness.api.schemas.base import Page
from resume_tailor_harness.api.schemas.gmail import (
    GmailReadApprovalChoice,
    GmailReadApprovalOut,
    GmailReadDecision,
    GmailSyncIn,
)
from resume_tailor_harness.api.schemas.jobs import ReviseRequest
from resume_tailor_harness.api.schemas.runs import (
    AckRunsIn,
    AckRunsOut,
    AddJobUrlParams,
    CoverLetterParams,
    DiscoverParams,
    PullParams,
    RedoParams,
    RedoResultOut,
    RefreshParams,
    ReprocessParams,
    RunOut,
    StageOutcomeOut,
    TailorParams,
)
from resume_tailor_harness.api.uploads import UploadTooLargeError, read_upload
from resume_tailor_harness.config import get_settings
from resume_tailor_harness.db import get_session
from resume_tailor_harness.services.cover_letter_revision import (
    revise_cover_letter_version,
)
from resume_tailor_harness.services.cover_letters import (
    resolve_cover_letter_targets,
    write_cover_letters,
)
from resume_tailor_harness.services.discovery import (
    add_job_from_url,
    discover_jobs,
    pull_jobs,
    refresh_jobs,
    reprocess_jobs,
    scrape_linkedin_jobs,
)
from resume_tailor_harness.services.errors import record_source_failures
from resume_tailor_harness.services.pagination import paginate
from resume_tailor_harness.services.redo import StageOutcome, redo_jobs
from resume_tailor_harness.services.redo_versions import snapshot_previous_versions
from resume_tailor_harness.services.revision import revise_resume_version
from resume_tailor_harness.services.tailoring import (
    DEFAULT_REVIEW,
    DEFAULT_REVIEW_DEEP,
    resolve_targets as resolve_tailor_targets,
    tailor,
)
from resume_tailor_harness.tenancy.context import current_context
from resume_tailor_harness.tracking.repository import (
    get_cover_letter,
    get_resume_version,
)

router = APIRouter()
link_router = APIRouter()


def _engine(request: Request):
    return get_engine(request)


def _owned_record(mgr: RunManager, run_id: str):
    record = mgr.get(run_id)
    context = current_context()
    if record is None or (context is not None and record.user_id != context.user_id):
        raise ApiException(404, "NOT_FOUND", f"Run {run_id} not found")
    return record


@router.post(
    "/resume-versions/{version_id}/revise", response_model=RunOut, status_code=202
)
def launch_resume_revise(
    version_id: int,
    body: ReviseRequest,
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)
    with get_session(engine) as session:
        parent = get_resume_version(session, version_id)
        if parent is None:
            raise ApiException(
                404, "NOT_FOUND", f"Resume version #{version_id} not found"
            )
        job_id = parent.job_id

    def do_revise(session, reporter):
        reporter.begin(1, f"Revising resume version #{version_id}")
        child = revise_resume_version(
            session, version_id, body.instruction, re_review=body.re_review
        )
        reporter.step(1)
        return {
            "versionId": child.id if child else None,
            "jobId": child.job_id if child else job_id,
        }

    meta = {
        "versionId": version_id,
        "jobId": job_id,
        "instruction": body.instruction,
        "reReview": body.re_review,
    }
    return launch(
        mgr,
        "revise",
        session_work(engine, do_revise),
        singleton_key=f"revise:{version_id}",
        singleton_conflict="raise",
        meta=meta,
        busy_message="Work is already in progress for this resume version",
    )


@router.post(
    "/cover-letters/{cover_letter_id}/revise", response_model=RunOut, status_code=202
)
def launch_cover_letter_revise(
    cover_letter_id: int,
    body: ReviseRequest,
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)
    with get_session(engine) as session:
        parent = get_cover_letter(session, cover_letter_id)
        if parent is None:
            raise ApiException(
                404, "NOT_FOUND", f"Cover letter #{cover_letter_id} not found"
            )
        job_id = parent.job_id

    def do_revise(session, reporter):
        reporter.begin(1, f"Revising cover letter #{cover_letter_id}")
        child = revise_cover_letter_version(session, cover_letter_id, body.instruction)
        reporter.step(1)
        return {
            "coverLetterId": child.id if child else None,
            "jobId": child.job_id if child else job_id,
        }

    meta = {
        "coverLetterId": cover_letter_id,
        "jobId": job_id,
        "instruction": body.instruction,
    }
    return launch(
        mgr,
        "coverLetterRevise",
        session_work(engine, do_revise),
        singleton_key=f"cover-letter-revise:{cover_letter_id}",
        singleton_conflict="raise",
        meta=meta,
        busy_message="A revision is already running for this item",
    )


@router.post("/jobs/import-urls", response_model=RunOut, status_code=202)
def launch_import_urls(
    file: UploadFile,
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    try:
        raw = read_upload(file, max_bytes=2 * 1024 * 1024).decode("utf-8")
    except UploadTooLargeError as exc:
        raise ApiException(413, "UPLOAD_TOO_LARGE", str(exc)) from exc
    except UnicodeDecodeError as exc:
        raise ApiException(400, "INVALID_FILE", "URL list must be UTF-8") from exc
    lines = [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not lines:
        raise ApiException(400, "NO_URLS", "The file contains no URL entries")
    if len(lines) > 10_000:
        raise ApiException(400, "TOO_MANY_URLS", "URL list exceeds 10,000 lines")
    valid_urls = [line for line in lines if line.startswith(("http://", "https://"))]
    invalid_lines = [line for line in lines if line not in valid_urls]
    engine = _engine(request)
    allow_browser = get_settings().browser_enabled

    def work(reporter):
        reporter.begin(len(lines), "Importing job URLs")
        added = 0
        duplicates = 0
        failures = {line: "Invalid URL: expected http(s)" for line in invalid_lines}
        current = 0
        for line in invalid_lines:
            current += 1
            reporter.step(current, label=line)
        for url in valid_urls:
            reporter.checkpoint()
            try:
                with get_session(engine) as session:
                    job = add_job_from_url(
                        session, url=url, allow_browser=allow_browser
                    )
                if job is None:
                    duplicates += 1
                else:
                    added += 1
            except Exception as error:  # noqa: BLE001 - isolate each URL
                failures[url] = f"{type(error).__name__}: {error}"
            current += 1
            reporter.step(current, label=url)
        return {
            "added": added,
            "duplicates": duplicates,
            "failures": failures,
        }

    return launch(mgr, "importUrls", work)


@router.post("/discover", response_model=RunOut, status_code=202)
def launch_discover(
    request: Request,
    params: DiscoverParams | None = None,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)

    def do_discover(session, reporter):
        return {"statusCounts": discover_jobs(session, reporter=reporter)}

    return launch(mgr, "discover", session_work(engine, do_discover))


@router.post("/reprocess", response_model=RunOut, status_code=202)
def launch_reprocess(
    request: Request,
    params: ReprocessParams | None = None,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)
    scopes = params.scopes if params is not None and params.scopes else ["shortlisted"]

    def do_reprocess(session, reporter):
        return {
            "statusCounts": reprocess_jobs(session, scopes=scopes, reporter=reporter)
        }

    return launch(mgr, "reprocess", session_work(engine, do_reprocess))


@router.post("/refresh", response_model=RunOut, status_code=202)
def launch_refresh(
    request: Request,
    params: RefreshParams | None = None,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)
    limit = params.limit if params is not None else None

    def do_refresh(session, reporter):
        report = refresh_jobs(session, limit=limit, reporter=reporter)
        if report.failures:
            record_source_failures(session, report.failures, run_id=reporter.run_id)
        return {
            "pulled": report.pulled,
            "totals": report.totals,
            "statusCounts": report.status_counts,
            "failures": report.failures,
        }

    return launch(
        mgr, "refresh", session_work(engine, do_refresh), singleton_key="refresh"
    )


@router.post("/pull", response_model=RunOut, status_code=202)
def launch_pull(
    params: PullParams, request: Request, mgr: RunManager = Depends(get_run_manager)
):
    engine = _engine(request)

    def do_pull(session, reporter):
        report = pull_jobs(
            session,
            limit=params.limit,
            source_ids=params.source_ids,
            reporter=reporter,
            skip_known=not bool(params.refresh),
        )
        if report.failures:
            record_source_failures(session, report.failures, run_id=reporter.run_id)
        return {
            "totals": report.totals,
            "upgraded": report.upgraded,
            "skipped": report.skipped,
            "failures": report.failures,
        }

    return launch(mgr, "pull", session_work(engine, do_pull), singleton_key="pull")


@router.post("/tailor", response_model=RunOut, status_code=202)
def launch_tailor(
    params: TailorParams, request: Request, mgr: RunManager = Depends(get_run_manager)
):
    engine = _engine(request)
    if params.job_ids is not None:
        target_ids = list(dict.fromkeys(params.job_ids))
    else:
        with get_session(engine) as session:
            target_ids = [job.id for job in resolve_tailor_targets(session, job_ids=None, approved=params.approved) if job.id is not None]

    def do_tailor(session, reporter):
        outcome = tailor(
            session,
            job_ids=target_ids,
            approved=False,
            review_path=DEFAULT_REVIEW_DEEP if params.deep else DEFAULT_REVIEW,
            reporter=reporter,
            fail_on_partial=True,
            authoring_skill=params.authoring_skill,
        )
        return {
            "jobs": [
                {
                    "jobId": jid,
                    "versionCount": len(v),
                    "factCheckPassed": v[-1].fact_check_passed if v else False,
                }
                for jid, v in outcome.versions.items()
            ],
            "failures": [
                {
                    "jobId": jid,
                    "errorType": failure.error_type,
                    "message": failure.message,
                }
                for jid, failure in outcome.failures.items()
            ],
        }

    return launch(mgr, "tailor", session_work(engine, do_tailor), meta={"jobIds": target_ids})


@router.post("/redo", response_model=RunOut, status_code=202)
def launch_redo(
    params: RedoParams, request: Request, mgr: RunManager = Depends(get_run_manager)
):
    engine = _engine(request)
    previous = {}
    if params.remove_previous_versions:
        with get_session(engine) as session:
            previous = snapshot_previous_versions(session, params.job_ids)

    def receipt(outcomes: Sequence[StageOutcome]) -> dict:
        return RedoResultOut(
            outcomes=[
                StageOutcomeOut(
                    job_id=outcome.job_id,
                    stage=outcome.stage,
                    status=outcome.status,
                    detail=outcome.detail,
                    version_id=outcome.version.id if outcome.version else None,
                    removed_version_ids=list(outcome.removed_version_ids),
                    cleanup_error=outcome.cleanup_error,
                )
                for outcome in outcomes
            ],
            version_id=(
                next((o.version.id for o in reversed(outcomes) if o.version), None)
                if len(params.job_ids) == 1 else None
            ),
        ).model_dump(by_alias=True)

    def do_redo(session, reporter):
        outcomes = redo_jobs(
            session,
            job_ids=params.job_ids,
            stages=params.stages,
            deep=params.deep,
            remove_previous_versions=params.remove_previous_versions,
            previous_versions=previous,
            reporter=reporter,
            run_id=reporter.run_id,
            on_cleanup=lambda outcomes: reporter.record_partial_result(receipt(outcomes)),
        )
        return receipt(outcomes)

    return launch(
        mgr,
        "redo",
        session_work(engine, do_redo),
        singleton_keys=[
            *(f"redo:{job_id}" for job_id in params.job_ids),
            *(f"revise:{ref.id}" for refs in previous.values() for ref in refs),
        ],
        singleton_conflict="raise",
        meta={"jobIds": params.job_ids},
        busy_message="Redo or revision is already running for a selected job",
    )


@router.post("/cover-letters", response_model=RunOut, status_code=202)
def launch_cover_letters(
    params: CoverLetterParams,
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)
    with get_session(engine) as session:
        targets = resolve_cover_letter_targets(
            session,
            job_ids=params.job_ids,
            approved=params.approved,
        )
        target_ids = list(
            dict.fromkeys(job.id for job in targets if job.id is not None)
        )

    def do_write(session, reporter):
        results = write_cover_letters(
            session,
            job_ids=target_ids,
            approved=False,
            reporter=reporter,
            skill=params.skill,
        )
        return {
            "coverLetters": [
                {
                    "jobId": r.job_id,
                    "coverLetterId": r.cover_letter_id,
                    "factCheckPassed": r.fact_check_passed,
                }
                for r in results
            ]
        }

    return launch(
        mgr,
        "coverLetter",
        session_work(engine, do_write),
        singleton_keys=[f"cover-letter:{job_id}" for job_id in target_ids],
        singleton_conflict="raise",
        meta={"jobIds": target_ids},
        busy_message=(
            "A cover letter is already being generated for one or more selected jobs"
        ),
    )


@router.post("/gmail/sync", response_model=RunOut, status_code=202)
def launch_gmail_sync(
    request: Request,
    body: GmailSyncIn | None = None,
    mgr: RunManager = Depends(get_run_manager),
):
    from resume_tailor_harness.gmail.agent_auth import credentials
    from resume_tailor_harness.api.deps import get_settings_dep

    engine = _engine(request)
    data_dir = get_data_dir(request)
    if credentials(data_dir, engine, get_settings_dep(request)) is None:
        raise ApiException(
            409, "GMAIL_NOT_CONNECTED", "Connect Gmail in Settings before syncing"
        )

    def work(reporter):
        from resume_tailor_harness.services.gmail_sync import run_gmail_sync

        return run_gmail_sync(
            engine,
            reporter,
            data_dir=data_dir,
            review_cleared=body.review_cleared if body else False,
            settings=get_settings_dep(request),
            approve_read=partial(
                gmail_approval.wait_for_decision,
                reporter.run_id,
                checkpoint=reporter.checkpoint,
            ),
        )

    return launch(mgr, "gmailSync", work, singleton_key="gmailSync")


@router.get("/gmail/sync/{run_id}/approval", response_model=GmailReadApprovalOut | None)
def gmail_sync_approval(run_id: str, response: Response, mgr: RunManager = Depends(get_run_manager)):
    _owned_record(mgr, run_id)
    response.headers["Cache-Control"] = "no-store"
    pending = gmail_approval.pending_approval(run_id)
    if pending is None:
        return None
    prompt = pending.prompt
    return GmailReadApprovalOut(
        id=pending.id,
        tool=prompt.tool,
        title=prompt.title,
        message=prompt.message,
        choices=[GmailReadApprovalChoice(value=value, label=label) for value, label in prompt.choices],
    )


@router.post("/gmail/sync/{run_id}/approval", status_code=204)
def resolve_gmail_sync_approval(run_id: str, body: GmailReadDecision, mgr: RunManager = Depends(get_run_manager)):
    _owned_record(mgr, run_id)
    if not gmail_approval.decide(run_id, body.approval_id, body.choice):
        raise ApiException(409, "GMAIL_READ_APPROVAL_STALE", "This Gmail approval is no longer available.")


def _linkedin_ready() -> bool:
    """Return whether credentials or a persisted browser profile are available."""
    settings = get_settings()
    if not getattr(settings, "browser_enabled", True):
        return False
    if settings.linkedin_email.strip() and settings.linkedin_password:
        return True
    if not settings.linkedin_user_data_dir:
        return False
    profile = Path(settings.linkedin_user_data_dir)
    return profile.is_dir() and any(profile.iterdir())


@router.post("/sources/linkedin/scrape", response_model=RunOut, status_code=202)
def launch_linkedin_scrape(
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    """Scrape LinkedIn; the worker opens a visible browser on the server host."""
    if not _linkedin_ready():
        raise ApiException(
            409,
            "LINKEDIN_NOT_CONFIGURED",
            "LinkedIn needs a saved browser profile or configured email and password. "
            "Run `resume-tailor-harness scrape` locally once to create the profile.",
        )
    engine = _engine(request)

    def do_scrape(session, reporter):
        return scrape_linkedin_jobs(session, reporter=reporter)

    return launch(
        mgr,
        "linkedinScrape",
        session_work(engine, do_scrape),
        singleton_key="linkedinScrape",
    )


@router.post("/jobs/from-url", response_model=RunOut, status_code=202)
def launch_add_from_url(
    params: AddJobUrlParams,
    request: Request,
    mgr: RunManager = Depends(get_run_manager),
):
    engine = _engine(request)

    def do_add(session, reporter):
        reporter.begin(1, f"Fetching {params.url}")
        if params.public_extraction:
            from resume_tailor_harness.services.public_url_routing import (
                public_extraction_url,
            )
            from resume_tailor_harness.services.scrape_review import import_public_url

            if url := public_extraction_url(params.url):
                result = import_public_url(
                    session,
                    url,
                    company=params.company,
                    title=params.title,
                    location=params.location,
                    checkpoint=reporter.checkpoint,
                    allow_browser=params.allow_browser,
                )
                reporter.step(1)
                return result
        job = add_job_from_url(
            session,
            url=params.url,
            company=params.company,
            title=params.title,
            location=params.location,
            allow_browser=params.allow_browser,
        )
        reporter.step(1)
        return {"jobId": job.id if job else None, "duplicate": job is None}

    return launch(mgr, "addJobUrl", session_work(engine, do_add))


@router.get("/runs", response_model=Page[RunOut])
def list_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(100, alias="pageSize", ge=1, le=200),
    mgr: RunManager = Depends(get_run_manager),
):
    context = current_context()
    # Read per request: settings must never be cached across requests (ADR-0003).
    window = get_settings().run_announce_window_seconds
    return to_page(
        paginate(
            mgr.list_rehydratable(
                user_id=context.user_id if context is not None else None,
                announce_window_seconds=window,
            ),
            page=page,
            page_size=page_size,
        ),
        RunOut,
    )


@router.post("/runs/ack", response_model=AckRunsOut)
def ack_runs(body: AckRunsIn, mgr: RunManager = Depends(get_run_manager)):
    """Record that the user has been shown these completions.

    Deliberately forgiving: an id that is unknown, already acked, still running,
    or owned by someone else is skipped rather than raising. The client is
    reporting what it displayed, and a partially stale batch is normal --
    failing the whole request would make the client re-announce everything it
    just showed the user.
    """
    context = current_context()
    user_id = context.user_id if context is not None else None
    acknowledged = 0
    for run_id in body.run_ids:
        snapshot = mgr.get(run_id)
        if snapshot is None or (user_id is not None and snapshot.user_id != user_id):
            continue
        if mgr.mark_announced(run_id):
            acknowledged += 1
    return AckRunsOut(acknowledged=acknowledged)


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: str, mgr: RunManager = Depends(get_run_manager)):
    record = _owned_record(mgr, run_id)
    return record_to_run(record)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: str, mgr: RunManager = Depends(get_run_manager)):
    """Request cooperative cancellation. The worker stops at its next progress
    checkpoint; the run then settles into the ``cancelled`` terminal state."""
    record = _owned_record(mgr, run_id)
    mgr.request_cancel(run_id)
    record = mgr.get(run_id)
    assert record is not None
    return record_to_run(record)


@link_router.get("/runs/{run_id}/events")
async def stream_run(
    run_id: str,
    mgr: RunManager = Depends(get_run_manager),
    _context=Depends(get_sse_user_context),
):
    _owned_record(mgr, run_id)
    return EventSourceResponse(run_events(mgr, run_id))


@link_router.get("/runs/{run_id}/stream")
async def stream_run_events(
    run_id: str,
    offset: int = Query(0, ge=0),
    protocol: str = Query("native", pattern="^(native|ag-ui)$"),
    mgr: RunManager = Depends(get_run_manager),
    _context=Depends(get_sse_user_context),
):
    """Tail a conversational run's event stream from an event offset."""
    record = _owned_record(mgr, run_id)
    if protocol == "ag-ui":
        thread_id = str((record.meta or {}).get("sessionId") or run_id)
        return EventSourceResponse(agui_stream(mgr, run_id, thread_id, offset))
    return EventSourceResponse(stream_events(mgr, run_id, offset))
