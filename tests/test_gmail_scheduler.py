import asyncio
from concurrent.futures import Executor, Future
from pathlib import Path
from types import SimpleNamespace

from resume_tailor_harness.api.runs.manager import RunManager
from resume_tailor_harness.db import init_db, make_engine
from resume_tailor_harness.gmail.scheduler import tick


class InlineExecutor(Executor):
    def submit(self, fn, *args, **kwargs):
        future: Future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001
            future.set_exception(exc)
        return future


def _state(tmp_path: Path) -> SimpleNamespace:
    engine = make_engine("sqlite://")
    init_db(engine)
    return SimpleNamespace(
        system_engine=None,
        engine_registry=None,
        settings=None,
        template_config_dir=Path("config"),
        data_dir=tmp_path,
        run_manager=RunManager(root=tmp_path / "runs", executor=InlineExecutor()),
        engine=engine,
    )


def test_tick_skips_when_no_token(tmp_path):
    state = _state(tmp_path)
    result = asyncio.run(tick(state, work=lambda engine, reporter: {"pending": 0}))
    assert result == {}


def test_tick_includes_custom_mailbox_without_gmail_token(tmp_path):
    state = _state(tmp_path)
    (tmp_path / "mailbox_connections.json").write_text("{}", encoding="utf-8")
    calls = []

    def work(engine, reporter, **kwargs):
        reporter.begin(1, "fake")
        calls.append(engine)
        return {"pending": 0}

    result = asyncio.run(tick(state, work=work))
    assert "local" in result and calls == [state.engine]


def test_tick_runs_local_sync_when_token_exists(tmp_path):
    state = _state(tmp_path)
    (tmp_path / "gmail_mcp_token.json").write_text("{}", encoding="utf-8")
    calls = []

    def fake_work(engine, reporter, **kwargs):
        reporter.begin(1, "fake")
        calls.append(engine)
        reporter.step(1)
        return {"pending": 0, "reminders": 0}

    result = asyncio.run(tick(state, work=fake_work))
    assert "local" in result
    snapshot = state.run_manager.get(result["local"])
    assert snapshot is not None and snapshot.state.value == "done"
    assert calls == [state.engine]


def test_tick_isolates_a_failing_user(tmp_path):
    state = _state(tmp_path)
    (tmp_path / "gmail_mcp_token.json").write_text("{}", encoding="utf-8")

    def failing_work(engine, reporter, **kwargs):
        reporter.begin(1, "fake")
        raise RuntimeError("boom")

    result = asyncio.run(tick(state, work=failing_work))
    snapshot = state.run_manager.get(result["local"])
    assert snapshot is not None and snapshot.state.value == "error"


def test_tick_stops_rescheduling_a_revoked_token(tmp_path, monkeypatch):
    import json
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from resume_tailor_harness.gmail.mcp_transport import connect, AccessPurpose
    from resume_tailor_harness.config import Settings

    state = _state(tmp_path)
    (tmp_path / "gmail_mcp_token.json").write_text(
        json.dumps(
            {
                "token": "expired",
                "refresh_token": "revoked",
                "client_id": "cid",
                "client_secret": "secret",
                "expiry": "2000-01-01T00:00:00Z",
            }
        )
    )

    def refresh(*_):
        raise RefreshError("revoked", {"error": "invalid_grant"})

    monkeypatch.setattr(Credentials, "refresh", refresh)

    def work(_engine, _reporter, *, data_dir):
        with connect(data_dir, _engine, Settings(), AccessPurpose.SCHEDULED_SYNC):
            pass
        return {"pending": 0}

    first = asyncio.run(tick(state, work=work))
    snapshot = state.run_manager.get(first["local"])
    assert snapshot is not None and snapshot.error_code == "GMAIL_NOT_CONNECTED"
    assert asyncio.run(tick(state, work=work)) == {}
