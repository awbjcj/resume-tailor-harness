"""The dashboard and Job screen agree about work, even when status is historical."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from resume_tailor_harness.api.app import create_app
from resume_tailor_harness.services import application_continuation
from resume_tailor_harness.tracking.tables import (
    Application,
    ApplicationEvent,
    Job,
    ResumeVersion,
)


@pytest.fixture()
def app_client(tmp_path):
    app = create_app(
        db_url="sqlite://",
        config_dir=tmp_path / "config",
        env_path=tmp_path / ".env",
        data_dir=tmp_path / "data",
    )
    with TestClient(app) as client:
        yield app, client


def test_next_steps_agree_with_queue_membership_and_preserve_selection(
    app_client, tmp_path
):
    app, client = app_client
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-test")
    expected = {}
    with Session(app.state.engine) as session:
        for stage, expected_kind, passed, path in [
            ("raw", "triage", None, None),
            ("shortlisted", "approve", None, None),
            ("approved", "tailor", None, None),
            ("tailored", "review", False, None),
            ("tailored", "render", True, None),
            ("rendered", "apply", True, str(pdf)),
            ("rendered", "render", True, str(tmp_path / "gone.pdf")),
        ]:
            job = Job(
                source="manual", status=stage, company="Example", title=expected_kind
            )
            session.add(job)
            session.flush()
            assert job.id is not None
            if passed is not None:
                session.add(
                    ResumeVersion(
                        job_id=job.id,
                        round=1,
                        content_json={},
                        fact_check_passed=passed,
                        pdf_path=path,
                    )
                )
            expected[job.id] = expected_kind
        # The user's older choice must not silently become the newest document.
        job = Job(
            source="manual", status="rendered", company="Example", title="Older choice"
        )
        session.add(job)
        session.flush()
        assert job.id is not None
        older = ResumeVersion(
            job_id=job.id, round=1, content_json={}, fact_check_passed=True
        )
        session.add(older)
        session.flush()
        session.add(
            ResumeVersion(
                job_id=job.id,
                round=2,
                content_json={},
                fact_check_passed=True,
                pdf_path=str(pdf),
            )
        )
        session.add(Application(job_id=job.id, resume_version_id=older.id))
        expected[job.id] = "render"
        session.commit()

    summary = client.get("/api/dashboard/summary").json()
    assert summary["queues"] == {
        "triage": 1,
        "approve": 1,
        "tailor": 1,
        "review": 1,
        "render": 3,
        "apply": 1,
    }
    for job_id, kind in expected.items():
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        step = response.json()["nextStep"]
        assert step["kind"] == kind
        assert f"job={job_id}" in step["href"]
        if kind in {"render", "review", "apply"}:
            assert "tab=resumes" in step["href"]
    assert set(summary["queueTargets"]) == {
        "triage",
        "approve",
        "tailor",
        "review",
        "render",
        "apply",
    }


def test_review_next_step_matches_latest_round_when_all_versions_are_blocked(
    app_client,
):
    app, client = app_client
    with Session(app.state.engine) as session:
        job = Job(source="manual", status="tailored")
        session.add(job)
        session.flush()
        assert job.id is not None
        job_id = job.id
        older = ResumeVersion(
            job_id=job_id, round=1, review_score=95, fact_check_passed=False
        )
        latest = ResumeVersion(
            job_id=job_id, round=2, review_score=22, fact_check_passed=False
        )
        session.add_all([older, latest])
        session.commit()
        latest_id = latest.id
    detail = client.get(f"/api/jobs/{job_id}").json()
    assert detail["needsAttention"] is True
    assert detail["nextStep"]["kind"] == "review"
    assert (
        detail["nextStep"]["resumeVersionId"]
        == detail["bestResumeVersionId"]
        == latest_id
    )


def test_first_legacy_application_owns_even_an_empty_resume_selection(app_client):
    app, client = app_client
    with Session(app.state.engine) as session:
        job = Job(source="manual", status="tailored", company="Acme", title="Engineer")
        session.add(job)
        session.flush()
        assert job.id is not None
        job_id = job.id
        blocked = ResumeVersion(
            job_id=job_id, round=1, content_json={}, fact_check_passed=False
        )
        eligible = ResumeVersion(
            job_id=job_id, round=2, content_json={}, fact_check_passed=True
        )
        session.add_all([blocked, eligible, Application(job_id=job_id)])
        session.flush()
        session.add(Application(job_id=job_id, resume_version_id=blocked.id))
        session.commit()

    detail = client.get(f"/api/jobs/{job_id}").json()
    assert detail["application"]["resumeVersionId"] is None
    assert detail["nextStep"]["kind"] == "render"
    assert client.get("/api/dashboard/summary").json()["queues"]["render"] == 1


@pytest.mark.parametrize("history", ["status", "timestamp", "event"])
def test_submission_is_not_pending_apply_even_after_manual_reset(
    app_client, tmp_path, history
):
    app, client = app_client
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-test")
    with Session(app.state.engine) as session:
        job = Job(source="manual", status="rendered", company="Example")
        session.add(job)
        session.flush()
        assert job.id is not None
        job_id = job.id
        session.add(
            ResumeVersion(
                job_id=job_id,
                round=1,
                content_json={},
                fact_check_passed=True,
                pdf_path=str(pdf),
            )
        )
        application = Application(
            job_id=job_id,
            status="submitted" if history == "status" else "ready",
            submitted_at=datetime.now(timezone.utc) if history == "timestamp" else None,
        )
        session.add(application)
        session.flush()
        assert application.id is not None
        if history == "event":
            session.add(
                ApplicationEvent(
                    application_id=application.id,
                    kind="application_submitted",
                    occurred_at=datetime.now(timezone.utc),
                )
            )
        session.commit()
    summary = client.get("/api/dashboard/summary").json()
    assert not any(summary["queues"].values())
    assert summary["applied"] == 1
    step = client.get(f"/api/jobs/{job_id}").json()["nextStep"]
    assert step["kind"] == "track"
    assert "tab=tracking" in step["href"]


def test_failed_selected_resume_is_reviewed_instead_of_replaced(app_client, tmp_path):
    app, client = app_client
    pdf = tmp_path / "safe.pdf"
    pdf.write_bytes(b"%PDF-test")
    with Session(app.state.engine) as session:
        job = Job(source="manual", status="rendered")
        session.add(job)
        session.flush()
        assert job.id is not None
        job_id = job.id
        old = ResumeVersion(
            job_id=job_id, round=1, content_json={}, fact_check_passed=False
        )
        session.add(old)
        session.flush()
        session.add(
            ResumeVersion(
                job_id=job_id,
                round=2,
                content_json={},
                fact_check_passed=True,
                pdf_path=str(pdf),
            )
        )
        session.add(Application(job_id=job_id, resume_version_id=old.id))
        session.commit()
        selected_id = old.id
    step = client.get(f"/api/jobs/{job_id}").json()["nextStep"]
    assert step["kind"] == "review"
    assert step["resumeVersionId"] == selected_id


def test_next_steps_skips_resume_history_for_progressed_jobs(app_client, monkeypatch):
    app, _client = app_client
    with Session(app.state.engine) as session:
        progressed = Job(source="manual", status="rendered")
        selected = Job(source="manual", status="rendered")
        session.add_all([progressed, selected])
        session.flush()
        progressed_id = progressed.id
        selected_id = selected.id
        assert progressed_id is not None and selected_id is not None

        historical = [
            ResumeVersion(
                job_id=progressed_id,
                round=round_number,
                content_json={},
                fact_check_passed=True,
            )
            for round_number in range(1, 5)
        ]
        selected_versions = [
            ResumeVersion(
                job_id=selected_id,
                round=round_number,
                content_json={},
                fact_check_passed=True,
            )
            for round_number in range(1, 4)
        ]
        session.add_all([*historical, *selected_versions])
        session.flush()
        selected_version_id = selected_versions[0].id
        session.add_all(
            [
                Application(job_id=progressed_id, status="submitted"),
                Application(
                    job_id=selected_id,
                    status="ready",
                    resume_version_id=selected_version_id,
                ),
            ]
        )
        session.commit()

        calls = []
        original = application_continuation.stored_fact_lock_passed

        def counted(*args, **kwargs):
            calls.append(args)
            return original(*args, **kwargs)

        monkeypatch.setattr(
            application_continuation, "stored_fact_lock_passed", counted
        )
        steps = application_continuation.application_next_steps(session)

    assert steps[progressed_id].kind == "track"
    assert steps[selected_id].kind == "render"
    assert steps[selected_id].resume_version_id == selected_version_id
    assert len(calls) == 1


def test_wrong_job_resume_selection_requires_review(app_client):
    app, _client = app_client
    with Session(app.state.engine) as session:
        selected_job = Job(source="manual", status="rendered")
        owner_job = Job(source="manual", status="raw")
        session.add_all([selected_job, owner_job])
        session.flush()
        selected_job_id = selected_job.id
        owner_job_id = owner_job.id
        assert selected_job_id is not None and owner_job_id is not None
        version = ResumeVersion(
            job_id=owner_job_id,
            round=1,
            content_json={},
            fact_check_passed=True,
        )
        session.add(version)
        session.flush()
        version_id = version.id
        session.add(
            Application(
                job_id=selected_job_id,
                status="ready",
                resume_version_id=version_id,
            )
        )
        session.commit()

        steps = application_continuation.application_next_steps(session)

    assert steps[selected_job_id].kind == "review"
    assert steps[selected_job_id].resume_version_id is None
    assert steps[owner_job_id].kind == "triage"


def test_unselected_resume_history_still_uses_the_best_candidate(app_client):
    app, _client = app_client
    with Session(app.state.engine) as session:
        job = Job(source="manual", status="rendered")
        session.add(job)
        session.flush()
        job_id = job.id
        assert job_id is not None
        blocked = ResumeVersion(
            job_id=job_id,
            round=1,
            content_json={},
            fact_check_passed=False,
            review_score=100,
        )
        eligible = ResumeVersion(
            job_id=job_id,
            round=2,
            content_json={},
            fact_check_passed=True,
            review_score=1,
        )
        session.add_all([blocked, eligible])
        # A zero pointer has always followed the unselected ranking path.
        session.add(Application(job_id=job_id, resume_version_id=0))
        session.commit()
        eligible_id = eligible.id

        steps = application_continuation.application_next_steps(session)

    assert steps[job_id].kind == "render"
    assert steps[job_id].resume_version_id == eligible_id
