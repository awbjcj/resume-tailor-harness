"""Where each provider's LLM traffic goes: the subscription gateway, or its API.

A sub2api deployment fronts every provider at one origin, speaking each one's
**native wire format** at its own path -- ``/v1/messages`` for Anthropic,
``/v1/responses`` for OpenAI-compatible traffic, ``/v1beta/models/*`` for
Gemini. It also accepts the API key from whichever header that provider's SDK
already sends (``Authorization: Bearer``, ``x-api-key``, or
``x-goog-api-key``), so routing a call needs no custom headers and no request
rewriting -- only a different ``base_url`` and a different key.

That is the whole feature: one origin, one key per provider, and a per-provider
mode. This module owns the config vocabulary; ``tenancy.spend.SpendGate`` owns
the decision (so "which key?" keeps a single answer, per ADR-0009), and
``llm_runner.build_model`` owns the per-SDK plumbing.

**The fallback is configuration, not a branch.** A provider with no gateway key
-- DeepSeek and Gemini today -- resolves to its direct API key under the
default ``auto`` mode. Nothing in the call path special-cases a provider name.
"""

from __future__ import annotations

from functools import lru_cache
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

import httpx

from resume_tailor_harness.config import RouteMode, Settings
from resume_tailor_harness.provider_registry import PROVIDER_SPECS

__all__ = [
    "DIRECT_API_BASE_URL_FIELDS",
    "ROUTE_MODE_FIELDS",
    "SUB2API_BASE_URL_FIELDS",
    "SUB2API_KEY_FIELDS",
    "EffectiveMode",
    "RouteConfigError",
    "direct_api_base_url",
    "effective_mode",
    "gateway_origin",
    "provider_sdk_base_url",
    "route_mode",
    "subscription_base_url",
    "subscription_configured",
    "subscription_key",
    "validate_base_url",
]

EffectiveMode = Literal["subscription", "api"]


class RouteConfigError(RuntimeError):
    """Routing config that cannot be honoured as written.

    Raised rather than degraded on purpose. Silently falling back to the direct
    provider API is the one failure mode this feature exists to prevent: it
    turns a typo in an env var into per-token billing that looks exactly like
    success, and the bill is the only signal.
    """


# provider -> Settings field. These maps are the single enumeration of the
# routing vocabulary; the admin API derives its env-var names from them.
SUB2API_BASE_URL_FIELDS = {
    spec.id: spec.subscription_base_url_field for spec in PROVIDER_SPECS
}
SUB2API_KEY_FIELDS = {spec.id: spec.subscription_key_field for spec in PROVIDER_SPECS}

DIRECT_API_BASE_URL_FIELDS = {
    spec.id: spec.direct_base_url_field
    for spec in PROVIDER_SPECS
    if spec.direct_base_url_field is not None
}

_DIRECT_API_BASE_URL_DEFAULTS = {
    spec.id: spec.default_direct_base_url
    for spec in PROVIDER_SPECS
    if spec.default_direct_base_url is not None
}

ROUTE_MODE_FIELDS = {spec.id: spec.route_mode_field for spec in PROVIDER_SPECS}


def validate_base_url(raw_value: str, setting_name: str) -> str:
    """Return a validated HTTP(S) base URL without a trailing slash."""

    raw = (raw_value or "").strip().rstrip("/")
    if not raw:
        return ""
    message = f"{setting_name} must be an absolute HTTP(S) URL without credentials, a query, or a fragment"
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        raise RouteConfigError(message) from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port == 0
        or any(c.isspace() or not c.isprintable() for c in raw)
        or any(c in raw for c in "?#\\")
    ):
        raise RouteConfigError(message)
    return raw


def provider_sdk_base_url(provider: str, origin: str | None) -> str | None:
    """Adapt a deployment endpoint or gateway origin to the provider SDK."""
    if not origin:
        return None
    normalized = origin.rstrip("/")
    if provider in {"openai", "deepseek"} and not normalized.endswith("/v1"):
        return f"{normalized}/v1"
    return normalized


def gemini_antigravity_base_url(base_url: str | None) -> str | None:
    """Recognize the dedicated gateway route and leave its version to the SDK."""
    if not base_url:
        return None
    base = base_url.rstrip("/")
    path = urlsplit(base).path
    if path.endswith("/antigravity/v1beta"):
        return base.removesuffix("/v1beta")
    return base if path.endswith("/antigravity") else None


def gemini_antigravity_model_ids(base_url: str, key: str) -> frozenset[str] | None:
    """Read the public IDs for this deployment-owned gateway key's group."""
    return _read_antigravity_models(base_url, key, int(monotonic() // 60))


@lru_cache(maxsize=16)
def _read_antigravity_models(
    base_url: str, key: str, _minute: int
) -> frozenset[str] | None:
    try:
        response = httpx.get(
            f"{base_url}/v1beta/models",
            headers={"x-goog-api-key": key},
            follow_redirects=False,
            timeout=3.0,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return None
    names: set[str] = set()
    for model in models:
        name = model.get("name") if isinstance(model, dict) else None
        if not isinstance(name, str) or not name.startswith("models/"):
            return None
        names.add(name.removeprefix("models/"))
    return frozenset(names)


def _origin(settings: Settings) -> str:
    """The configured gateway origin, validated, without a trailing slash.

    Returns ``""`` when unset. A path prefix is allowed (sub2api behind a
    reverse proxy at ``/sub2api``); credentials, query, and fragment are not,
    because none of them survive being concatenated with an SDK's own path.
    """
    return validate_base_url(settings.sub2api_base_url, "SUB2API_BASE_URL")


def direct_api_base_url(provider: str, settings: Settings) -> str | None:
    """The direct provider endpoint, kept separate from the gateway origin.

    OpenAI and Anthropic SDKs also read their base URLs from process environment
    variables. Returning an explicit value here prevents those implicit SDK
    defaults from crossing the selected route's key/endpoint boundary.
    """

    field = DIRECT_API_BASE_URL_FIELDS.get(provider)
    if field is None:
        return None
    configured = str(getattr(settings, field, "") or "")
    raw = configured or _DIRECT_API_BASE_URL_DEFAULTS[provider]
    return validate_base_url(raw, field.upper())


def subscription_base_url(provider: str, settings: Settings) -> str:
    """The validated gateway origin for ``provider``, falling back to ``SUB2API_BASE_URL``."""
    field = SUB2API_BASE_URL_FIELDS.get(provider)
    if field:
        provider_raw = str(getattr(settings, field, "") or "")
        if provider_raw.strip():
            return validate_base_url(provider_raw, field.upper())
    return _origin(settings)


def subscription_key(provider: str, settings: Settings) -> str:
    """The gateway key configured for ``provider``, or ``""``."""
    field = SUB2API_KEY_FIELDS.get(provider)
    return str(getattr(settings, field, "") or "") if field else ""


def route_mode(provider: str, settings: Settings) -> RouteMode:
    """The configured (unresolved) mode for ``provider``."""
    field = ROUTE_MODE_FIELDS.get(provider)
    return getattr(settings, field, "auto") if field else "auto"


def subscription_configured(provider: str, settings: Settings) -> bool:
    """Whether ``provider`` has everything it needs to route to the gateway."""
    return bool(subscription_base_url(provider, settings)) and bool(
        subscription_key(provider, settings)
    )


def effective_mode(provider: str, settings: Settings) -> EffectiveMode:
    """Resolve ``auto`` against what is actually configured.

    ``subscription`` and ``api`` are an admin's explicit instruction and are
    honoured literally -- ``subscription`` raises when it cannot be satisfied
    rather than quietly reverting to the metered API.

    ``auto`` degrades to ``api`` when the provider has no gateway key, which is
    what makes DeepSeek and Gemini work today with no code path of their own.
    It still raises when a key is configured but the origin is missing, because
    that combination has no honest reading: someone set up a subscription
    credential and gave it nowhere to go.
    """
    mode = route_mode(provider, settings)
    if mode == "api":
        direct_api_base_url(provider, settings)
        return "api"

    origin = subscription_base_url(provider, settings)
    key = subscription_key(provider, settings)

    if mode == "subscription":
        if not origin:
            raise RouteConfigError(
                f"{provider} is pinned to subscription mode but SUB2API_BASE_URL is unset"
            )
        if not key:
            raise RouteConfigError(
                f"{provider} is pinned to subscription mode but "
                f"{SUB2API_KEY_FIELDS[provider].upper()} is unset"
            )
        return "subscription"

    if key and not origin:
        raise RouteConfigError(
            f"{SUB2API_KEY_FIELDS[provider].upper()} is set but SUB2API_BASE_URL "
            "is unset, so there is nowhere to send the call"
        )
    if key:
        return "subscription"
    direct_api_base_url(provider, settings)
    return "api"


def gateway_origin(settings: Settings, provider: str | None = None) -> str | None:
    """The validated gateway origin for ``provider`` (or default), or ``None`` when unset.

    Provider SDK path spelling deliberately lives in ``llm_runner``'s provider
    seam. The spend decision carries this single validated routing value next
    to its credential; the seam adapts it without re-reading configuration.
    """
    origin = (
        subscription_base_url(provider, settings)
        if provider is not None
        else _origin(settings)
    )
    return origin or None
