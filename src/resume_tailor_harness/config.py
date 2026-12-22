from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, model_validator
import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

from resume_tailor_harness.model_catalog import TIERS, model_reasoning_efforts, upgrade_model_id

AppMode = Literal["local", "hosted"]

# Where one provider's traffic goes. "auto" resolves to "subscription" when a
# sub2api key is configured for that provider and "api" otherwise; the other
# two are an admin's explicit override. Defined here rather than in
# ``llm_routing`` so ``Settings`` can annotate its fields without importing a
# module that itself needs ``Settings``.
RouteMode = Literal["auto", "subscription", "api"]


class Settings(BaseSettings):
    """Secrets and environment-level config, loaded from ``.env``."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    anthropic_api_key: str = Field(default="", repr=False)
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_api_key: str = Field(default="", repr=False)
    openai_base_url: str = "https://api.openai.com/v1"
    # Separate, deployment-owned opt-in. Decisions always use api.openai.com,
    # never the general provider route or a member's key.
    openai_decisions_enabled: bool = False
    openai_decisions_api_key: str = Field(default="", repr=False)
    # Dedicated, deployment-owned credential and actual credit-period bounds.
    # Audio stays disabled until all three values are configured.
    official_audio_enabled: bool = False
    official_audio_api_key: str = Field(default="", repr=False)
    openai_credit_budget_enabled: bool = False
    # Operator attestation: only the budgeted audio and Decisions credentials
    # may spend the credit project. Other project traffic is not interceptable.
    openai_credit_project_isolated: bool = False
    openai_credit_cycle_start: str = ""
    openai_credit_cycle_end: str = ""
    openai_credit_project_cap_micros: int = Field(default=15_000_000, gt=0, le=15_000_000)
    gemini_api_key: str = Field(default="", repr=False)
    deepseek_api_key: str = Field(default="", repr=False)

    # -- subscription routing (see llm_routing.py) --------------------------
    # Default sub2api gateway origin plus optional per-provider sub2api base
    # URLs, one key per provider, and a per-provider mode. A provider-specific
    # SUB2API_<PROVIDER>_BASE_URL overrides SUB2API_BASE_URL when set.
    sub2api_base_url: str = ""
    sub2api_anthropic_base_url: str = ""
    sub2api_openai_base_url: str = ""
    sub2api_gemini_base_url: str = ""
    sub2api_deepseek_base_url: str = ""
    sub2api_anthropic_key: str = Field(default="", repr=False)
    sub2api_openai_key: str = Field(default="", repr=False)
    sub2api_gemini_key: str = Field(default="", repr=False)
    sub2api_deepseek_key: str = Field(default="", repr=False)
    # "auto" means subscription when that provider has a gateway key, else the
    # direct API. It is the default because it makes the fallback a property of
    # configuration -- a provider with no subscription simply has no key -- so
    # no call site needs to special-case DeepSeek or Gemini.
    anthropic_route_mode: RouteMode = "auto"
    openai_route_mode: RouteMode = "auto"
    gemini_route_mode: RouteMode = "auto"
    deepseek_route_mode: RouteMode = "auto"
    github_token: str = Field(default="", repr=False)
    adzuna_app_id: str = ""
    adzuna_app_key: str = Field(default="", repr=False)
    linkedin_email: str = ""
    linkedin_password: str = Field(default="", repr=False)
    linkedin_user_data_dir: str = ".linkedin_profile"
    db_url: str = Field(default="sqlite:///data/resume_tailor_harness.db", repr=False)
    cheap_model: str = "claude-haiku-5-5"
    mid_model: str = "openai:gpt-6.2-sol"
    premium_model: str = "claude-opus-5-5"
    cheap_reasoning_effort: str | None = None
    mid_reasoning_effort: str | None = None
    premium_reasoning_effort: str | None = None
    transcribe_model: str = "gemini:gemini-3.5-flash-lite"
    speech_model: str = "openai:gpt-realtime-2.1-mini"
    speech_voice: str = "marin"
    # Legacy in-memory guard. Hosted workspaces use sessions/PATs.
    api_token: str = Field(default="", repr=False)
    auth_username: str = ""
    auth_password_hash: str = Field(default="", repr=False)
    session_secret: str = Field(default="", repr=False)
    # Comma-separated Fernet keys, newest first. Kept outside workspace exports.
    application_vault_keys: str = Field(default="", repr=False)
    secure_cookies: bool = False
    allowed_hosts: str = ""
    disable_api_docs: bool = False
    registration_mode: Literal["closed", "invite", "open"] = "invite"
    global_daily_signup_limit: int = Field(default=50, ge=1)
    global_weekly_token_budget: int = Field(default=50_000_000, ge=0)
    cost_quota_enforcement: Literal["shadow", "enforce"] = "shadow"
    # How long one SpendGate decision stays good. Budget is a property of a
    # phase, not of a call: re-deriving it per call cost ~22 statements each.
    # A long fan-out still re-checks periodically, so a budget exhausted
    # mid-run is noticed within this window (and immediately if a charge
    # exhausts the allowance, which invalidates the decision outright).
    spend_gate_ttl_seconds: float = Field(default=30.0, ge=0.0)
    global_monthly_cost_quota_micros: int = Field(default=500_000_000, ge=0)
    open_signup_weekly_token_budget: int = Field(default=250_000, ge=0)
    open_signup_max_active_jobs: int = Field(default=100, ge=0)
    open_signup_max_concurrent_runs: int = Field(default=1, ge=0)
    browser_enabled: bool = True
    public_browser_enabled: bool = True
    stream_enabled: bool = True
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    # Concurrency + retry for LLM fan-out (discovery + tailor).
    llm_concurrency: int = Field(default=8, ge=1)
    # Deployment-owned gate shared by ALL runs/users/providers in this process.
    # Accounts may span several credentials, so changing keys never adds slots.
    llm_global_concurrency: int = Field(default=2, ge=1)
    llm_global_requests_per_minute: int = Field(default=0, ge=0)
    llm_queue_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    llm_rate_limit_cooldown_seconds: float = Field(
        default=2.0, ge=0, allow_inf_nan=False
    )
    pull_concurrency: int = Field(default=4, ge=1)
    # Per-host bound on the list-then-detail fan-out. Kept modest so a
    # concurrent detail pass does not turn a board's 429 retry into a
    # thundering herd.
    detail_fetch_concurrency: int = Field(default=4, ge=1)
    llm_retries: int = Field(default=2, ge=0)
    llm_retry_delay: int = Field(default=1, ge=0)
    # How recently a terminal run must have finished to still be worth
    # announcing when a client reconnects. Beyond this it is stale news; the
    # record stays readable until the 24h run sweep either way.
    run_announce_window_seconds: int = Field(default=3600, ge=0, le=86_400)
    prompt_cache_enabled: bool = True
    suggestion_batch_concurrency: int = Field(default=3, ge=1, le=16)
    cluster_batch_size: int = Field(default=60, ge=1, le=500)
    cluster_reconcile_batch_size: int = Field(default=150, ge=1, le=1000)
    # A soft organizational target.  ``DOMAINS_PER_CATEGORY_CAP`` remains an
    # accepted environment alias for one compatibility release, but taxonomy
    # admission no longer rejects a coherent new domain merely because the
    # category already has this many domains.
    domains_per_category_target: int = Field(
        default=12,
        ge=3,
        le=50,
        validation_alias=AliasChoices(
            "DOMAINS_PER_CATEGORY_TARGET", "DOMAINS_PER_CATEGORY_CAP"
        ),
    )
    skill_embedding_model: str = "openai:text-embedding-3-small"
    # The embedding endpoint accepts larger inputs, but keeping this bounded
    # makes the request behavior predictable and matches the taxonomy cache
    # transaction size.  ``cached_embeddings`` also clamps injected callers
    # defensively so a hand-built Settings object cannot exceed this limit.
    skill_embedding_batch_size: int = Field(default=256, ge=1, le=256)
    taxonomy_maintenance_max_churn: float = Field(default=0.20, ge=0.01, le=1.0)
    # Skills a first classification pass could not place are retried against the
    # whole taxonomy with the premium model.  That is deliberately the expensive
    # path, so admissions are bounded per recovery round; deferred work keeps
    # its attempt history and has priority over repeated failures next round.
    taxonomy_escalation_max_skills: int = Field(default=300, ge=0, le=5000)
    # Each round admits this many skills, least-attempted first. Three bounded
    # rounds recover a large tail without requiring one click per 300 skills.
    taxonomy_recovery_rounds: int = Field(default=3, ge=1, le=5)
    # Shared across canonicalization, repairs, reconciliation and recovery.
    # These bound application calls/payload bytes, not invoice dollars.
    taxonomy_max_model_calls: int = Field(default=50, ge=1, le=5000)
    taxonomy_max_prompt_bytes: int = Field(default=1_000_000, ge=1, le=100_000_000)
    # Avoid paying for the full taxonomy once per singleton on every Regroup.
    taxonomy_recovery_min_batch_size: int = Field(default=10, ge=1, le=500)
    # Explicitly selected skills can be retried; ordinary regrouping pauses
    # exhausted skills without discarding their provisional placements.
    taxonomy_max_auto_attempts: int = Field(default=3, ge=1, le=100)
    # Bounds the terminal singleton repair round.  In the normal case it is
    # never reached -- that round only ever sees the residue of a residue.  It
    # exists for the systematic-failure case (a bad prompt edit, a schema
    # mismatch) where every token fails every round and would otherwise
    # dispatch one call per token.  Overflow goes to the identity backstop,
    # which is safe by construction.
    taxonomy_canonical_repair_max_singletons: int = Field(default=500, ge=0, le=5000)
    # Answered but uncertain skills stay visible in provisional General buckets
    # and remain eligible for refinement. Outages/deferred work are not filed.
    taxonomy_placement_floor: bool = True
    search_mode: Literal["auto", "native", "tool", "off"] = "auto"
    advisor_model: str = ""
    career_skill_root: Path = Path("skills")
    career_skill_manifest: Path = Path("skills-lock.json")
    h1b_mcp_enabled: bool = False
    h1b_mcp_transport: Literal["stdio", "streamable-http"] = "stdio"
    h1b_mcp_command: str = ""
    h1b_mcp_url: str = ""
    h1b_mcp_timeout_seconds: int = Field(default=30, ge=1, le=300)
    h1b_mcp_max_result_chars: int = Field(default=200_000, ge=1_000, le=1_000_000)
    h1b_cache_ttl_days: int = Field(default=30, ge=1, le=365)
    company_intelligence_ttl_days: int = Field(default=30, ge=1, le=365)
    h1b_enrich_max_companies_per_run: int = Field(default=50, ge=0)

    @model_validator(mode="after")
    def validate_h1b_transport(self) -> Settings:
        if not self.h1b_mcp_enabled:
            return self
        command = self.h1b_mcp_command.strip()
        url = self.h1b_mcp_url.strip()
        if self.h1b_mcp_transport == "stdio":
            if not command or url:
                raise ValueError(
                    "enabled H1B stdio transport requires command and no URL"
                )
            return self
        if command or not url:
            raise ValueError(
                "enabled H1B streamable-http transport requires URL and no command"
            )
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("H1B MCP URL must be an absolute HTTP(S) URL with a host")
        if parsed.username or parsed.password:
            raise ValueError("H1B MCP URL must not contain credentials")
        return self

    # Gmail integration (platform OAuth client; users may override the client
    # via their workspace secrets.env — str fields join the overlay for free).
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = Field(default="", repr=False)
    workspace_allow_non_agent_rest: bool = True
    workspace_agent_oauth_client_id: str = ""
    workspace_agent_oauth_client_secret: str = Field(default="", repr=False)
    workspace_mcp_usage_db: str = ""
    workspace_mcp_daily_budget: int = Field(default=4500, ge=1, le=4500)
    workspace_mcp_max_concurrency: int = Field(default=4, ge=1, le=4)
    workspace_raw_data_ttl_days: int = Field(default=7, ge=1, le=7)
    workspace_derived_data_ttl_days: int = Field(default=30, ge=1, le=30)
    microsoft_oauth_client_id: str = ""
    microsoft_oauth_client_secret: str = Field(default="", repr=False)
    gmail_sync_interval_hours: int = Field(default=6, ge=0)  # 0 = scheduler off
    follow_up_days: int = Field(default=14, ge=0)  # 0 = reminders off
    # The short lead belongs to exported calendar VALARMs; these are the
    # long-lead in-app nudges delivered by the hourly all-user scheduler.
    interview_reminder_hours: int = Field(default=24, ge=0)  # 0 = off
    offer_deadline_reminder_days: int = Field(default=2, ge=0)  # 0 = off
    gmail_max_messages: int = Field(default=50, ge=1)
    gmail_sync_max_pages: int = Field(default=20, ge=1, le=200)
    gmail_max_ai_calls: int = Field(default=20, ge=0, le=200)

    @property
    def domains_per_category_cap(self) -> int:
        """Compatibility alias for callers not yet migrated to the soft target."""

        return self.domains_per_category_target

    # Platform mail is process-level configuration. It is intentionally kept
    # outside the per-workspace secrets overlay used by Gmail.
    #
    # Two delivery backends: an HTTPS transactional API (Resend) and SMTP.
    # `resend_api_key` wins when both are set, because hosts that block
    # outbound SMTP -- Railway does so below the Pro plan, where port 587
    # fails with ENETUNREACH regardless of credentials -- leave HTTPS as the
    # only path that can work. `mail_from` is the backend-neutral sender and
    # falls back to `smtp_from` so an SMTP-era deploy needs no renaming.
    resend_api_key: str = Field(default="", repr=False)
    mail_from: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = Field(default="", repr=False)
    smtp_from: str = ""
    smtp_starttls: bool = True
    app_base_url: str = ""
    # Deployment-owned billing configuration; never accept prices or amounts
    # from a workspace overlay or a checkout request.
    stripe_enabled: bool = False
    stripe_managed_payments_enabled: bool = False
    stripe_secret_key: str = Field(default="", repr=False)
    stripe_webhook_secret: str = Field(default="", repr=False)
    stripe_credit_prices: dict[str, int] = Field(default_factory=dict)
    stripe_subscription_prices: dict[str, str] = Field(default_factory=dict)
    stripe_portal_configuration_id: str = ""
    auth_email: str = ""

    @model_validator(mode="after")
    def validate_text_models(self) -> Settings:
        return self.upgrade_text_models()

    def upgrade_text_models(self, custom_model_id: str | None = None) -> Settings:
        for tier in TIERS:
            field = f"{tier}_model"
            model = getattr(self, field)
            if model == custom_model_id:
                continue
            replacement = upgrade_model_id(model, self, tier)
            if replacement != model:
                setattr(self, field, replacement)
                effort_field = f"{tier}_reasoning_effort"
                if getattr(self, effort_field) not in model_reasoning_efforts(replacement):
                    setattr(self, effort_field, None)
        return self


@lru_cache
def env_settings() -> Settings:
    """Cached process settings used when no tenant context is active."""
    return Settings()


def get_settings() -> Settings:
    """Return the active tenant's effective settings, else process settings."""
    from resume_tailor_harness.tenancy.context import current_context

    context = current_context()
    return context.settings if context is not None else env_settings()


# Compatibility for existing tests/callers while they migrate to env_settings.
get_settings.cache_clear = env_settings.cache_clear  # type: ignore[attr-defined]


def load_yaml(path: str | Path) -> dict[str, Any]:
    """Load a YAML config file, requiring a mapping at the top level."""
    from resume_tailor_harness.tenancy.paths import resolve_tenant_path

    p = resolve_tenant_path(path)
    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(
            f"Expected a mapping at the top of {p}, got {type(data).__name__}"
        )
    return data
