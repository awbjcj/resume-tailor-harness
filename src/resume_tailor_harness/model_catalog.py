"""Current general-purpose text models and upgrades for saved model IDs."""

from __future__ import annotations

from dataclasses import dataclass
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
    level: ModelTier | None = None
    # Some providers reuse a starter when they lack a model at another level.
    fallback_for: ModelTier | None = None

    @property
    def tiers(self) -> tuple[ModelTier, ...]:
        """Picker choices include neighboring levels without changing starters."""
        if self.level == "cheap":
            return ("cheap", "mid")
        if self.level == "premium":
            return ("mid", "premium")
        return TIERS if self.level == "mid" else ()


def preferred_model(entries: list[ModelCatalogEntry], tier: ModelTier) -> str:
    """Prefer a native starter, then an adjacent model on restricted routes."""
    for entry in entries:
        if entry.level == tier:
            return entry.id
    for entry in entries:
        if entry.fallback_for == tier:
            return entry.id
    return next((entry.id for entry in entries if tier in entry.tiers), entries[0].id)


MODEL_CATALOG: dict[str, list[ModelCatalogEntry]] = {
    "anthropic": [
        ModelCatalogEntry("claude-haiku-5-5", "Claude Haiku 5.5", _EFFORT, "cheap"),
        ModelCatalogEntry("claude-sonnet-5-6", "Claude Sonnet 5.6", _EFFORT, "mid"),
        ModelCatalogEntry("claude-opus-5-6", "Claude Opus 5.6", _EFFORT, "premium"),
    ],
    "openai": [
        ModelCatalogEntry(
            "openai:gpt-6-luna", "GPT-6 Luna", ("none", *_EFFORT), "cheap"
        ),
        ModelCatalogEntry("openai:gpt-6.2-sol", "GPT-6.2 Sol", _EFFORT, "mid"),
        ModelCatalogEntry(
            "openai:gpt-6.1-terra", "GPT-6.1 Terra", ("none", *_EFFORT), "mid"
        ),
        ModelCatalogEntry(
            "openai:gpt-6.3-astra", "GPT-6.3 Astra", _EFFORT, "premium"
        ),
    ],
    "gemini": [
        ModelCatalogEntry(
            "gemini:gemini-4-hydrogen",
            "Gemini 4 Hydrogen",
            (*_GEMINI_EFFORT, "xhigh"),
            "cheap",
        ),
        ModelCatalogEntry(
            "gemini:gemini-helium",
            "Gemini Helium",
            ("minimal", *_GEMINI_EFFORT, "xhigh"),
            "cheap",
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-neon",
            "Gemini 4 Neon",
            (*_GEMINI_EFFORT, "xhigh"),
            "mid",
        ),
        ModelCatalogEntry(
            "gemini:gemini-4-carbon", "Gemini 4 Carbon", _GEMINI_EFFORT, "premium"
        ),
    ],
    "deepseek": [
        ModelCatalogEntry(
            "deepseek:deepseek-flash",
            "DeepSeek V4.1 Flash 1214",
            _DEEPSEEK_EFFORT,
            "cheap",
        ),
        ModelCatalogEntry(
            "deepseek:deepseek-v4-pro",
            "DeepSeek V4 Pro 0813",
            _DEEPSEEK_EFFORT,
            "mid",
            fallback_for="premium",
        ),
    ],
}

# Older gateway deployments may only expose the Flash and Carbon tiers.
_ANTIGRAVITY_FLASH = ModelCatalogEntry(
    "gemini:gemini-3.8-flash", "Gemini 3.8 Flash", _GEMINI_EFFORT, "cheap", fallback_for="mid"
)
_ANTIGRAVITY_DEFAULT_IDS = frozenset({"gemini-3.8-flash", "gemini-4-carbon"})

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
    "openai:gpt-6.1-sol": _EFFORT,
    "openai:gpt-6.2-astra": _EFFORT,
    "gemini:gemini-3.1-flash-lite": _GEMINI_EFFORT,
    "gemini:gemini-3.1-pro-preview": _GEMINI_EFFORT,
    "gemini:gemini-3.5-flash-lite": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.5-flash": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.6-flash": ("minimal", *_GEMINI_EFFORT),
    "gemini:gemini-3.7-flash": _GEMINI_EFFORT,
    "gemini:gemini-4-argon": _GEMINI_EFFORT,
    "claude-sonnet-5-5": _EFFORT,
    "claude-opus-5-5": _EFFORT,
    "claude-sonnet-5": _EFFORT,
    "claude-opus-4-8": _EFFORT,
    "claude-opus-5": _EFFORT,
    "deepseek:deepseek-v4-flash": _DEEPSEEK_EFFORT,
    "deepseek:deepseek-v4-flash-vision-exp": _DEEPSEEK_EFFORT,
}

# These aliases have a direct successor regardless of the configured tier.
_REPLACEMENTS = {
    "claude-sonnet-5-5": "claude-sonnet-5-6",
    "claude-opus-5-5": "claude-opus-5-6",
    "deepseek:deepseek-v4-flash": "deepseek:deepseek-flash",
    "deepseek:deepseek-v4-flash-vision-exp": "deepseek:deepseek-flash",
}

_RETIRED_MODELS = {
    *_LEGACY_EFFORTS,
    "claude-haiku-4-5",
    "claude-haiku-4-5-20251001",
    _ANTIGRAVITY_FLASH.id,
    "deepseek:deepseek-chat",
    "deepseek:deepseek-reasoner",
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
        levels = {entry.level for entry in available}
        if "cheap" not in levels or "mid" not in levels:
            available.append(_ANTIGRAVITY_FLASH)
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
    if lookup_id in _REPLACEMENTS:
        return _REPLACEMENTS[lookup_id]
    if lookup_id not in _RETIRED_MODELS:
        return model_id
    provider = model_id.partition(":")[0] if ":" in model_id else "anthropic"
    entries = model_catalog_for(provider, settings)
    # A legacy gateway fallback may still be an explicit picker choice.
    if any(entry.id == lookup_id and tier in entry.tiers for entry in entries):
        return model_id
    return preferred_model(entries or MODEL_CATALOG[provider], tier)
