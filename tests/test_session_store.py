"""The Session substrate: file custody shared by every turn-per-run session kind."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Literal

import pytest

from resume_tailor_harness.sessions.store import (
    SessionModel,
    SessionStore,
    now_iso,
    valid_session_id,
)


class _Session(SessionModel):
    ended_at: str | None = None
    payload: str = ""


@pytest.fixture()
def store() -> SessionStore[_Session]:
    return SessionStore(_Session, label="probe")


def _seed(
    store,
    root,
    session_id,
    *,
    status: Literal["active", "ended"] = "active",
    started_at="2026-07-19T00:00:00+00:00",
):
    root.mkdir(parents=True, exist_ok=True)
    store.write(
        root,
        _Session(
            session_id=session_id, started_at=started_at, status=status
        ).model_dump(mode="json"),
    )


def test_valid_session_id_rules():
    assert valid_session_id("abc-123_X")
    assert not valid_session_id("")
    assert not valid_session_id("-leading-dash")
    assert not valid_session_id("has/slash")
    assert not valid_session_id("x" * 65)


def test_path_rejects_invalid_id(store, tmp_path):
    with pytest.raises(ValueError, match="unknown session"):
        store.path(tmp_path, "../escape")


def test_write_load_round_trip_validates(store, tmp_path):
    _seed(store, tmp_path, "s1")
    loaded = store.load(tmp_path, "s1")
    assert loaded["session_id"] == "s1"
    assert (tmp_path / "session-s1.json").exists()


def test_load_unknown_raises(store, tmp_path):
    with pytest.raises(ValueError, match="unknown session"):
        store.load(tmp_path, "nope")


@pytest.mark.parametrize("listing", [False, True])
def test_read_cannot_open_a_session_during_replacement(
    store, tmp_path, monkeypatch, listing
):
    """An open read handle can deny the writer's atomic replace on Windows."""
    _seed(store, tmp_path, "s1")
    original = Path.read_text
    starting, opened = Event(), Event()

    def observe_open(path, *args, **kwargs):
        if path.name == "session-s1.json":
            opened.set()
        return original(path, *args, **kwargs)

    def read():
        starting.set()
        if listing:
            return store.list_projected(tmp_path, lambda row: row.payload)
        return [store.load(tmp_path, "s1")["payload"]]

    monkeypatch.setattr(Path, "read_text", observe_open)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.lock():
            future = pool.submit(read)
            assert starting.wait(5)
            assert not opened.wait(0.1)
            store.write(tmp_path, {"session_id": "s1", "payload": "new"})
        assert future.result(timeout=5) == ["new"]


def test_read_invalid_json_names_the_label(store, tmp_path):
    bad = tmp_path / "session-bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid probe session"):
        store.read(tmp_path, bad)


def test_list_sorts_and_filters_archived(store, tmp_path):
    _seed(store, tmp_path, "b", started_at="2026-07-19T02:00:00+00:00")
    _seed(store, tmp_path, "a", started_at="2026-07-19T01:00:00+00:00")
    _seed(store, tmp_path, "c", status="ended", started_at="2026-07-19T00:30:00+00:00")
    store.archive(tmp_path, "c")
    assert [row["session_id"] for row in store.list(tmp_path)] == ["a", "b"]
    assert [
        row["session_id"] for row in store.list(tmp_path, include_archived=True)
    ] == ["c", "a", "b"]


def test_projection_keeps_ended_sessions_and_sorts_by_source_fields(store, tmp_path):
    _seed(store, tmp_path, "b", started_at="2026-07-19T02:00:00+00:00")
    _seed(store, tmp_path, "a", started_at="2026-07-19T01:00:00+00:00")
    store.write(
        tmp_path,
        _Session(
            session_id="ended", status="ended", payload="large transcript"
        ).model_dump(mode="json"),
    )

    rows = store.list_projected(
        tmp_path,
        lambda session: {
            "session_id": session.session_id,
            "started_at": session.started_at,
            "payload_size": len(session.payload),
        },
    )

    assert [row["session_id"] for row in rows] == ["ended", "a", "b"]
    assert all("payload" not in row for row in rows)
    assert [row["payload_size"] for row in rows] == [16, 0, 0]


def test_history_validates_turns_without_dumping_whole_transcripts(tmp_path, monkeypatch):
    from resume_tailor_harness.career_lab.models import CareerLabSession
    from resume_tailor_harness.career_lab.store import list_session_summaries
    from resume_tailor_harness.interview.store import InterviewSession
    from resume_tailor_harness.services.mock_interview import sessions_view

    def reject_dump(*args, **kwargs):
        pytest.fail("History should retain only summary fields")

    def seed(folder, valid_turn):
        folder.mkdir()
        (folder / "session-good.json").write_text(
            '{"session_id":"good","job_id":7,"turns":[' + valid_turn + ']}',
            encoding="utf-8",
        )
        (folder / "session-bad.json").write_text(
            '{"session_id":"bad","job_id":7,"turns":[{"role":"invalid"}]}',
            encoding="utf-8",
        )

    career = tmp_path / "career"
    practice = tmp_path / "practice"
    seed(career, '{"turn_id":"t","role":"user","at":"now","text":"question"}')
    seed(practice, '{"role":"candidate","text":"answer"}')
    monkeypatch.setattr(CareerLabSession, "model_dump", reject_dump)
    monkeypatch.setattr(InterviewSession, "model_dump", reject_dump)
    [thread] = list_session_summaries(career, job_id=7)
    [interview] = sessions_view(practice, job_id=7)["sessions"]
    assert thread["session_id"] == interview["sessionId"] == "good"
    assert thread["turn_count"] == 1


def test_list_projected_skips_invalid_files_and_keeps_archived_filter(store, tmp_path):
    _seed(store, tmp_path, "live")
    _seed(store, tmp_path, "done", status="ended")
    store.archive(tmp_path, "done")
    (tmp_path / "session-bad.json").write_text("{not json", encoding="utf-8")

    rows = store.list_projected(
        tmp_path,
        lambda session: session.session_id,
    )
    assert rows == ["live"]
    assert store.list_projected(
        tmp_path,
        lambda session: session.session_id,
        include_archived=True,
    ) == ["done", "live"]


def test_list_missing_root_is_empty(store, tmp_path):
    assert store.list(tmp_path / "absent") == []


def test_active_filters_status(store, tmp_path):
    _seed(store, tmp_path, "live")
    _seed(store, tmp_path, "done", status="ended")
    assert [row["session_id"] for row in store.active(tmp_path)] == ["live"]


def test_mutate_applies_and_persists(store, tmp_path):
    _seed(store, tmp_path, "s1")
    out = store.mutate(tmp_path, "s1", lambda s: s.__setitem__("payload", "changed"))
    assert out["payload"] == "changed"
    assert store.load(tmp_path, "s1")["payload"] == "changed"


def test_archive_lifecycle_rules(store, tmp_path):
    _seed(store, tmp_path, "s1")
    with pytest.raises(ValueError, match="only ended sessions can be archived"):
        store.archive(tmp_path, "s1")
    store.mutate(tmp_path, "s1", lambda s: s.__setitem__("status", "ended"))
    archived = store.archive(tmp_path, "s1")
    assert archived["archived_at"]
    with pytest.raises(ValueError, match="session already archived"):
        store.archive(tmp_path, "s1")
    restored = store.unarchive(tmp_path, "s1")
    assert restored["archived_at"] is None
    with pytest.raises(ValueError, match="session not archived"):
        store.unarchive(tmp_path, "s1")


def test_delete_removes_file_and_rejects_unknown(store, tmp_path):
    _seed(store, tmp_path, "s1")
    store.delete(tmp_path, "s1")
    assert not (tmp_path / "session-s1.json").exists()
    with pytest.raises(ValueError, match="unknown session"):
        store.delete(tmp_path, "s1")


def test_delete_where_removes_only_matches_including_archived(store, tmp_path):
    _seed(store, tmp_path, "keep")
    _seed(store, tmp_path, "drop-active")
    _seed(store, tmp_path, "drop-archived", status="ended")
    store.archive(tmp_path, "drop-archived")

    removed = store.delete_where(
        tmp_path, lambda row: row["session_id"].startswith("drop")
    )

    assert removed == 2
    assert [
        row["session_id"] for row in store.list(tmp_path, include_archived=True)
    ] == ["keep"]
    # Idempotent: nothing left to match is zero, not an error.
    assert (
        store.delete_where(tmp_path, lambda row: row["session_id"].startswith("drop"))
        == 0
    )


def test_list_skips_an_unreadable_file_but_load_still_raises(store, tmp_path, caplog):
    """One corrupt file must not take down enumeration for the whole workspace.

    `load` is a request for one named session and stays strict; `list` backs
    active-session checks and bulk deletes, where failing hard on an unrelated
    bad file is worse than omitting it.
    """
    _seed(store, tmp_path, "good")
    (tmp_path / "session-bad.json").write_text("{not json", encoding="utf-8")

    with caplog.at_level("WARNING"):
        rows = store.list(tmp_path)

    assert [row["session_id"] for row in rows] == ["good"]
    assert "session-bad.json" in caplog.text
    with pytest.raises(ValueError, match="invalid probe session"):
        store.load(tmp_path, "bad")


def test_delete_where_survives_an_unreadable_sibling(store, tmp_path):
    _seed(store, tmp_path, "drop-me")
    (tmp_path / "session-bad.json").write_text("{not json", encoding="utf-8")

    assert store.delete_where(tmp_path, lambda row: row["session_id"] == "drop-me") == 1
    # The corrupt file is left alone rather than guessed about.
    assert (tmp_path / "session-bad.json").exists()


def test_misfiled_session_cannot_redirect_a_bulk_delete(store, tmp_path):
    _seed(store, tmp_path, "keep")
    bad = tmp_path / "session-misfiled.json"
    bad.write_text(_Session(session_id="keep", payload="remove").model_dump_json())

    assert store.delete_where(tmp_path, lambda row: row["payload"] == "remove") == 0
    assert store.load(tmp_path, "keep")["payload"] == ""
    with pytest.raises(ValueError, match="invalid probe session"):
        store.load(tmp_path, "misfiled")


def test_mutation_cannot_change_the_session_id(store, tmp_path):
    _seed(store, tmp_path, "original")
    with pytest.raises(ValueError, match="session id"):
        store.mutate(tmp_path, "original", lambda row: row.update(session_id="other"))
    assert not (tmp_path / "session-other.json").exists()


def test_rename_trims_and_validates_title(store, tmp_path):
    _seed(store, tmp_path, "s1")
    renamed = store.rename(tmp_path, "s1", "  Interview practice  ")
    assert renamed["session_title"] == "Interview practice"
    assert store.load(tmp_path, "s1")["session_title"] == "Interview practice"
    with pytest.raises(ValueError, match="empty"):
        store.rename(tmp_path, "s1", "   ")


def test_now_iso_is_utc_seconds():
    stamp = now_iso()
    assert stamp.endswith("+00:00")
    assert "." not in stamp
