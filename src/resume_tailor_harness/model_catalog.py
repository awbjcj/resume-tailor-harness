"""Current general-purpose text models and upgrades for saved model IDs."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from resume_tailor_harness.config import Settings

ModelTier = Literal["cheap", "mid", "premium"]
TIERS: tuple[ModelTier, ...] = ("cheap", "mid", "premium")

_EFFORT = ("low", "medium", "high", "xhigh", "max")
_GEMINI_EFFORT = ("low", "medium", "high")
_DEEPSEEK_EFFORT = ("none", "low", "high", "max")


@dataclass(frozen=True)
class ModelCatalogEntry:
    id: str
    label: str
    reasoning_efforts: tuple[str, ...] = ()
    tiers: tuple[ModelTier, ...] = ()


MODEL_CATALOG: dict[str, list[ModelCatalogEntry]] = {
    "anthropic": [
        ModelCatalogEntry("claude-haiku-5-5", "Claude Haiku 5.5", _EFFORT, ("cheap",)),
        ModelCatalogEntry("claude-sonnet-5-5", "Claude Sonnet 5.5", _EFFORT, ("mid",)),
        ModelCatalogEntry("claude-opus-5-5", "Claude Opus 5.5", _EFFORT, ("premium",)),
    ],
    "openai": [
        ModelCatalogEntry(
            "openai:gpt-6-luna", "GPT-6 Luna", ("none", *_EFFORT), ("cheap",)
        ),
        ModelCatalogEntry("openai:gpt-6.2-sol", "GPT-6.2 Sol", _EFFORT, ("mid",)),
        ModelCatalogEntry(
            "openai:gpt-6.2-astra", "GPT-6.2 Astra", _EFFORT, ("premium",)
        ),
    ],
    "gemini": [
        ModelCatalogEntry(
            "gemini:gemini-4-hydrogen",
            "Gemini 4 Hydrogen",
            (*_GEMINI_EFFORT, "xhigh"),
            ("cheap",),
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-neon",
            "Gemini 4 Neon",
            (*_GEMINI_EFFORT, "xhigh"),
            ("mid",),
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-carbon", "Gemini 4 Carbon", _GEMINI_EFFORT, ("premium",)
        ),
    ],
    "deepseek": [
        ModelCatalogEntry(
            "deepseek:deepseek-flash",
            "DeepSeek V4.1 Flash",
            _DEEPSEEK_EFFORT,
            ("cheap",),
        ),
        ModelCatalogEntry(
            "deepseek:deepseek-v4-pro",
            "DeepSeek V4 Pro",
            _DEEPSEEK_EFFORT,
            ("mid", "premium"),
        ),
    ],
}

# Older gateway deployments may only expose the Flash and Carbon tiers.
_ANTIGRAVITY_FLASH = ModelCatalogEntry(
    "gemini:gemini-3.8-flash", "Gemini 3.8 Flash", _GEMINI_EFFORT
)
_ANTIGRAVITY_DEFAULT_IDS = frozenset({"gemini-3.8-flash", "gemini-4-carbon"})

_RETIRED_MODELS = {
    "claude-haiku-4-5",
    "claude-haiku-4-5-20251001",
    "claude-sonnet-5",
    "claude-opus-4-8",
    "claude-opus-5",
    "openai:gpt-5.4-mini",
    "openai:gpt-5.5",
    "openai:gpt-5.5-pro",
    "openai:gpt-5.6-luna",
    "openai:gpt-5.6-terra",
    "openai:gpt-5.6-sol",
    "openai:gpt-6-astra",
    "openai:gpt-6-sol",
    "openai:gpt-6.1-terra",
    "openai:gpt-6.1-sol",
    "gemini:gemini-3.1-flash-lite",
    "gemini:gemini-3.5-flash-lite",
    "gemini:gemini-3.5-flash",
    "gemini:gemini-3.6-flash",
    "gemini:gemini-3.7-flash",
    "gemini:gemini-3.8-flash",
    "gemini:gemini-3.1-pro-preview",
    "gemini:gemini-4-argon",
    "deepseek:deepseek-chat",
    "deepseek:deepseek-reasoner",
    "deepseek:deepseek-v4-flash",
    "deepseek:deepseek-v4-flash-vision-exp",
}

# Explicit model clients and custom endpoints can still name older API models.
# Keep their wire vocabulary separate from the selectable catalog.
_LEGACY_EFFORTS = {
    "openai:gpt-5.4-mini": ("none", *_EFFORT[:-1]),
    "openai:gpt-5.5": ("none", *_EFFORT[:-1]),
    "openai:gpt-5.5-pro": ("medium", "high", "xhigh"),
    "openai:gpt-5.6-luna": ("none", *_EFFORT),
    "openai:gpt-5.6-terra": ("none", *_EFFORT),
    "openai:gpt-5.6-sol": ("none", *_EFFORT),
    "openai:gpt-6-astra": _EFFORT,
    "openai:gpt-6-sol": ("none", *_EFFORT),
    "openai:gpt-6.1-terra": ("none", *_EFFORT),
    "openai:gpt-6.1-sol": _EFFORT,
    "gemini:gemini-3.1-flash-lite": _GEMINI_EFFORT,
    "gemini:gemini-3.1-pro-preview": _GEMINI_EFFORT,
    "gemini:gemini-3.5-flash-lite": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.5-flash": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.6-flash": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.7-flash": _GEMINI_EFFORT,
    "gemini:gemini-4-argon": _GEMINI_EFFORT,
    "claude-sonnet-5": _EFFORT,
    "claude-opus-4-8": _EFFORT,
    "claude-opus-5": _EFFORT,
    "deepseek:deepseek-v4-flash": _DEEPSEEK_EFFORT,
    "deepseek:deepseek-v4-flash-vision-exp": _DEEPSEEK_EFFORT,
}


def model_catalog_for(provider: str, settings: Settings) -> list[ModelCatalogEntry]:
    entries = MODEL_CATALOG[provider]
    if provider != "gemini":
        return entries

    from resume_tailor_harness.llm_routing import (
        RouteConfigError,
        effective_mode,
        gemini_antigravity_base_url,
        gemini_antigravity_model_ids,
        subscription_base_url,
        subscription_key,
    )

    try:
        if effective_mode(provider, settings) != "subscription":
            return entries
        base_url = gemini_antigravity_base_url(
            subscription_base_url(provider, settings)
        )
    except RouteConfigError:
        return entries
    if not base_url:
        return entries

    ids = gemini_antigravity_model_ids(base_url, subscription_key(provider, settings))
    if ids is None:
        ids = _ANTIGRAVITY_DEFAULT_IDS
    available = [entry for entry in entries if entry.id.removeprefix("gemini:") in ids]
    if _ANTIGRAVITY_FLASH.id.removeprefix("gemini:") in ids:
        native_tiers = {tier for entry in available for tier in entry.tiers}
        flash_tiers = tuple(
            tier for tier in ("cheap", "mid") if tier not in native_tiers
        )
        if flash_tiers:
            available.append(replace(_ANTIGRAVITY_FLASH, tiers=flash_tiers))
    return available


def catalog_entry(model_id: str) -> ModelCatalogEntry | None:
    return next(
        (
            entry
            for entries in MODEL_CATALOG.values()
            for entry in entries
            if entry.id == model_id
        ),
        _ANTIGRAVITY_FLASH if model_id == _ANTIGRAVITY_FLASH.id else None,
    )


def model_reasoning_efforts(model_id: str) -> tuple[str, ...]:
    entry = catalog_entry(model_id)
    return entry.reasoning_efforts if entry else _LEGACY_EFFORTS.get(model_id, ())


def upgrade_model_id(model_id: str, settings: Settings, tier: ModelTier) -> str:
    lookup_id = (
        model_id.removeprefix("anthropic:")
        if model_id.startswith("anthropic:claude-")
        else model_id
    )
    if lookup_id not in _RETIRED_MODELS:
        return model_id
    provider = model_id.partition(":")[0] if ":" in model_id else "anthropic"
    entries = model_catalog_for(provider, settings)
    if not entries:
        entries = MODEL_CATALOG[provider]
    return next((entry.id for entry in entries if tier in entry.tiers), entries[0].id)
