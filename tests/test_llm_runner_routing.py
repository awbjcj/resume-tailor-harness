from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from agno.models.message import Message

from resume_tailor_harness.config import Settings
from resume_tailor_harness.llm_runner import (
    AgentRunner,
    build_model,
    build_search_equipped,
    model_access_available,
    refresh_agent_api_key,
)
from resume_tailor_harness.tenancy.context import UserContext, use_context
from resume_tailor_harness.tenancy.spend import SpendDecision
from resume_tailor_harness.tenancy.workspace import WorkspacePaths

GATEWAY = "https://sub2api.example.com"
DIRECT_OPENAI = "https://direct-openai.example/v1"
DIRECT_ANTHROPIC = "https://direct-anthropic.example"


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def _context(tmp_path, settings: Settings) -> UserContext:
    return UserContext(
        user_id="abc123def456",
        username="alice",
        role="user",
        paths=WorkspacePaths(tmp_path / "users" / "abc123def456"),
        settings=settings,
        engine=None,
        system_engine=None,
        own_key_providers=frozenset(),
        platform_provider_keys={},
        user_provider_keys={},
    )


@pytest.mark.parametrize("search", [None, "native", "tool"])
def test_explicit_settings_apply_to_reasoning_as_well_as_routing(search):
    settings = _settings(
        openai_api_key="oai-direct",
        premium_model="openai:gpt-6.2-astra",
        premium_reasoning_effort="xhigh",
    )
    if search is None:
        model = build_model(settings.premium_model, reasoning=True, settings=settings)
    else:
        model, _ = build_search_equipped(
            settings.premium_model,
            mode=search,
            reasoning=True,
            settings=settings,
            tool_search=object(),
        )
    assert model.api_key == "oai-direct"
    assert model.reasoning == {"effort": "xhigh"}
    assert model.id == "gpt-6.3-astra"


def test_build_model_keeps_each_gateway_key_and_endpoint_together():
    settings = _settings(
        sub2api_base_url=GATEWAY,
        sub2api_anthropic_key="ant-sub",
        sub2api_openai_key="oai-sub",
        sub2api_gemini_key="gem-sub",
        sub2api_deepseek_key="deep-sub",
    )

    anthropic = build_model("claude-sonnet-5", settings=settings)
    openai = build_model("openai:gpt-5.6-terra", settings=settings)
    gemini = build_model("gemini:gemini-3.6-flash", settings=settings)
    deepseek = build_model("deepseek:deepseek-v4-flash", settings=settings)

    assert (anthropic.api_key, anthropic.client_params["base_url"]) == (
        "ant-sub",
        GATEWAY,
    )
    assert (openai.api_key, openai.base_url) == ("oai-sub", f"{GATEWAY}/v1")
    assert (gemini.api_key, gemini.client_params["http_options"]["base_url"]) == (
        "gem-sub",
        GATEWAY,
    )
    assert (deepseek.api_key, deepseek.base_url) == ("deep-sub", f"{GATEWAY}/v1")


def test_build_model_routes_each_provider_to_its_own_sub2api_base_url_and_token():
    settings = _settings(
        sub2api_anthropic_base_url="https://ant.sub2api.example.com",
        sub2api_anthropic_key="ant-sub",
        sub2api_openai_base_url="https://oai.sub2api.example.com",
        sub2api_openai_key="oai-sub",
        sub2api_gemini_base_url="https://gem.sub2api.example.com",
        sub2api_gemini_key="gem-sub",
        sub2api_deepseek_base_url="https://ds.sub2api.example.com",
        sub2api_deepseek_key="deep-sub",
    )

    anthropic = build_model("claude-sonnet-5", settings=settings)
    openai = build_model("openai:gpt-5.6-terra", settings=settings)
    gemini = build_model("gemini:gemini-3.6-flash", settings=settings)
    deepseek = build_model("deepseek:deepseek-v4-flash", settings=settings)

    assert (anthropic.api_key, anthropic.client_params["base_url"]) == (
        "ant-sub",
        "https://ant.sub2api.example.com",
    )
    assert (openai.api_key, openai.base_url) == (
        "oai-sub",
        "https://oai.sub2api.example.com/v1",
    )
    assert (gemini.api_key, gemini.client_params["http_options"]["base_url"]) == (
        "gem-sub",
        "https://gem.sub2api.example.com",
    )
    assert (deepseek.api_key, deepseek.base_url) == (
        "deep-sub",
        "https://ds.sub2api.example.com/v1",
    )


@pytest.mark.parametrize("version_suffix", ["", "/v1beta/"])
@pytest.mark.parametrize(
    ("model_id", "effort", "wire_level"),
    [
        ("gemini-3.1-pro-preview", "medium", "MEDIUM"),
        ("gemini-3.6-flash", "minimal", "LOW"),
    ],
)
def test_gemini_antigravity_sends_public_model_id_and_native_thinking(
    monkeypatch, version_suffix, model_id, effort, wire_level
):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setattr(
        "resume_tailor_harness.llm_runner._configured_model_option",
        lambda *_: effort,
    )
    settings = _settings(
        sub2api_gemini_base_url=f"{GATEWAY}/proxy/antigravity{version_suffix}",
        sub2api_gemini_key="gem-sub",
    )
    model = build_model(f"gemini:{model_id}", reasoning=True, settings=settings)

    def respond(request):
        assert (
            request.url.path
            == f"/proxy/antigravity/v1beta/models/{model_id}:generateContent"
        )
        assert request.headers["x-goog-api-key"] == "gem-sub"
        config = json.loads(request.content)["generationConfig"]
        assert config["thinkingConfig"]["thinkingLevel"] == wire_level
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "ready"}]}}],
            },
        )

    model.client_params["http_options"]["client_args"] = {
        "transport": httpx.MockTransport(respond),
    }
    with model.get_client():
        result = model.invoke(
            [Message(role="user", content="Test")], Message(role="assistant")
        )
        assert result.content == "ready"


def test_refresh_restores_gemini_api_options_when_leaving_antigravity(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1")
    settings = _settings(
        sub2api_gemini_base_url=f"{GATEWAY}/antigravity/v1beta",
        sub2api_gemini_key="gem-sub",
    )
    model = build_model("gemini:gemini-3.8-flash", settings=settings)
    direct_settings = _settings(gemini_api_key="gem-direct", gemini_route_mode="api")
    context = _context(tmp_path, direct_settings)
    context.platform_provider_keys["gemini"] = "gem-direct"

    with use_context(context):
        refresh_agent_api_key(SimpleNamespace(model=model), settings=direct_settings)

    assert model.api_key == "gem-direct"
    assert "api_version" not in model.client_params["http_options"]
    assert "base_url" not in model.client_params["http_options"]
    assert model.id == "gemini-3.8-flash"


def test_api_mode_keeps_direct_keys_and_endpoints_together():
    settings = _settings(
        openai_api_key="oai-direct",
        openai_base_url=DIRECT_OPENAI,
        anthropic_api_key="ant-direct",
        anthropic_base_url=DIRECT_ANTHROPIC,
        sub2api_base_url=GATEWAY,
        sub2api_openai_key="oai-sub",
        sub2api_anthropic_key="ant-sub",
        openai_route_mode="api",
        anthropic_route_mode="api",
    )

    openai = build_model("openai:gpt-5.6-terra", settings=settings)
    anthropic = build_model("claude-sonnet-5", settings=settings)

    assert (openai.api_key, openai.base_url) == ("oai-direct", DIRECT_OPENAI)
    assert (anthropic.api_key, anthropic.client_params["base_url"]) == (
        "ant-direct",
        DIRECT_ANTHROPIC,
    )


def test_search_builder_uses_the_same_route_as_the_normal_builder():
    settings = _settings(sub2api_base_url=GATEWAY, sub2api_openai_key="oai-sub")

    model, tools = build_search_equipped(
        "openai:gpt-5.6-terra", mode="native", settings=settings
    )

    assert (model.api_key, model.base_url) == ("oai-sub", f"{GATEWAY}/v1")
    assert tools == [{"type": "web_search"}]


def test_tool_search_reuses_the_exact_anthropic_route_decision():
    settings = _settings(sub2api_base_url=GATEWAY, sub2api_anthropic_key="ant-sub")

    model, tools = build_search_equipped(
        "claude-sonnet-5",
        mode="tool",
        settings=settings,
        tool_search=object(),
    )

    assert model.api_key == "ant-sub"
    assert model.client_params["base_url"] == GATEWAY
    assert len(tools) == 1


def test_api_pin_does_not_claim_subscription_only_access():
    settings = _settings(
        sub2api_base_url=GATEWAY,
        sub2api_anthropic_key="ant-sub",
        anthropic_route_mode="api",
    )

    assert model_access_available("claude-sonnet-5", settings=settings) is False


def test_subscription_route_is_available_without_any_direct_api_key():
    settings = _settings(
        sub2api_base_url=GATEWAY,
        sub2api_anthropic_key="ant-sub",
    )

    assert model_access_available("claude-sonnet-5", settings=settings) is True


def test_refresh_moves_a_reused_agent_key_and_endpoint_together(tmp_path):
    settings = _settings(sub2api_base_url=GATEWAY, sub2api_anthropic_key="ant-sub")
    model = SimpleNamespace(
        id="claude-sonnet-5",
        provider="Anthropic",
        api_key="old",
        client_params={"timeout": 30},
        client=object(),
        async_client=object(),
    )

    with use_context(_context(tmp_path, settings)):
        refresh_agent_api_key(SimpleNamespace(model=model), settings=settings)

    assert model.api_key == "ant-sub"
    assert model.client_params == {"timeout": 30, "base_url": GATEWAY}
    assert model.client is None
    assert model.async_client is None


def test_refresh_restores_deepseek_direct_default_after_gateway_is_disabled(tmp_path):
    gateway_settings = _settings(
        sub2api_base_url=GATEWAY,
        sub2api_deepseek_key="deep-sub",
    )
    direct_settings = _settings(
        deepseek_api_key="deep-direct",
        deepseek_route_mode="api",
    )
    model = build_model("deepseek:deepseek-v4-flash", settings=gateway_settings)
    context = _context(tmp_path, direct_settings)
    context.platform_provider_keys["deepseek"] = "deep-direct"

    with use_context(context):
        refresh_agent_api_key(SimpleNamespace(model=model), settings=direct_settings)

    assert model.api_key == "deep-direct"
    assert model.base_url == "https://api.deepseek.com"


def test_agent_runner_applies_endpoint_and_key_from_the_same_decision():
    model = build_model(
        "claude-sonnet-5",
        settings=_settings(sub2api_base_url=GATEWAY, sub2api_anthropic_key="ant-sub"),
    )
    runner = AgentRunner(SimpleNamespace(model=model))

    runner._apply_locked(
        model,
        SpendDecision(
            api_key="ant-direct",
            own_key=False,
            provider="anthropic",
            model="claude-sonnet-5",
            reason="shared",
            base_url=None,
        ),
    )

    assert model.api_key == "ant-direct"
    assert not model.client_params or "base_url" not in model.client_params
