import json

import pytest
from sqlmodel import Session, SQLModel

from resume_tailor_harness.cover_letter.render import render_cover_letter
from resume_tailor_harness.db import make_engine
from resume_tailor_harness.discovery.ingest import add_job
from resume_tailor_harness.services.board import (
    delete_cover_letters,
    select_cover_letter,
)
from resume_tailor_harness.tracking.repository import (
    get_cover_letter,
    save_cover_letter,
)
from resume_tailor_harness.tracking.tables import CoverLetter


@pytest.fixture()
def letter(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'workspace.db').as_posix()}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        job = add_job(
            session,
            source="manual",
            jd_text="jd",
            company="Acme Corp",
            title="Backend Engineer",
        )
        assert job is not None and job.id is not None
        cover = save_cover_letter(
            session,
            CoverLetter(
                job_id=job.id,
                fact_check_passed=True,
                content_json={
                    "contact": {"name": "Ada"},
                    "greeting": "Hi",
                    "closing": "Bye",
                },
            ),
        )
        yield session, cover
    engine.dispose()


def _render(content, output, template):
    output.write_bytes(b"%PDF-new")
    return output


def test_render_cover_letter_writes_pdf_path(letter, tmp_path):
    session, cover = letter
    out = render_cover_letter(session, cover.id, tmp_path, render_fn=_render)
    assert out is not None and out.read_bytes() == b"%PDF-new"
    fetched = get_cover_letter(session, cover.id)
    assert fetched is not None and fetched.pdf_path == str(out)
    assert out.name == f"cover-letter-v{cover.id}-draft.pdf"
    assert "acme_corp-backend_engineer" in out.parent.name
    assert list(tmp_path.rglob("*.pdf")) == [out]


def test_render_missing_cover_letter_returns_none(letter, tmp_path):
    session, _ = letter
    assert render_cover_letter(session, 999, tmp_path) is None


def test_render_does_not_recreate_a_deleted_letter(letter, tmp_path):
    session, cover = letter
    letter_id = cover.id

    def delete_during_render(content, output, template):
        _render(content, output, template)
        with Session(session.get_bind()) as deleting:
            assert delete_cover_letters(deleting, [letter_id]).deleted == 1
        return output

    assert (
        render_cover_letter(
            session, letter_id, tmp_path, render_fn=delete_during_render
        )
        is None
    )
    assert not list(tmp_path.rglob("*.pdf"))


def test_selection_rechecks_the_letter_even_if_the_session_cached_it(letter):
    session, cover = letter
    with Session(session.get_bind()) as deleting:
        assert delete_cover_letters(deleting, [cover.id]).deleted == 1
    assert select_cover_letter(session, cover.job_id, cover.id) is None


@pytest.mark.parametrize("failure", ["compile", "commit"])
def test_failed_render_preserves_the_previous_letter(
    letter, tmp_path, monkeypatch, failure
):
    session, cover = letter
    path = render_cover_letter(session, cover.id, tmp_path, render_fn=_render)
    assert path is not None
    path.write_bytes(b"%PDF-retained")

    def fail(*args):
        raise RuntimeError(failure)

    def render(content, output, template):
        _render(content, output, template)
        if failure == "compile":
            fail()
        return output

    if failure == "commit":
        monkeypatch.setattr(session, "commit", fail)
    with pytest.raises(RuntimeError, match=failure):
        render_cover_letter(session, cover.id, tmp_path, render_fn=render)
    assert path.read_bytes() == b"%PDF-retained"


def test_render_isolates_a_shared_cover_letter_and_reports_its_actual_filename(
    letter, tmp_path
):
    session, cover = letter
    shared = render_cover_letter(session, cover.id, tmp_path, render_fn=_render)
    assert shared is not None
    shared.write_bytes(b"%PDF-retained")
    save_cover_letter(session, CoverLetter(job_id=cover.job_id, pdf_path=str(shared)))
    path = render_cover_letter(session, cover.id, tmp_path, render_fn=_render)
    assert path is not None and path != shared
    assert shared.read_bytes() == b"%PDF-retained"
    assert render_cover_letter(session, cover.id, tmp_path, render_fn=_render) == path
    manifest = json.loads((path.parent / "manifest.json").read_text())
    assert [row["file"] for row in manifest["coverLetters"]] == [path.name, shared.name]
