"""The one seam that resolves key selection and budget policy for a phase.

Before this module, the same five facts — the user row, shared-key eligibility,
the active rate, the remaining allowance, the platform cap — were derived
independently in three places on **every** LLM call:

* ``resolve_api_key`` → ``shared_key_available`` (asking "which key?")
* ``enforce_agent_budget`` (asking "may I spend?")
* ``record_call`` → ``charge_shared_cost`` (settling)

That is a shallow interface over an expensive implementation: the caller says
"give me a key" and pays for a full policy evaluation, then says "may I spend"
and pays for it again. Measured, it cost 22.2 SQLite statements and one
exclusive ``BEGIN IMMEDIATE`` per call, all of it synchronous and all of it on
the event loop that the concurrent fan-out shares.

The gate owns credential, endpoint and budget decisions together. Shadow-mode
phases retain the legacy bounded cache; cost enforcement rechecks authoritative
eligibility for each call so another request's spend or entitlement change is
immediately visible. Administrators remain exempt from member allowances, but
all platform funding (including subscription gateway keys) obeys the platform
cap. BYOK remains separate from deployment-owned subscription credentials.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from resume_tailor_harness.config import Settings
from resume_tailor_harness.llm_routing import (
    gemini_antigravity_base_url,
    provider_sdk_base_url,
)
from resume_tailor_harness.tenancy.context import UserContext, current_context
from resume_tailor_harness.tenancy.costs import (
    OPENAI_DECISIONS_RATE_MODEL,
    OPENAI_REALTIME_TTS_AUDIO_RATE_MODEL,
    OPENAI_REALTIME_TTS_MODEL,
    has_active_rate,
)
from resume_tailor_harness.tenancy.limits import (
    DEFAULT_WEEKLY_TOKEN_BUDGET,
    BudgetExceededError,
    CostRateUnavailableError,
    global_weekly_usage,
    resolve_limit,
    system_default,
    weekly_usage,
)
from resume_tailor_harness.tenancy.quotas import (
    DEFAULT_GLOBAL_MONTHLY_COST_QUOTA_MICROS,
    CostQuotaExceededError,
    GlobalCostQuotaExceededError,
    QuotaSnapshot,
    charge_shared_cost,
    global_monthly_cost,
)
from resume_tailor_harness.tenancy.system_db import User

__all__ = [
    "SpendDecision",
    "SpendGate",
    "invalidate_spend_decisions",
]


@dataclass(frozen=True)
class SpendDecision:
    """Which key funds this call, where it is sent, and why."""

    api_key: str = field(repr=False)
    own_key: bool
    provider: str
    model: str
    reason: str
    # The selected route's endpoint. OpenAI and Anthropic direct calls carry an
    # explicit provider URL; subscription calls carry the gateway origin. It is
    # resolved beside the credential so the two cannot come from different
    # evaluations of the same config (ADR-0009).
    base_url: str | None = None
    exact_base_url: bool = False

    @property
    def sdk_base_url(self) -> str | None:
        # A workspace endpoint is already a complete API base path.
        if self.exact_base_url:
            return self.base_url
        if self.provider == "gemini" and self.reason == "subscription":
            antigravity = gemini_antigravity_base_url(self.base_url)
            if antigravity:
                return antigravity
        return provider_sdk_base_url(self.provider, self.base_url)


@dataclass
class _CachedDecision:
    """One resolved decision, its fatal error, and its remaining headroom."""

    stamped: float
    decision: SpendDecision
    fatal: RuntimeError | None
    headroom: float | None
    unit: str = "weighted"


def _settled(decision: SpendDecision) -> _CachedDecision:
    """A decision no shared budget governs: unbounded, never fatal."""
    return _CachedDecision(time.monotonic(), decision, None, None)


def invalidate_spend_decisions(context: UserContext | None = None) -> None:
    """Force the next ``open`` to re-derive policy from the database.

    Called when a charge exhausts an allowance: the cached decision said this
    user could spend, and it is now wrong, so waiting out the TTL would let the
    rest of a fan-out through on a budget that is already gone.
    """
    active = context or current_context()
    if active is not None:
        active.spend_decisions.clear()


def _settings_provider_key(settings: Settings, provider: str) -> str:
    return {
        "anthropic": settings.anthropic_api_key,
        "openai": settings.openai_api_key,
        "gemini": settings.gemini_api_key,
        "deepseek": settings.deepseek_api_key,
    }.get(provider, "")


def _direct_decision(
    api_key: str,
    own_key: bool,
    provider: str,
    model: str,
    reason: str,
    settings: Settings,
) -> SpendDecision:
    """Pair a direct-provider credential with its explicit API endpoint."""

    from resume_tailor_harness.llm_routing import direct_api_base_url

    return SpendDecision(
        api_key=api_key,
        own_key=own_key,
        provider=provider,
        model=model,
        reason=reason,
        base_url=direct_api_base_url(provider, settings),
    )


def _subscription_decision(
    provider: str, model: str, settings: Settings
) -> SpendDecision | None:
    """The gateway decision for ``provider``, or ``None`` to use its API.

    Checked ahead of every key source because a subscription is not a *cheaper*
    key, it is a different endpoint: once a provider is on the gateway, the
    platform and per-user API keys are not merely lower priority, they are
    wrong -- sending an ``sk-ant-`` key to sub2api authenticates nothing.

    Gateway credentials belong to the platform. Hosted member allowance is
    independent of the upstream provider's flat-rate commercial arrangement.
    """
    from resume_tailor_harness.llm_routing import (
        effective_mode,
        gateway_origin,
        subscription_key,
    )

    if effective_mode(provider, settings) != "subscription":
        return None
    return SpendDecision(
        api_key=subscription_key(provider, settings),
        own_key=False,
        provider=provider,
        model=model,
        reason="subscription",
        base_url=gateway_origin(settings, provider),
    )


@dataclass(frozen=True)
class _SharedVerdict:
    """Whether shared funding is available, and how much of it is left.

    The headroom is what makes the cached decision *exact* rather than merely
    time-bounded. A TTL alone says "this was true 12 seconds ago"; headroom
    says "and it stays true for another N units of spend". Recording usage
    decrements it, so the call that actually exhausts a budget is the call that
    invalidates the decision — no fan-out overshoots a budget just because it
    started inside the window.
    """

    denial: RuntimeError | None
    headroom: float | None  # None = unbounded
    unit: str  # "weighted" (shadow) or "micros" (enforce)


def _evaluate_shared(
    context: UserContext,
    provider: str,
    model: str,
    *,
    now: datetime | None,
) -> _SharedVerdict:
    """Derive shared-funding eligibility, its error, and its headroom at once.

    One evaluation produces the boolean ``shared_key_available`` returns and
    the typed error ``enforce_agent_budget`` raises. Deriving them separately
    is what made the pair cost twice; deriving them together is what makes the
    pair honest, because they can no longer disagree.
    """
    engine = context.system_engine
    enforcing = context.settings.cost_quota_enforcement == "enforce"
    unit = "micros" if enforcing else "weighted"
    if engine is None:
        return _SharedVerdict(None, None, unit)

    with Session(engine) as session:
        user = session.get(User, context.user_id)
        if user is not None and not user.shared_key_access:
            return _SharedVerdict(
                BudgetExceededError(
                    "shared platform models are disabled for this account; "
                    "add your own API key"
                ),
                0.0,
                unit,
            )
        override = user.weekly_token_budget if user is not None else None

    bounds: list[float] = []
    if enforcing:
        rate_model = model
        if (
            provider == "openai"
            and model == OPENAI_REALTIME_TTS_MODEL
            and not has_active_rate(
                engine, provider, OPENAI_REALTIME_TTS_AUDIO_RATE_MODEL, now=now
            )
        ):
            rate_model = OPENAI_REALTIME_TTS_AUDIO_RATE_MODEL
        if (
            rate_model != model
            or not model
            or not has_active_rate(engine, provider, model, now=now)
        ):
            return _SharedVerdict(
                CostRateUnavailableError(
                    f"no active cost rate for "
                    f"{provider or 'unknown'}:{rate_model or 'unknown'}"
                ),
                0.0,
                unit,
            )
        if not context.is_admin:
            try:
                snapshot = charge_shared_cost(
                    engine, context.user_id, 0, now=now, preflight=True
                )
            except CostQuotaExceededError as exc:
                return _SharedVerdict(exc, 0.0, unit)
            if snapshot.remaining_micros is not None:
                bounds.append(float(snapshot.remaining_micros))
        global_budget = (
            context.settings.global_monthly_cost_quota_micros
            or DEFAULT_GLOBAL_MONTHLY_COST_QUOTA_MICROS
        )
        if global_budget:
            spent = global_monthly_cost(engine, now=now)
            if spent >= global_budget:
                return _SharedVerdict(
                    GlobalCostQuotaExceededError(
                        "platform monthly cost quota is exhausted"
                    ),
                    0.0,
                    unit,
                )
            bounds.append(float(global_budget - spent))
        return _SharedVerdict(None, min(bounds) if bounds else None, unit)

    # Stage-one compatibility: the weighted-token guard remains the active gate
    # while calls dual-record exact cost.
    if not context.is_admin:
        budget = resolve_limit(
            override,
            system_default(engine, "weekly_token_budget", DEFAULT_WEEKLY_TOKEN_BUDGET),
        )
        if budget:
            spent = weekly_usage(engine, context.user_id, now=now)
            if spent >= budget:
                return _SharedVerdict(
                    BudgetExceededError(
                        f"weekly token budget exhausted "
                        f"({spent:,.0f} of {budget:,} weighted tokens)"
                    ),
                    0.0,
                    unit,
                )
            bounds.append(budget - spent)
    global_budget = context.settings.global_weekly_token_budget
    if global_budget:
        spent = global_weekly_usage(engine, now=now)
        if spent >= global_budget:
            return _SharedVerdict(
                BudgetExceededError("platform weekly token budget is exhausted"),
                0.0,
                unit,
            )
        bounds.append(global_budget - spent)
    return _SharedVerdict(None, min(bounds) if bounds else None, unit)


def _shared_denial(
    context: UserContext,
    provider: str,
    model: str,
    *,
    now: datetime | None,
) -> RuntimeError | None:
    """Why a shared key may not fund this call, or ``None`` if it may."""
    return _evaluate_shared(context, provider, model, now=now).denial


class SpendGate:
    """Resolve key selection plus budget for a phase, and settle its usage.

    Two callers, one derivation. ``select`` answers "which key?" and never
    raises; ``open`` answers "may I spend?" and raises. They used to be
    separate code paths that each paid for a full policy evaluation and could
    silently disagree; now the disagreement is impossible because the same
    evaluation produces both.
    """

    def __init__(self, *, settings: Settings | None = None) -> None:
        self._settings = settings

    # -- resolution ---------------------------------------------------------

    def select(self, model_id: str, *, now: datetime | None = None) -> SpendDecision:
        """Return the key this call would use. Never raises on budget."""
        return self._resolve(model_id, now=now)[0]

    def open_decisions(self) -> SpendDecision:
        """Fund the separately enrolled, direct-only Decisions feature.

        Never consult subscription routing or BYOK fallback. This dedicated
        platform key stays shared funding even if a concurrent call uses BYOK.
        Recheck eligibility on every request, including in shadow mode.
        """
        context = current_context()
        settings = self._settings or (
            context.settings if context else _current_settings()
        )
        if (
            not settings.openai_decisions_enabled
            or not settings.openai_decisions_api_key.strip()
        ):
            raise ValueError("OpenAI Decisions is not configured and enabled")
        if context is not None:
            verdict = _evaluate_shared(
                context, "openai", OPENAI_DECISIONS_RATE_MODEL, now=None
            )
            if verdict.denial is not None:
                raise verdict.denial
        return SpendDecision(
            api_key=settings.openai_decisions_api_key.strip(),
            own_key=False,
            provider="openai",
            model="gpt-6-luna",
            reason="decisions-direct",
            base_url="https://api.openai.com/v1",
        )

    def available(self, model_id: str, *, now: datetime | None = None) -> bool:
        """Whether a call has both a credential and permission to spend."""
        decision, fatal = self._resolve(model_id, now=now)
        return bool(decision.api_key) and fatal is None

    def open(self, model_id: str, *, now: datetime | None = None) -> SpendDecision:
        """Return the funded key for ``model_id``, raising if nothing funds it.

        Enforcement mode checks current eligibility on every call. Shadow mode
        can reuse a decision for ``Settings.spend_gate_ttl_seconds``.
        An explicit ``now`` bypasses the cache: it means a caller is asking
        about a different moment, and a decision made for one moment must not
        answer for another.
        """
        decision, fatal = self._resolve(model_id, now=now)
        if fatal is not None:
            raise fatal
        return decision

    def recheck(
        self,
        provider: str,
        model: str,
        *,
        own_key: bool,
        now: datetime | None = None,
    ) -> None:
        """Revalidate selected funding after admission without changing its route.

        A queued call can outlive its allowance or shared-access permission.
        Check authoritative eligibility even in shadow mode, without selecting
        a BYOK fallback that would relabel an already-bound shared credential.
        """
        context = current_context()
        if context is None or own_key:
            return
        verdict = _evaluate_shared(context, provider, model, now=now)
        if verdict.denial is not None:
            raise verdict.denial

    def _resolve(
        self, model_id: str, *, now: datetime | None
    ) -> tuple[SpendDecision, RuntimeError | None]:
        from resume_tailor_harness.llm_runner import split_provider

        provider, model = split_provider(model_id)
        context = current_context()
        if context is None:
            settings = self._settings or _current_settings()
            routed = _subscription_decision(provider, model, settings)
            if routed is not None:
                return routed, None
            return (
                _direct_decision(
                    _settings_provider_key(settings, provider),
                    False,
                    provider,
                    model,
                    "settings-key",
                    settings,
                ),
                None,
            )

        cacheable = now is None
        entry = self._cached(context, model_id) if cacheable else None
        if entry is None:
            entry = self._derive(context, provider, model, now=now)
            if cacheable:
                context.spend_decisions[model_id] = entry
        # record_call reads this to decide whether a call is billable, so it
        # must be written on a cache hit too, not only when policy is derived.
        context.selected_own_key_providers[provider] = entry.decision.own_key
        return entry.decision, entry.fatal

    def _cached(self, context: UserContext, model_id: str) -> _CachedDecision | None:
        # Financial eligibility changes in other requests (renewals, revocation,
        # top-ups and concurrent spend). In enforcement mode SQLite is the
        # authority on each call; a phase-local TTL cannot observe those writes.
        if context.settings.cost_quota_enforcement == "enforce":
            return None
        entry = context.spend_decisions.get(model_id)
        if not isinstance(entry, _CachedDecision):
            return None
        ttl = context.settings.spend_gate_ttl_seconds
        if ttl <= 0 or time.monotonic() - entry.stamped >= ttl:
            context.spend_decisions.pop(model_id, None)
            return None
        return entry

    def _derive(
        self,
        context: UserContext,
        provider: str,
        model: str,
        *,
        now: datetime | None,
    ) -> _CachedDecision:
        endpoint = context.local_provider_endpoint
        if endpoint is not None and (provider, model) == (
            endpoint.provider,
            endpoint.model,
        ):
            return _settled(
                SpendDecision(
                    api_key=endpoint.api_key,
                    own_key=True,
                    provider=provider,
                    model=model,
                    reason="local-custom-endpoint",
                    base_url=endpoint.base_url,
                    exact_base_url=True,
                )
            )

        # Ahead of every key source: a routed provider has a different
        # endpoint, so no API key -- platform, user, or settings -- is the
        # right credential for it.
        settings = self._settings or context.settings
        routed = _subscription_decision(provider, model, settings)
        if routed is not None:
            verdict = _evaluate_shared(context, provider, model, now=now)
            return _CachedDecision(
                time.monotonic(),
                routed,
                verdict.denial,
                verdict.headroom,
                verdict.unit,
            )

        platform_key = context.platform_provider_keys.get(provider, "")
        user_key = context.user_provider_keys.get(provider, "")

        if not platform_key:
            if user_key:
                # Bring-your-own-key: no shared budget applies, so no query.
                return _settled(
                    _direct_decision(user_key, True, provider, model, "byok", settings)
                )
            key = _settings_provider_key(settings, provider)
            if provider in context.own_key_providers:
                return _settled(
                    _direct_decision(key, True, provider, model, "own-key", settings)
                )
            # No own key. Budget still governs the call even with no platform
            # key configured — enforce_agent_budget never had a platform-key
            # precondition, only shared_key_available did, and conflating the
            # two here would silently un-gate every deployment that funds
            # models from Settings rather than from platform_provider_keys.
            verdict = _evaluate_shared(context, provider, model, now=now)
            return _CachedDecision(
                time.monotonic(),
                _direct_decision(key, False, provider, model, "settings-key", settings),
                verdict.denial,
                verdict.headroom,
                verdict.unit,
            )

        verdict = _evaluate_shared(context, provider, model, now=now)
        if verdict.denial is None:
            return _CachedDecision(
                time.monotonic(),
                _direct_decision(
                    platform_key, False, provider, model, "shared", settings
                ),
                None,
                verdict.headroom,
                verdict.unit,
            )
        if user_key:
            # Shared funding is gone but the user has their own key, so the
            # call proceeds on it and nothing is raised — what resolve_api_key
            # has always done.
            return _settled(
                _direct_decision(
                    user_key,
                    True,
                    provider,
                    model,
                    "own-key-fallback",
                    settings,
                )
            )
        # Nothing funds this call. The platform key is still reported so a
        # non-raising caller behaves exactly as before; the error is what the
        # enforcing caller gets.
        return _CachedDecision(
            time.monotonic(),
            _direct_decision(
                platform_key, False, provider, model, "unfunded", settings
            ),
            verdict.denial,
            0.0,
            verdict.unit,
        )

    # -- settlement ---------------------------------------------------------

    def settle(
        self,
        snapshot: QuotaSnapshot | None = None,
        *,
        weighted: float = 0.0,
        cost_micros: int = 0,
    ) -> None:
        """Charge a completed call against every cached decision's headroom.

        A decision is dropped the moment its headroom runs out, so the call
        that exhausts a budget is the call that invalidates the cache — the TTL
        is a ceiling on staleness, not the mechanism that keeps it correct.
        """
        context = current_context()
        if context is None:
            return
        if snapshot is not None:
            remaining = snapshot.remaining_micros
            if remaining is not None and remaining <= 0:
                context.spend_decisions.clear()
                return
        for model_id, entry in list(context.spend_decisions.items()):
            if not isinstance(entry, _CachedDecision) or entry.headroom is None:
                continue
            entry.headroom -= cost_micros if entry.unit == "micros" else weighted
            if entry.headroom <= 0:
                context.spend_decisions.pop(model_id, None)


def _current_settings() -> Settings:
    from resume_tailor_harness.config import get_settings

    return get_settings()
