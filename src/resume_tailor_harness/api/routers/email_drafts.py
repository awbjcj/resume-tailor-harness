"""Email writer endpoints: generate (202 run), list, save to Gmail drafts."""

from __future__ import annotations


from contextlib import ExitStack

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from resume_tailor_harness.api.deps import get_data_dir, get_engine, get_run_manager, get_session, get_settings_dep
from resume_tailor_harness.api.errors import ApiException
from resume_tailor_harness.api.runs.manager import RunManager
from resume_tailor_harness.api.schemas.email_drafts import EmailDraftOut, EmailDraftRequest, GmailDraftApproval
from resume_tailor_harness.api.schemas.runs import RunOut
from resume_tailor_harness.db import get_session as open_session
from resume_tailor_harness.gmail import agent_auth, mcp_drafts
from resume_tailor_harness.gmail.retention import expire_data
from resume_tailor_harness.gmail.mcp_transport import AccessPurpose, ApprovalRequired, connect
from resume_tailor_harness.gmail.errors import (
    GmailApiError,
    GmailNotConnected,
    GmailScopeMissing,
)
from resume_tailor_harness.services.email_writer import DRAFT_TYPES, generate_email_draft
from resume_tailor_harness.tracking.repository import (
    email_drafts_for_job,
    get_email_draft,
    get_job,
)

router = APIRouter()


@router.post("/jobs/{job_id}/email-draft", response_model=RunOut, status_code=202)
def launch_email_draft(
    job_id: int,
    body: EmailDraftRequest,
    request: Request,
    session: Session = Depends(get_session),
    mgr: RunManager = Depends(get_run_manager),
):
    if body.draft_type not in DRAFT_TYPES:
        raise ApiException(400, "INVALID_DRAFT_TYPE", f"Unknown type {body.draft_type}")
    if get_job(session, job_id) is None:
        raise ApiException(404, "NOT_FOUND", f"Job #{job_id} not found")
    from resume_tailor_harness.api.routers.runs import _engine
    from resume_tailor_harness.api.runs.launch import launch

    engine = _engine(request)
    draft_type, instructions = body.draft_type, body.instructions

    def work(reporter):
        reporter.begin(1, "Drafting email")
        data_dir = get_data_dir(request)
        with agent_auth.connection_lock(data_dir), open_session(engine) as worker_session, ExitStack() as stack:
            try:
                service = stack.enter_context(connect(data_dir, engine, get_settings_dep(request), AccessPurpose.DRAFT_CONTEXT))
            except GmailNotConnected:
                service = None
            draft = generate_email_draft(worker_session, job_id, draft_type, instructions, service=service)
        reporter.step(1)
        return {"draftId": draft.id}

    return launch(
        mgr,
        "emailDraft",
        work,
        singleton_key=f"emailDraft:{job_id}",
        meta={"jobId": job_id},
    )


@router.get("/jobs/{job_id}/email-drafts", response_model=list[EmailDraftOut])
def list_email_drafts(job_id: int, session: Session = Depends(get_session)):
    expire_data(session)
    return [
        EmailDraftOut.model_validate(d) for d in email_drafts_for_job(session, job_id)
    ]


@router.post("/email-drafts/{draft_id}/save", response_model=EmailDraftOut)
def save_to_gmail(
    draft_id: int, request: Request, approval: GmailDraftApproval | None = None,
    session: Session = Depends(get_session),
):
    data_dir = get_data_dir(request)
    with agent_auth.connection_lock(data_dir), ExitStack() as stack:
        expire_data(session)
        draft = get_email_draft(session, draft_id)
        if draft is None:
            raise ApiException(404, "NOT_FOUND", f"Draft #{draft_id} not found")
        try:
            service = stack.enter_context(connect(data_dir, get_engine(request), get_settings_dep(request), AccessPurpose.SAVE_DRAFT))
            saved = mcp_drafts.save(session, draft, service,
                                    (approval.tool, approval.request_state) if approval else None)
        except ApprovalRequired as exc:
            raise ApiException(409, exc.code, str(exc), {"requestState": exc.state, "tool": exc.tool}) from exc
        except (GmailScopeMissing, GmailNotConnected) as exc:
            raise ApiException(409, exc.code, str(exc)) from exc
        except GmailApiError as exc:
            raise ApiException(502, exc.code, str(exc)) from exc
    return EmailDraftOut.model_validate(saved)
