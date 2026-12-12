"""Keep offline tests independent of developer accounts and local configuration.

Tests may opt into features with explicit settings and mocked transports.
Embedding tests pass their own provider. Other taxonomy lookups exercise the
lexical fallback without making a live embeddings request.
"""

import os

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
