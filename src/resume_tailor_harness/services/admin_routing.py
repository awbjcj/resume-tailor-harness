"""Deployment-level subscription-routing configuration use case."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from resume_tailor_harness.config import RouteMode, Settings
from resume_tailor_harness.llm_routing import (
    ROUTE_MODE_FIELDS,
    SUB2API_BASE_URL_FIELDS,
    SUB2API_KEY_FIELDS,
    EffectiveMode,
    RouteConfigError,
    effective_mode,
    subscription_base_url,
    validate_base_url,
)
from resume_tailor_harness.services.env_config import write_env_updates

BODY_TO_SETTING = {
    "base_url": "sub2api_base_url",
    **{
        f"{provider}_base_url": field
        for provider, field in SUB2API_BASE_URL_FIELDS.items()
    },
    **{f"{provider}_key": field for provider, field in SUB2API_KEY_FIELDS.items()},
    **{field: field for field in ROUTE_MODE_FIELDS.values()},
}


@dataclass(frozen=True)
class RoutingKeyState:
    is_set: bool
    hint: str | None


@dataclass(frozen=True)
class ProviderRoutingState:
    provider: str
    route_mode: RouteMode
    effective_mode: EffectiveMode | None
    configuration_error: str | None
    base_url: str
    effective_base_url: str | None
    key: RoutingKeyState


@dataclass(frozen=True)
class RoutingState:
    base_url: str
    providers: tuple[ProviderRoutingState, ...]


def routing_state(settings: Settings) -> RoutingState:
    providers: list[ProviderRoutingState] = []
    for provider, key_field in SUB2API_KEY_FIELDS.items():
        error = None
        resolved = None
        resolved_base_url = None
        try:
            resolved = effective_mode(provider, settings)
            resolved_base_url = subscription_base_url(provider, settings) or None
        except RouteConfigError as exc:
            error = str(exc)
        value = str(getattr(settings, key_field) or "")
        provider_base_url = str(
            getattr(settings, SUB2API_BASE_URL_FIELDS[provider]) or ""
        )
        providers.append(
            ProviderRoutingState(
                provider=provider,
                route_mode=getattr(settings, ROUTE_MODE_FIELDS[provider]),
                effective_mode=resolved,
                configuration_error=error,
                base_url=provider_base_url,
                effective_base_url=resolved_base_url,
                key=RoutingKeyState(
                    is_set=bool(value),
                    hint=value[-4:] if len(value) >= 8 else None,
                ),
            )
        )
    return RoutingState(settings.sub2api_base_url, tuple(providers))


def update_routing_settings(
    current: Settings,
    provided: Mapping[str, object],
    env_path: Path,
) -> Settings:
    candidate = current.model_copy(
        update={
            BODY_TO_SETTING[field]: value or "" for field, value in provided.items()
        }
    )
    errors: list[str] = []
    try:
        validate_base_url(candidate.sub2api_base_url, "SUB2API_BASE_URL")
    except RouteConfigError as exc:
        errors.append(str(exc))
    for provider, base_url_field in SUB2API_BASE_URL_FIELDS.items():
        provider_url_error = False
        try:
            validate_base_url(
                str(getattr(candidate, base_url_field) or ""),
                base_url_field.upper(),
            )
        except RouteConfigError as exc:
            errors.append(str(exc))
            provider_url_error = True
        if provider_url_error:
            continue
        try:
            effective_mode(provider, candidate)
        except RouteConfigError as exc:
            message = str(exc)
            if message not in errors:
                errors.append(message)
    if errors:
        raise RouteConfigError("; ".join(errors))
    updates = {
        BODY_TO_SETTING[field].upper(): str(value or "")
        for field, value in provided.items()
    }
    return write_env_updates(updates, env_path)
