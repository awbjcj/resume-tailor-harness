import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from resume_tailor_harness.api.app import create_app
from resume_tailor_harness.gmail import agent_auth, auth as gmail_auth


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


class _FakeFlow:
    """Stands in for google_auth_oauthlib Flow in both connect and callback.

    Models the real object's scope plumbing rather than hard-coding a result:
    ``credentials`` reads ``oauth2session.scope`` exactly as
    ``credentials_from_session`` does, so a caller that fails to reconcile the
    granted scope is visible here instead of being papered over.
    Scope *validation* is not modelled — that lives inside oauthlib and is
    covered against the real stack in ``test_gmail_oauth_scope.py``.
    """

    def __init__(self, granted: list[str] | None = None):
        self.fetched_code = None
        self._granted = gmail_auth.GMAIL_SCOPES if granted is None else granted
        self.oauth2session = SimpleNamespace(scope=list(gmail_auth.GMAIL_SCOPES))

    def authorization_url(self, **kwargs):
        return (
            f"https://accounts.google.com/o/oauth2/auth?state={kwargs['state']}",
            kwargs["state"],
        )

    def fetch_token(self, code: str):
        self.fetched_code = code
        self.oauth2session.token = {"scope": list(self._granted)}

    @property
    def credentials(self):
        scopes = self.oauth2session.scope
        return SimpleNamespace(
            to_json=lambda: json.dumps(
                {
                    "token": "t",
                    "refresh_token": "r",
                    "client_id": "cid",
                    "client_secret": "cs",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "scopes": scopes,
                    "expiry": "2099-01-01T00:00:00Z",
                }
            )
        )


def _patch_flow(monkeypatch):
    from resume_tailor_harness.api.routers import gmail as gmail_router

    flow = _FakeFlow()
    monkeypatch.setattr(
        gmail_router, "_build_flow", lambda settings, redirect_uri: flow
    )
    return flow


def test_build_flow_disables_pkce():
    """Connect and callback build separate Flow objects, so a PKCE code_verifier
    generated at connect cannot survive to the callback's token exchange. For a
    confidential web client (client_secret) PKCE must be off, else Google rejects
    with invalid_grant 'Missing code verifier'."""
    from resume_tailor_harness.api.routers.gmail import _build_flow
    from resume_tailor_harness.config import Settings

    settings = Settings(workspace_agent_oauth_client_id="cid", workspace_agent_oauth_client_secret="cs")
    flow = _build_flow(settings, "https://example.test/api/gmail/callback")

    assert flow.autogenerate_code_verifier is False
    url, _state = flow.authorization_url(state="s")
    assert "code_challenge" not in url


def test_connect_requires_client(client):
    response = client.get("/api/gmail/connect")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "GMAIL_CLIENT_MISSING"


def test_connect_callback_status_disconnect_cycle(client, monkeypatch):
    _patch_flow(monkeypatch)
    monkeypatch.setattr("httpx.post", lambda *args, **kwargs: SimpleNamespace(raise_for_status=lambda: None))
    app = client.app
    app.state.settings = app.state.settings.model_copy(
        update={"workspace_agent_oauth_client_id": "cid", "workspace_agent_oauth_client_secret": "cs"}
    )

    connected = client.get("/api/gmail/connect")
    assert connected.status_code == 200
    auth_url = connected.json()["authUrl"]
    state = auth_url.split("state=", 1)[1]

    callback = client.get(
        f"/api/gmail/callback?code=abc&state={state}", follow_redirects=False
    )
    assert callback.status_code == 307
    assert callback.headers["location"] == "/settings/notifications?gmail=connected"

    status = client.get("/api/gmail/status")
    assert status.status_code == 200
    body = status.json()
    assert body["connected"] is True
    assert body["draftCapable"] is True

    gone = client.delete("/api/gmail/token")
    assert gone.status_code == 200
    assert gone.json()["connected"] is False


def test_automation_is_off_until_explicitly_enabled_and_disconnect_revokes_it(client, monkeypatch):
    from resume_tailor_harness.gmail.errors import GmailNotConnected


    endpoint = "/api/gmail/automation"
    enable = {"autoApplyRejections": True}
    assert client.get("/api/gmail/status").json()["autoApplyRejections"] is False

    def unconnected(*_):
        raise GmailNotConnected("Connect Gmail first")

    monkeypatch.setattr(agent_auth, "credentials", unconnected)
    assert client.put(endpoint, json=enable).json()["error"]["code"] == "GMAIL_NOT_CONNECTED"
    assert client.put(endpoint, json={"autoApplyRejections": "false"}).status_code == 422

    monkeypatch.setattr(
        agent_auth, "credentials", lambda *_: SimpleNamespace(scopes=[], token=None, account="test")
    )
    assert client.put(endpoint, json=enable).json() == enable
    assert client.get("/api/gmail/status").json()["autoApplyRejections"] is True
    assert client.delete("/api/gmail/token").status_code == 200
    assert client.get("/api/gmail/status").json()["autoApplyRejections"] is False


def test_callback_rejects_forged_state(client, monkeypatch):
    _patch_flow(monkeypatch)
    response = client.get(
        "/api/gmail/callback?code=abc&state=forged", follow_redirects=False
    )
    assert response.status_code == 307
    assert response.headers["location"] == "/settings/notifications?gmail=invalid"


def test_callback_denied_by_user(client):
    response = client.get(
        "/api/gmail/callback?error=access_denied&state=x", follow_redirects=False
    )
    assert response.status_code == 307
    assert response.headers["location"] == "/settings/notifications?gmail=denied"


def test_status_refresh_outage_returns_retryable_error(client, monkeypatch):
    from resume_tailor_harness.gmail.errors import GmailApiError

    def unavailable(*_):
        raise GmailApiError(
            "Google is temporarily unreachable. Try syncing again later."
        )

    monkeypatch.setattr(agent_auth, "credentials", unavailable)
    response = client.get("/api/gmail/status")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "GMAIL_API_ERROR"


@pytest.mark.parametrize("body", [None, {"reviewCleared": True}])
def test_manual_sync_passes_workspace_directory(client, monkeypatch, body):
    from unittest.mock import Mock
    from resume_tailor_harness.services import gmail_sync
    from resume_tailor_harness.api.routers import runs

    checked_paths = []
    monkeypatch.setattr(
        agent_auth,
        "credentials",
        lambda path, *_: checked_paths.append(path) or object(),
    )
    sync = Mock(return_value={"pending": 0})
    monkeypatch.setattr(gmail_sync, "run_gmail_sync", sync)

    def launch_inline(_manager, _kind, work, **_):
        work(Mock())
        raise runs.ApiException(409, "TEST_COMPLETE", "Completed inline")

    monkeypatch.setattr(runs, "launch", launch_inline)
    response = client.post("/api/gmail/sync", json=body)
    assert response.json()["error"]["code"] == "TEST_COMPLETE"
    assert sync.call_args.kwargs["data_dir"] == checked_paths[0]
    assert sync.call_args.kwargs["review_cleared"] is bool(body)
    assert checked_paths[0] == client.app.state.data_dir


def test_manual_sync_approval_is_per_request_and_resumes_the_run(client, monkeypatch):
    from time import monotonic, sleep

    from resume_tailor_harness.gmail.mcp_transport import ReadApproval
    from resume_tailor_harness.services import gmail_sync

    monkeypatch.setattr(agent_auth, "credentials", lambda *_: object())

    def sync(_engine, _reporter, *, approve_read, **_):
        return {"selected": [
            approve_read(ReadApproval(tool, "Continue?", "Synthetic preview", (("ALLOW_ONCE", "Allow once"),)))
            for tool in ("get_thread", "get_message")
        ]}

    monkeypatch.setattr(gmail_sync, "run_gmail_sync", sync)
    launched = client.post("/api/gmail/sync")
    assert launched.status_code == 202
    run_id = launched.json()["runId"]
    path = f"/api/gmail/sync/{run_id}/approval"

    def wait_for(get_value):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            if value := get_value():
                return value
            sleep(0.02)
        pytest.fail("Gmail sync did not progress")

    try:
        response = wait_for(lambda: r if (r := client.get(path)).json() else None)
        first = response.json()
        assert response.headers["Cache-Control"] == "no-store"
        assert first["tool"] == "get_thread"
        assert set(first) == {"id", "title", "message", "tool", "choices"}
        body = {"approvalId": first["id"], "choice": "ALLOW_ONCE"}
        assert client.post(path, json={**body, "choice": "ALLOW_TOOL_ALWAYS"}).status_code == 409
        assert client.post(path, json=body).status_code == 204
        second = wait_for(lambda: client.get(path).json())
        assert second["tool"] == "get_message"
        assert client.post(path, json=body).status_code == 409
        assert client.post(path, json={**body, "approvalId": second["id"]}).status_code == 204

        def terminal():
            run = client.get(f"/api/runs/{run_id}").json()
            return run if run["state"] in {"done", "error", "cancelled"} else None

        assert wait_for(terminal)["result"] == {"selected": ["ALLOW_ONCE", "ALLOW_ONCE"]}
        assert client.get(path).json() is None
    finally:
        client.post(f"/api/runs/{run_id}/cancel")


def test_disconnect_removes_token_during_refresh_outage(client, monkeypatch):
    from unittest.mock import Mock
    from resume_tailor_harness.gmail.errors import GmailApiError

    path = agent_auth.token_path(client.app.state.data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    monkeypatch.setattr(gmail_auth, "_load_credentials", Mock(side_effect=GmailApiError("offline")))
    response = client.delete("/api/gmail/token")
    assert response.status_code == 200
    assert response.json()["connected"] is False
    assert not path.exists()
