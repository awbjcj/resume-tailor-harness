from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from resume_tailor_harness.api.app import create_app
from resume_tailor_harness.tracking.tables import CoverLetter, Job, ResumeVersion


@pytest.fixture(
    params=[
        pytest.param((ResumeVersion, "resume-versions", "Resume"), id="resume"),
        pytest.param((CoverLetter, "cover-letters", "CoverLetter"), id="cover-letter"),
    ]
)
def artifact(request):
    return request.param


@pytest.fixture
def workspace(tmp_path):
    app = create_app(db_url="sqlite://", data_dir=tmp_path / "data")
    with TestClient(app) as client:
        yield client, app.state.engine


def _save_artifact(engine, model, pdf, company="", title=""):
    with Session(engine) as session:
        job = Job(source="manual", jd_text="x", company=company, title=title)
        session.add(job)
        session.flush()
        row = model(job_id=job.id, pdf_path=str(pdf))
        session.add(row)
        session.commit()
        return row.id


def test_download_and_preview_serve_the_named_pdf(
    workspace, artifact, tmp_path, subtests
):
    client, engine = workspace
    model, resource, label = artifact
    pdf = tmp_path / "ok.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    for company, title, stem in (
        ("Acme Corp", "Senior Engineer", "Acme_Corp-Senior_Engineer"),
        ("示例公司", "软件工程师", "示例公司-软件工程师"),
        ("", "", "Company-Role"),
    ):
        row_id = _save_artifact(engine, model, pdf, company, title)
        filename = f"{stem}-{label}-v{row_id}.pdf"
        parameter = (
            f'filename="{filename}"'
            if filename.isascii()
            else f"filename*=utf-8''{quote(filename)}"
        )
        for route, disposition in (("pdf", "attachment"), ("preview", "inline")):
            with subtests.test(company=company, route=route):
                response = client.get(f"/api/{resource}/{row_id}/{route}")
                assert response.status_code == 200
                assert response.content == b"%PDF-1.4 test"
                assert response.headers["content-type"] == "application/pdf"
                assert (
                    response.headers["content-disposition"]
                    == f"{disposition}; {parameter}"
                )


def test_missing_pdf_or_artifact_returns_not_found(
    workspace, artifact, tmp_path, subtests
):
    client, engine = workspace
    model, resource, _ = artifact
    missing_file_id = _save_artifact(engine, model, tmp_path / "gone.pdf")
    for row_id in (missing_file_id, missing_file_id + 1):
        for route in ("pdf", "preview"):
            with subtests.test(row_id=row_id, route=route):
                response = client.get(f"/api/{resource}/{row_id}/{route}")
                assert response.status_code == 404
                assert response.json()["error"]["code"] == "NOT_FOUND"
