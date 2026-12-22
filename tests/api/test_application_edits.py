import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, select

from resume_tailor_harness.api.app import create_app
from resume_tailor_harness.db import init_db, make_engine
from resume_tailor_harness.services import board
from resume_tailor_harness.services.application_events import create_event
from resume_tailor_harness.tracking.tables import Application, ApplicationEvent, Job


def _client() -> TestClient:
    return TestClient(create_app(db_url="sqlite://"))


def _job(client: TestClient) -> int:
    response = client.post(
        "/api/jobs",
        json={"jdText": "Build things for Acme.", "company": "Acme", "title": "SWE"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_notes_only_put_preserves_latest_status_and_projects_it_to_application_views():
    client = _client()
    with client:
        job_id = _job(client)
        created = client.put(
            f"/api/jobs/{job_id}/application",
            json={"status": "interview", "notes": "initial notes"},
        )
        assert created.status_code == 200, created.text

        latest = client.put(f"/api/jobs/{job_id}/application", json={"status": "offer"})
        assert latest.status_code == 200, latest.text
        assert latest.json()["notes"] == "initial notes"

        notes_only = client.put(
            f"/api/jobs/{job_id}/application", json={"notes": "updated notes"}
        )
        detail = client.get(f"/api/jobs/{job_id}")
        applications = client.get("/api/applications")

    assert notes_only.status_code == 200, notes_only.text
    assert notes_only.json()["status"] == "offer"
    assert notes_only.json()["notes"] == "updated notes"
    assert detail.status_code == 200, detail.text
    assert detail.json()["application"]["status"] == "offer"
    assert detail.json()["application"]["notes"] == "updated notes"
    assert applications.status_code == 200, applications.text
    rows = applications.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["jobId"] == job_id
    assert rows[0]["status"] == "offer"


def test_explicit_null_notes_clears_notes():
    client = _client()
    with client:
        job_id = _job(client)
        created = client.put(
            f"/api/jobs/{job_id}/application",
            json={"status": "submitted", "notes": "remove me"},
        )
        assert created.status_code == 200, created.text

        latest = client.put(f"/api/jobs/{job_id}/application", json={"status": "offer"})
        assert latest.status_code == 200, latest.text

        cleared = client.put(
            f"/api/jobs/{job_id}/application",
            json={"notes": None},
        )

    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["status"] == "offer"
    assert cleared.json()["notes"] is None
    assert cleared.json()["submittedAt"] == created.json()["submittedAt"] is not None


def test_first_notes_save_creates_a_ready_application_and_requires_a_job():
    with _client() as client:
        job_id = _job(client)
        url = f"/api/jobs/{job_id}/application"
        for invalid in ({}, {"status": None}, {"status": "bad"}, {"typo": "oops"}):
            assert client.put(url, json=invalid).status_code == 422
        assert client.get(f"/api/jobs/{job_id}").json()["application"] is None
        response = client.put(url, json={"notes": "new note"})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "ready"
        assert response.json()["notes"] == "new note"
        assert (
            client.put("/api/jobs/999/application", json={"notes": "x"}).status_code
            == 404
        )


def test_orphan_application_does_not_allow_writes_to_a_missing_job():
    app = create_app(db_url="sqlite://")
    with TestClient(app) as client:
        with Session(app.state.engine) as session:
            session.add(Application(job_id=999, notes="unchanged"))
            session.commit()

        edit = client.put("/api/jobs/999/application", json={"notes": "edit"})
        event = client.post(
            "/api/jobs/999/events",
            json={"kind": "custom", "customLabel": "Test"},
        )
        assert edit.status_code == event.status_code == 404
        with Session(app.state.engine) as session:
            assert session.exec(select(Application)).one().notes == "unchanged"
            assert session.exec(select(ApplicationEvent)).first() is None


@pytest.mark.parametrize("kind", ["edit", "event"])
def test_first_application_write_reserves_writer_before_lookup(kind):
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        job = Job(source="manual", jd_text="Build things")
        session.add(job)
        session.commit()
        session.refresh(job)
        assert job.id is not None
        job_id = job.id

    statements: list[str] = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        normalized = statement.strip().upper()
        if normalized.startswith("BEGIN") or "FROM APPLICATIONS" in normalized:
            statements.append(normalized)

    event.listen(engine, "before_cursor_execute", record)
    try:
        with Session(engine) as session:
            if kind == "event":
                create_event(
                    session, job_id, {"kind": "custom", "custom_label": "Test"}
                )
            else:
                board.upsert_application(
                    session, job_id, status="submitted", notes="first save"
                )
    finally:
        event.remove(engine, "before_cursor_execute", record)

    lookup = next(
        index
        for index, statement in enumerate(statements)
        if "FROM APPLICATIONS" in statement
    )
    assert "BEGIN IMMEDIATE" in statements[:lookup], statements
