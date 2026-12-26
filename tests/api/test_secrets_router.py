"""Secrets are write-only: GET exposes status+hint, never values."""

import pytest
from fastapi.testclient import TestClient

from resume_tailor_harness.api.app import create_app


@pytest.fixture()
def env_file(tmp_path):
    p = tmp_path / ".env"
    p.write_text(
        "ANTHROPIC_API_KEY=sk-ant-test-abcd1234\nUNMANAGED=keepme\nSOME_FLAG=\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture()
def client(tmp_path, env_file):
    app = create_app(
        db_url="sqlite://", config_dir=tmp_path / "config", env_path=env_file
    )
    with TestClient(app) as c:
        yield c


def test_secrets_redact_write_refresh_and_clear_without_losing_other_keys(
    client, env_file
):
    body = client.get("/api/secrets").json()
    by_key = {row["key"]: row for row in body}
    assert by_key["anthropicApiKey"]["isSet"] is True
    assert by_key["anthropicApiKey"]["hint"] == "1234"
    assert by_key["openaiApiKey"]["isSet"] is False
    assert by_key["openaiApiKey"]["hint"] is None
    dumped = str(body)
    assert "sk-ant-test-abcd1234" not in dumped

    resp = client.put("/api/secrets", json={"openaiApiKey": "sk-oai-xyz98765"})
    assert resp.status_code == 200
    text = env_file.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-oai-xyz98765" in text
    assert "ANTHROPIC_API_KEY=sk-ant-test-abcd1234" in text  # untouched
    assert "UNMANAGED=keepme" in text  # unmanaged keys survive
    assert "SOME_FLAG=" in text

    client.put("/api/secrets", json={"anthropicApiKey": "sk-ant-new-key-5678"})
    from resume_tailor_harness.api.deps import get_settings_dep

    app = client.app
    assert (
        app.dependency_overrides[get_settings_dep]().anthropic_api_key
        == "sk-ant-new-key-5678"
    )

    client.put("/api/secrets", json={"anthropicApiKey": None})
    body = client.get("/api/secrets").json()
    by_key = {row["key"]: row for row in body}
    assert by_key["anthropicApiKey"]["isSet"] is False


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/secrets", {"openaiApiKey": "private-value\r\nsecond-line"}),
        ("/api/secrets", {"openaiApiKey": ["private-value"]}),
        ("/api/config/models", {"midModel": "openai:private-value\u2028second-line"}),
    ],
)
def test_rejected_env_values_are_private_and_leave_settings_untouched(client, env_file, path, body):
    before = env_file.read_bytes()
    response = client.put(path, json=body)
    assert response.status_code == 422
    assert "private-value" not in response.text
    assert env_file.read_bytes() == before


def test_models_defaults_round_trip_and_partial_update_preserve_other_fields(client):
    body = client.get("/api/config/models").json()
    assert "cheapModel" in body and body["cheapModel"]  # defaults visible
    assert body["midModel"] == "openai:gpt-6.2-sol"
    put = client.put(
        "/api/config/models",
        json={
            "cheapModel": "claude-haiku-4-5-20251001",
            "midModel": "claude-sonnet-5",
            "premiumModel": "claude-opus-4-8",
            "midReasoningEffort": "low",
        },
    )
    assert put.status_code == 200
    assert put.json()["midModel"] == "claude-sonnet-5-6"
    assert client.get("/api/config/models").json()["midModel"] == "claude-sonnet-5-6"
    assert client.get("/api/config/models").json()["midReasoningEffort"] == "low"

    put = client.put(
        "/api/config/models",
        json={
            "cheapModel": "custom-cheap-non-default",
            "midModel": "openai:gpt-4.1",
            "premiumModel": "custom-premium-non-default",
            "midReasoningEffort": None,
        },
    )
    assert put.status_code == 200, put.text
    put = client.put("/api/config/models", json={"midModel": "gemini:custom"})
    assert put.status_code == 200
    body = client.get("/api/config/models").json()
    assert body["midModel"] == "gemini:custom"
    assert (
        body["cheapModel"] == "custom-cheap-non-default"
    )  # untouched by the partial PUT
    assert (
        body["premiumModel"] == "custom-premium-non-default"
    )  # untouched by the partial PUT


def test_model_catalog_keys_labels_and_capabilities(client):
    body = client.get("/api/config/models/catalog").json()
    by_provider = {row["provider"]: row for row in body}
    assert by_provider["anthropic"]["hasKey"] is True  # env_file sets this key
    assert by_provider["openai"]["hasKey"] is False
    assert {"anthropic", "openai", "gemini", "deepseek"} == set(by_provider)

    economy = ["cheap", "mid"]
    balanced = ["cheap", "mid", "premium"]
    advanced = ["mid", "premium"]
    expected = {
        "claude-haiku-5-5": economy,
        "claude-sonnet-5-6": balanced,
        "claude-opus-5-6": advanced,
        "openai:gpt-6-luna": economy,
        "openai:gpt-6.1-terra": balanced,
        "openai:gpt-6.2-sol": balanced,
        "openai:gpt-6.3-astra": advanced,
        "gemini:gemini-4-hydrogen": economy,
        "gemini:gemini-helium": economy,
        "gemini:gemini-4-neon": balanced,
        "gemini:gemini-4-carbon": advanced,
        "deepseek:deepseek-flash": economy,
        "deepseek:deepseek-v4-pro": balanced,
    }
    models = {m["id"]: m for row in body for m in row["models"]}
    assert {key: m["tiers"] for key, m in models.items()} == expected
    assert all(m["label"] and m["supportsReasoning"] for m in models.values())
    assert all(m["supportsNativeSearch"] for m in models.values())
    assert len(models) == sum(len(row["models"]) for row in body)
    assert "1214" in models["deepseek:deepseek-flash"]["label"]
    assert models["openai:gpt-6.1-terra"]["reasoningEfforts"] == [
        "none", "low", "medium", "high", "xhigh", "max"
    ]
    assert models["gemini:gemini-helium"]["reasoningEfforts"] == [
        "minimal", "low", "medium", "high", "xhigh"
    ]
    assert models["gemini:gemini-4-carbon"]["reasoningEfforts"] == ["low", "medium", "high"]
    assert models["deepseek:deepseek-flash"]["reasoningEfforts"] == ["none", "low", "high", "max"]


def test_cross_tier_selections_and_family_upgrades_round_trip(client):
    draft = {
        "cheapModel": "anthropic:claude-sonnet-5-5",
        "cheapReasoningEffort": "max",
        "midModel": "claude-opus-5-5",
        "midReasoningEffort": "low",
        "premiumModel": "openai:gpt-6.1-terra",
        "premiumReasoningEffort": "none",
    }
    expected = {**draft, "cheapModel": "claude-sonnet-5-6", "midModel": "claude-opus-5-6"}
    assert client.put("/api/config/models", json=draft).json() == expected
    assert client.get("/api/config/models").json() == expected
    assert client.put(
        "/api/config/models",
        json={"midModel": "deepseek:deepseek-v4-flash", "midReasoningEffort": "none"},
    ).json()["midModel"] == "deepseek:deepseek-flash"


def test_catalog_keeps_other_providers_usable_when_one_route_is_incomplete(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "GEMINI_ROUTE_MODE=subscription\nOPENAI_API_KEY=offline-key\n",
        encoding="utf-8",
    )
    app = create_app(app_mode="local", env_path=env, data_dir=tmp_path / "data")
    with TestClient(app) as client:
        response = client.get("/api/config/models/catalog")
        assert response.status_code == 200
        providers = {row["provider"]: row for row in response.json()}
        assert providers["gemini"]["hasKey"] is False
        assert providers["openai"]["hasKey"] is True


def test_put_models_rejects_capabilities_the_selected_model_does_not_support(client):
    response = client.put(
        "/api/config/models",
        json={
            "cheapModel": "gemini:gemini-4-hydrogen",
            "cheapReasoningEffort": "minimal",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNSUPPORTED_MODEL_SETTING"


@pytest.mark.parametrize(
    "saved,expected",
    [
        ("anthropic:claude-opus-5-5", "claude-opus-5-6"),
        ("anthropic:claude-opus-5", "claude-opus-5-6"),
        ("openai:gpt-6.2-astra", "openai:gpt-6.3-astra"),
    ],
)
def test_saved_tier_models_upgrade_for_api_and_runtime(tmp_path, saved, expected):
    env = tmp_path / ".env"
    env.write_text(
        "MID_MODEL=openai:gpt-6.1-terra\nMID_REASONING_EFFORT=none\n"
        f"PREMIUM_MODEL={saved}\nPREMIUM_REASONING_EFFORT=high\n",
        encoding="utf-8",
    )
    app = create_app(app_mode="local", env_path=env, data_dir=tmp_path / "data")
    with TestClient(app) as client:
        workspace_env = app.state.default_context.paths.secrets_env
        workspace_env.write_text(
            "CHEAP_MODEL=gemini:gemini-3.5-flash-lite\nCHEAP_REASONING_EFFORT=minimal\n",
            encoding="utf-8",
        )
        # Reload the workspace from its persisted configuration.
        assert client.put("/api/secrets", json={"geminiApiKey": "test-gemini-key"}).status_code == 200
        assert client.get("/api/config/models").json() == {
            "cheapModel": "gemini:gemini-4-hydrogen",
            "cheapReasoningEffort": None,
            "midModel": "openai:gpt-6.1-terra",
            "midReasoningEffort": "none",
            "premiumModel": expected,
            "premiumReasoningEffort": "high",
        }
        assert app.state.default_context.settings.cheap_model == "gemini:gemini-4-hydrogen"
        assert app.state.default_context.settings.premium_model == expected
        response = client.put("/api/config/models", json={"premiumModel": saved})
        assert response.status_code == 200
        assert f"PREMIUM_MODEL={expected}\n" in workspace_env.read_text(encoding="utf-8")


@pytest.mark.parametrize("platform_key", ["", "platform-openai-test-key"])
def test_local_workspace_secret_changes_apply_without_restart(tmp_path, platform_key):
    env = tmp_path / ".env"
    env.write_text(
        f"OPENAI_API_KEY={platform_key}\n"
        "OPENAI_BASE_URL=https://platform.example.com/v1\n"
        "CHEAP_MODEL=openai:gpt-4.1\n",
        encoding="utf-8",
    )
    app = create_app(
        app_mode="local",
        env_path=env,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
    )
    with TestClient(app) as client:
        original_env = env.read_text(encoding="utf-8")
        for key in ("workspace-openai-test-key", "replacement-openai-test-key", None):
            previous = app.state.default_context
            previous.spend_decisions["openai:gpt-4.1"] = object()
            previous.selected_model_own_keys["openai:gpt-4.1"] = False

            response = client.put("/api/secrets", json={"openaiApiKey": key})
            assert response.status_code == 200
            refreshed = app.state.default_context
            assert refreshed is not previous
            assert refreshed.spend_decisions == {}
            assert refreshed.selected_model_own_keys == {}
            catalog = client.get("/api/config/models/catalog").json()
            openai = next(row for row in catalog if row["provider"] == "openai")
            assert openai["hasKey"] is bool(key or platform_key)
            assert client.get("/api/setup/status").json()["secrets"][
                "anyLlmKey"
            ] is bool(key or platform_key)

            assert refreshed.settings.openai_api_key == (key or platform_key)
            assert (
                refreshed.settings.openai_base_url == "https://platform.example.com/v1"
            )
            assert refreshed.settings.cheap_model == "openai:gpt-4.1"
            assert refreshed.platform_provider_keys == (
                {"openai": platform_key} if platform_key else {}
            )
            assert refreshed.user_provider_keys == ({"openai": key} if key else {})
            assert app.state.settings.openai_api_key == platform_key
            assert env.read_text(encoding="utf-8") == original_env
            assert client.get("/api/auth/me").json()["authRequired"] is False


def test_catalog_limits_custom_endpoint_to_its_model_until_a_native_key_is_added(
    tmp_path,
):
    env = tmp_path / ".env"
    env.touch()
    app = create_app(app_mode="local", env_path=env, data_dir=tmp_path / "data")
    with TestClient(app) as client:
        app.state.default_context.paths.secrets_env.write_text(
            "LOCAL_LLM_PROVIDER=openai\n"
            "LOCAL_LLM_MODEL=gpt-6-luna\n"
            "LOCAL_LLM_BASE_URL=http://127.0.0.1:9001/v1\n"
            "LOCAL_LLM_API_KEY=test-key\n",
            encoding="utf-8",
        )

        def catalog_after(change):
            assert client.put("/api/secrets", json=change).status_code == 200
            catalog = client.get("/api/config/models/catalog").json()
            provider = next(row for row in catalog if row["provider"] == "openai")
            assert provider["hasKey"] is True
            return {model["id"]: model["available"] for model in provider["models"]}

        available = catalog_after({"githubToken": "test-token"})
        assert len(available) > 1
        assert {key for key, value in available.items() if value} == {
            "openai:gpt-6-luna"
        }
        assert all(catalog_after({"openaiApiKey": "native-test-key"}).values())
        assert catalog_after({"openaiApiKey": None}) == available


def test_local_workspace_model_changes_apply_without_restart(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=platform-test-key\n", encoding="utf-8")
    app = create_app(
        app_mode="local",
        env_path=env,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
    )
    with TestClient(app) as client:
        for effort in ("low", None):
            response = client.put(
                "/api/config/models",
                json={"midModel": "openai:gpt-5.5", "midReasoningEffort": effort},
            )
            assert response.status_code == 200
            settings = app.state.default_context.settings
            assert settings.mid_model == "openai:gpt-6.2-sol"
            assert settings.mid_reasoning_effort == effort
            assert settings.openai_api_key == "platform-test-key"


@pytest.mark.parametrize(
    "model,effort", [("gpt-5.6-terra", "none"), ("gpt-6.2-astra", "max")]
)
def test_save_models_preserves_legacy_reasoning_for_local_custom_endpoint(
    tmp_path, model, effort
):
    legacy_id = f"openai:{model}"
    env = tmp_path / ".env"
    env.touch()
    app = create_app(app_mode="local", env_path=env, data_dir=tmp_path / "data")
    with TestClient(app) as client:
        workspace_env = app.state.default_context.paths.secrets_env
        workspace_env.write_text(
            "LOCAL_LLM_PROVIDER=openai\n"
            f"LOCAL_LLM_MODEL={model}\n"
            "LOCAL_LLM_BASE_URL=http://127.0.0.1:9001/v1\n"
            "LOCAL_LLM_API_KEY=test-key\n"
            f"MID_MODEL={legacy_id}\n"
            f"MID_REASONING_EFFORT={effort}\n",
            encoding="utf-8",
        )
        refreshed = client.put("/api/secrets", json={"githubToken": "test-token"})
        assert refreshed.status_code == 200
        before = client.get("/api/config/models").json()
        assert before["midModel"] == legacy_id
        assert before["midReasoningEffort"] == effort

        # Settings submits the whole draft, including this unchanged mid tier.
        draft = {
            **before,
            "premiumModel": "gemini:gemini-4-carbon",
            "premiumReasoningEffort": "high",
        }
        assert before["premiumModel"] != draft["premiumModel"]
        saved = client.put("/api/config/models", json=draft)
        assert saved.status_code == 200, saved.text
        assert saved.json() == draft
        assert client.get("/api/config/models").json() == draft

        invalid = client.put(
            "/api/config/models", json={**draft, "midReasoningEffort": "minimal"}
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "UNSUPPORTED_MODEL_SETTING"
        assert client.get("/api/config/models").json() == draft
        catalog = client.get("/api/config/models/catalog").json()
        assert all(
            model["id"] != legacy_id
            for provider in catalog
            for model in provider["models"]
        )
