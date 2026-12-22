import pytest
from sqlmodel import Session

from resume_tailor_harness.db import init_db, make_engine
from resume_tailor_harness.tracking.repository import (
    delete_job,
    has_progress,
    progressed_job_ids,
    update_application_status,
)
from resume_tailor_harness.tracking.tables import (
    Application,
    ApplicationEvent,
    Job,
    Notification,
)


def _require_id(value: int | None) -> int:
    assert value is not None
    return value


def _setup(**app_kwargs):
    engine = make_engine("sqlite://")
    init_db(engine)
    session = Session(engine)
    job = Job(source="test", company="Acme", title="SWE", status="raw")
    session.add(job)
    session.commit()
    session.refresh(job)
    app = Application(job_id=_require_id(job.id), **app_kwargs)
    session.add(app)
    session.commit()
    session.refresh(app)
    return session, job, app


@pytest.mark.parametrize(
    "fields,invested",
    [
        ({}, False),
        ({"notes": "   "}, False),
        ({"notes": "applied via referral"}, True),
        ({"status": "submitted"}, True),
        ({"resume_version_id": 1}, True),
        ({"cover_letter_id": 1}, True),
    ],
)
def test_application_investment_guards_agree(fields, invested):
    session, job, _ = _setup(**fields)
    job_id = _require_id(job.id)
    assert has_progress(session, job_id) is invested
    assert progressed_job_ids(session) == ({job_id} if invested else set())


def test_application_with_one_event_is_progress():
    session, job, app = _setup(status="ready")
    session.add(
        ApplicationEvent(
            application_id=_require_id(app.id), kind="recruiter_screen"
        )
    )
    session.commit()
    job_id = _require_id(job.id)
    assert has_progress(session, job_id) is True
    assert progressed_job_ids(session) == {job_id}


def test_resetting_status_does_not_erase_submission_history():
    session, job, app = _setup()
    app_id = _require_id(app.id)
    update_application_status(session, app_id, "submitted")
    update_application_status(session, app_id, "ready")
    job_id = _require_id(job.id)
    assert app.submitted_at is not None
    assert has_progress(session, job_id) is True
    assert progressed_job_ids(session) == {job_id}
    assert delete_job(session, job_id) is False


def test_mailbox_proposals_cannot_be_orphaned_by_deleting_a_ready_application():
    session, job, app = _setup()
    session.add(
        Notification(
            application_id=_require_id(app.id),
            message_id="m1",
            kind="interview",
            proposed_status="interview",
            evidence="Please schedule a call",
        )
    )
    session.commit()
    job_id = _require_id(job.id)
    assert progressed_job_ids(session, [job_id]) == {job_id}
    assert delete_job(session, job_id) is False


def test_job_status_check_is_unchanged():
    session, job, _ = _setup(status="ready")
    job.status = "rendered"
    session.add(job)
    session.commit()
    assert has_progress(session, _require_id(job.id)) is True


def test_batched_and_single_predicates_agree_across_a_mixed_set():
    engine = make_engine("sqlite://")
    init_db(engine)
    session = Session(engine)
    ids: list[int] = []
    for status, add_event in (("ready", False), ("ready", True), ("submitted", False)):
        job = Job(source="test", status="raw")
        session.add(job)
        session.commit()
        session.refresh(job)
        job_id = _require_id(job.id)
        app = Application(job_id=job_id, status=status)
        session.add(app)
        session.commit()
        session.refresh(app)
        if add_event:
            session.add(
                ApplicationEvent(
                    application_id=_require_id(app.id), kind="behavioral"
                )
            )
            session.commit()
        ids.append(job_id)
    batched = progressed_job_ids(session, ids)
    singles = {i for i in ids if has_progress(session, i)}
    assert batched == singles
    assert batched == {ids[1], ids[2]}
