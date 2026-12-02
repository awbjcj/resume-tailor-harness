import json

from resume_tailor_harness.profile.interview import asked_questions, load_history


def test_legacy_history_supplies_previously_asked_questions(tmp_path):
    assert load_history(tmp_path) == {"rounds": []}
    question = "What measurable impact did your Acme work have?"
    history = {
        "rounds": [
            {
                "round_id": "round-1",
                "run_id": "run-1",
                "asked_at": "2026-07-14T12:00:00+00:00",
                "questions": [
                    {"id": "model-id", "gap": "Acme impact", "question_text": question}
                ],
            }
        ]
    }
    (tmp_path / "interview_history.json").write_text(
        json.dumps(history), encoding="utf-8"
    )

    row = load_history(tmp_path)["rounds"][0]
    assert row["run_id"] == "run-1"
    assert row["answers"] == []
    assert asked_questions(tmp_path) == [question]


def test_corpus_tools_are_read_only_capped_and_never_raise(tmp_path):
    from resume_tailor_harness.profile import interview
    from resume_tailor_harness.profile.corpus import add_source

    source = tmp_path / "resume.md"
    source.write_text("# Resume\n" + "x" * 30_000, encoding="utf-8")
    doc = add_source(tmp_path / "profile", source, primary=True)
    tools = {
        tool.__name__: tool
        for tool in interview.make_corpus_tools(tmp_path / "profile")
    }

    assert doc.id in tools["list_corpus_documents"]()
    assert len(tools["read_document"](doc.id)) <= interview._DOC_READ_CAP + 100
    assert "unknown document" in tools["read_document"]("missing")
    assert isinstance(tools["list_github_sources"](), str)
