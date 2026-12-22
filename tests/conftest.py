"""Keep offline tests independent of developer accounts and local configuration.

Tests may opt into features with explicit settings and mocked transports.
Embedding tests pass their own provider. Other taxonomy lookups exercise the
lexical fallback without making a live embeddings request.
"""

import os
from pathlib import Path

import pytest

import resume_tailor_harness.taxonomy.embeddings as embeddings
from resume_tailor_harness.config import Settings, env_settings


_SETTING_NAMES = {name.upper() for name in Settings.model_fields} | {
    "DOMAINS_PER_CATEGORY_CAP",  # legacy alias
}


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    """Never route an offline test through a developer's account.

    Passing _env_file=None still reads the process environment. An SDK may
    also load the local .env into the worker during a test. Keep explicit
    fixture files and values set by the test itself working.
    """
    for name in tuple(os.environ):
        if name.upper() in _SETTING_NAMES:
            monkeypatch.delenv(name)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    env_settings.cache_clear()
    try:
        yield
    finally:
        env_settings.cache_clear()


@pytest.fixture(autouse=True)
def _offline_embedding_provider(monkeypatch):
    monkeypatch.setattr(embeddings, "_provider_from_settings", lambda: None)


# Register API fixtures on the common tests collector. Pytest can collect
# tests/api twice for interleaved file arguments (api, unit, api), leaving
# the second collector without the nested conftest's fixtures or safeguards.
@pytest.fixture(autouse=True)
def _isolate_api(request, monkeypatch, _isolate_settings):
    if not request.path.is_relative_to(Path(__file__).parent / "api"):
        return

    from resume_tailor_harness.api import app as app_module
    from resume_tailor_harness.api.runs.manager import RunManager

    # Snapshot the isolated settings unless create_app gets its own env_path.
    isolated_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setattr(app_module, "get_settings", lambda: isolated_settings)

    # Startup sweeps old runs. create_app always passes root, even for the
    # real data/runs default. Redirect only that path and respect test roots.
    tmp_path = request.getfixturevalue("tmp_path")
    unisolated_default = Path("data") / "runs"

    def factory(*args, **kwargs):
        if kwargs.get("root") == unisolated_default:
            kwargs["root"] = tmp_path / "runs"
        return RunManager(*args, **kwargs)

    monkeypatch.setattr(app_module, "RunManager", factory)


@pytest.fixture
def mu_app(tmp_path):
    from resume_tailor_harness.api.app import create_app
    from resume_tailor_harness.api.auth import hash_password
    from resume_tailor_harness.api.password_policy import NullBreachChecker
    from resume_tailor_harness.mail.mailer import NullMailer

    env = tmp_path / ".env"
    env.write_text(
        "AUTH_USERNAME=owner\n"
        f"AUTH_PASSWORD_HASH={hash_password('owner-password', iterations=1000)}\n"
        "SESSION_SECRET=test-session-secret\n",
        encoding="utf-8",
    )
    application = create_app(
        db_url=f"sqlite:///{(tmp_path / 'data' / 'ignored.db').as_posix()}",
        app_mode="hosted",
        env_path=env,
        data_dir=tmp_path / "data",
        runs_root=tmp_path / "legacy-runs",
        config_dir=tmp_path / "templates",
    )
    application.state.mailer = NullMailer()
    application.state.breach_checker = NullBreachChecker()
    return application


@pytest.fixture
def mu_client(mu_app):
    from fastapi.testclient import TestClient

    with TestClient(mu_app, base_url="https://testserver") as client:
        yield client
