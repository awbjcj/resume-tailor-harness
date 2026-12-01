import time
from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import Mock
from resume_tailor_harness.gmail.auth import SCOPE_COMPOSE
from resume_tailor_harness.gmail.errors import GmailApiError

import pytest
from fastapi.testclient import TestClient

from resume_tailor_harness.api.app import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        db_url="sqlite://",
        config_dir=tmp_path / "config",
        env_path=tmp_path / ".env",
        data_dir=tmp_path / "data",
    )
    with TestClient(app) as c:
        yield c


def _seed_job(client) -> int:
    from sqlmodel import Session

    from resume_tailor_harness.tracking.repository import save_job
    from resume_tailor_harness.tracking.tables import Job

    with Session(client.app.state.engine) as session:
        job = save_job(session, Job(source="manual", company="Acme", title="Eng"))
        assert job.id is not None
        return job.id


def test_generate_run_and_list(client, monkeypatch):
    from resume_tailor_harness.api.routers import email_drafts as router_module

    def fake_generate(session, job_id, draft_type, instructions=None, **kwargs):
        from resume_tailor_harness.tracking.repository import save_email_draft
        from resume_tailor_harness.tracking.tables import EmailDraft

        return save_email_draft(
            session,
            EmailDraft(job_id=job_id, draft_type=draft_type, subject="s", body="b"),
        )

    monkeypatch.setattr(router_module, "generate_email_draft", fake_generate)

    job_id = _seed_job(client)

    launched = client.post(
        f"/api/jobs/{job_id}/email-draft", json={"draftType": "follow_up"}
    )
    assert launched.status_code == 202
    run_id = launched.json()["runId"]
    run = None
    for _ in range(50):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["state"] in {"done", "error"}:
            break
        time.sleep(0.05)
    assert run is not None
    assert run["state"] == "done"

    listed = client.get(f"/api/jobs/{job_id}/email-drafts")
    assert listed.status_code == 200
    [draft] = listed.json()
    assert draft["draftType"] == "follow_up"
    assert draft["state"] == "generated"


def test_generate_rejects_unknown_type(client):
    job_id = _seed_job(client)
    response = client.post(
        f"/api/jobs/{job_id}/email-draft", json={"draftType": "spam"}
    )
    assert response.status_code == 400


def test_save_requires_connection(client):
    from sqlmodel import Session

    from resume_tailor_harness.tracking.repository import save_email_draft
    from resume_tailor_harness.tracking.tables import EmailDraft

    job_id = _seed_job(client)
    with Session(client.app.state.engine) as session:
        draft = save_email_draft(
            session,
            EmailDraft(job_id=job_id, draft_type="follow_up", subject="s", body="b"),
        )
        draft_id = draft.id
    response = client.post(f"/api/email-drafts/{draft_id}/save")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "GMAIL_NOT_CONNECTED"


def test_save_creates_gmail_draft(client, monkeypatch):
    from sqlmodel import Session

    from resume_tailor_harness.api.routers import email_drafts as router_module
    from resume_tailor_harness.tracking.repository import save_email_draft
    from resume_tailor_harness.tracking.tables import EmailDraft

    service = Mock(account="connection", creds=SimpleNamespace(scopes=[SCOPE_COMPOSE]))
    service.call.return_value = {"id": "draft-123"}
    monkeypatch.setattr(router_module, "connect", lambda *_: nullcontext(service))
    job_id = _seed_job(client)
    with Session(client.app.state.engine) as session:
        draft = save_email_draft(
            session,
            EmailDraft(
                job_id=job_id,
                draft_type="follow_up",
                subject="s",
                body="b",
                to_addr="jane@acme.com",
                gmail_thread_id="t1",
                gmail_reply_to="m1",
                gmail_source_account="connection",
            ),
        )
        draft_id = draft.id

    response = client.post(f"/api/email-drafts/{draft_id}/save")
    assert response.status_code == 200
    body = response.json()
    assert body["gmailDraftId"] == "draft-123"
    assert body["state"] == "saved"
    assert service.call.call_args.args == ("create_draft", {"to": ["jane@acme.com"], "subject": "s", "body": "b", "replyToMessageId": "m1"})
    assert client.post(f"/api/email-drafts/{draft_id}/save").status_code == 200
    service.call.assert_called_once()


def test_save_wraps_gmail_api_error_in_envelope(client, monkeypatch):
    from sqlmodel import Session

    from resume_tailor_harness.api.routers import email_drafts as router_module
    from resume_tailor_harness.tracking.repository import save_email_draft
    from resume_tailor_harness.tracking.tables import EmailDraft

    service = Mock(account="connection", creds=SimpleNamespace(scopes=[SCOPE_COMPOSE]))
    service.call.side_effect = GmailApiError("synthetic failure")
    monkeypatch.setattr(router_module, "connect", lambda *_: nullcontext(service))
    job_id = _seed_job(client)
    with Session(client.app.state.engine) as session:
        draft = save_email_draft(
            session,
            EmailDraft(job_id=job_id, draft_type="follow_up", subject="s", body="b"),
        )
        draft_id = draft.id

    response = client.post(f"/api/email-drafts/{draft_id}/save")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "GMAIL_API_ERROR"
