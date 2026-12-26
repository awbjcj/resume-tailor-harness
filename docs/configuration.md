# Environment configuration

`resume-tailor-harness` reads process settings from environment variables first,
then from the repository-root `.env` file. Copy `.env.example` to `.env` for
local use. Hosted deployments should set the same names in the platform
environment.

This page lists every environment-backed field in
`resume_tailor_harness.config.Settings`. A blank value disables its integration
or override. Boolean values accept the normal Pydantic settings forms,
including `true` and `false`. The app caches process settings, so restart the
API and workers after changing one.

The Docker image defaults `BROWSER_ENABLED=false`. Its other defaults depend on
the mode. With no configuration, it starts in local mode with API docs enabled
and non-secure localhost cookies. Hosted mode defaults `SECURE_COOKIES=true`,
`DISABLE_API_DOCS=true`, and `REGISTRATION_MODE=open`. Set `APP_MODE` to `local`
or `hosted`. The image defaults to `auto`, which selects hosted mode when
hosted-only settings such as `APP_BASE_URL`, `AUTH_PASSWORD_HASH`, or
`SESSION_SECRET` are present.

## LLM providers and models

In the web setup wizard, choose OpenAI, Anthropic, Gemini, or DeepSeek to set
the workspace's initial model tiers. Local mode also lets you enter a custom
API base URL, model ID, and API key. Choose the API format your endpoint
implements and enter its full base path. CLI commands in the implicit local
workspace use the same connection. Hosted workspaces and explicitly selected
CLI accounts use the deployment's provider endpoints.

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | empty | Shared Anthropic credential. Bare model IDs route to Anthropic. |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | Direct Anthropic API endpoint. Applied explicitly whenever routing selects `api`, so it cannot inherit the Sub2API endpoint. |
| `OPENAI_API_KEY` | empty | Shared OpenAI credential for `openai:` model IDs, optional embeddings, and direct audio operations. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Direct OpenAI API endpoint. Applied explicitly whenever routing selects `api`; transcription and TTS always use this endpoint because Sub2API may not implement the audio APIs. |
| `OPENAI_DECISIONS_ENABLED` | `false` | Admin opt-in for fast profile grouping, category assignment and existing-domain selection. Uses the direct Decisions API independently of provider routing. See [fast skill classification](openai-decisions.md). |
| `OPENAI_DECISIONS_API_KEY` | empty | Separate deployment-owned OpenAI API key for Decisions. Required for enrollment; charges this key's OpenAI API balance. Never uses gateway or member credentials. |
| `OFFICIAL_AUDIO_ENABLED` | `false` | Opt in to official interview transcription and speech using a dedicated platform credential. Requires credit-period accounting. See [official interview voice](official-voice-interview.md). |
| `OFFICIAL_AUDIO_API_KEY` | empty | Dedicated deployment-owned OpenAI project credential for official interview audio; never workspace-overridable. |
| `OPENAI_CREDIT_BUDGET_ENABLED` | `false` | Enable shared credit-period accounting for official interview audio and Decisions. |
| `OPENAI_CREDIT_PROJECT_ISOLATED` | `false` | Operator attestation that the project is isolated from traffic outside the budgeted adapters. |
| `OPENAI_CREDIT_CYCLE_START` | empty | Actual credit-period start, with timezone offset; inclusive. |
| `OPENAI_CREDIT_CYCLE_END` | empty | Actual credit-period end, with timezone offset; exclusive. |
| `OPENAI_CREDIT_PROJECT_CAP_MICROS` | `15000000` | Resume project allocation in USD micro-units; at most 15000000. Independent deployments must divide this cap. |
| `GEMINI_API_KEY` | empty | Shared Google Gemini credential for `gemini:` model IDs. |
| `DEEPSEEK_API_KEY` | empty | Shared DeepSeek credential for `deepseek:` model IDs. |
| `SUB2API_BASE_URL` | empty | Optional default subscription-gateway origin used when a provider does not define `SUB2API_<PROVIDER>_BASE_URL`. |
| `SUB2API_ANTHROPIC_BASE_URL` | empty | Optional Anthropic-specific Sub2API base URL; overrides `SUB2API_BASE_URL`. |
| `SUB2API_OPENAI_BASE_URL` | empty | Optional OpenAI-specific Sub2API base URL; overrides `SUB2API_BASE_URL`. |
| `SUB2API_GEMINI_BASE_URL` | empty | Optional Gemini-specific Sub2API base URL; overrides `SUB2API_BASE_URL`. For the dedicated Antigravity endpoint, use `https://your-gateway/antigravity` with a compatible `SUB2API_GEMINI_KEY`. |
| `SUB2API_DEEPSEEK_BASE_URL` | empty | Optional DeepSeek-specific Sub2API base URL; overrides `SUB2API_BASE_URL`. |
| `SUB2API_ANTHROPIC_KEY` | empty | Write-only Anthropic credential for the subscription gateway. |
| `SUB2API_OPENAI_KEY` | empty | Write-only OpenAI credential for the subscription gateway. |
| `SUB2API_GEMINI_KEY` | empty | Write-only Gemini credential for the subscription gateway. |
| `SUB2API_DEEPSEEK_KEY` | empty | Write-only DeepSeek credential for the subscription gateway. |
| `ANTHROPIC_ROUTE_MODE` | `auto` | `auto`, `subscription`, or `api`; selects gateway routing when configured, forces the gateway, or forces the direct Anthropic API. |
| `OPENAI_ROUTE_MODE` | `auto` | `auto`, `subscription`, or `api`; selects gateway routing when configured, forces the gateway, or forces the direct OpenAI API. |
| `GEMINI_ROUTE_MODE` | `auto` | `auto`, `subscription`, or `api`; selects gateway routing when configured, forces the gateway, or forces the direct Gemini API. |
| `DEEPSEEK_ROUTE_MODE` | `auto` | `auto`, `subscription`, or `api`; selects gateway routing when configured, forces the gateway, or forces the direct DeepSeek API. |
| `CHEAP_MODEL` | `claude-haiku-5-5` | Model used for inexpensive extraction and classification work. |
| `MID_MODEL` | `openai:gpt-6.2-sol` | Model used for intermediate reasoning and review work. |
| `PREMIUM_MODEL` | `claude-opus-5-6` | Model used for the highest-quality writing and escalation paths. |
| `CHEAP_REASONING_EFFORT` | unset | Optional provider-specific reasoning setting for the cheap tier. |
| `MID_REASONING_EFFORT` | unset | Optional provider-specific reasoning setting for the mid tier. |
| `PREMIUM_REASONING_EFFORT` | unset | Optional provider-specific reasoning setting for the premium tier. |
| `TRANSCRIBE_MODEL` | `gemini:gemini-3.5-flash-lite` | Model used by audio transcription. |
| `SPEECH_MODEL` | `openai:gpt-realtime-2.1-mini` | Text-to-speech model used by audio-preferred mock interviews; the default uses Realtime. |
| `SPEECH_VOICE` | `marin` | Voice used for generated interviewer speech. |
| `PROMPT_CACHE_ENABLED` | `true` | Enables supported providers' static system-prompt cache. |
| `LLM_CONCURRENCY` | `8` | Per-operation LLM fan-out; integer at least 1. Shared provider admission below also applies. |
| `LLM_GLOBAL_CONCURRENCY` | `2` | Process-wide simultaneous provider invocations across every agent, run, user and credential; integer at least 1. |
| `LLM_GLOBAL_REQUESTS_PER_MINUTE` | `0` | Process-wide rolling 60-second provider invocation budget; non-negative integer, `0` disables the RPM cap. |
| `LLM_QUEUE_TIMEOUT_SECONDS` | `300.0` | Maximum wait for shared provider capacity; positive seconds. |
| `LLM_RATE_LIMIT_COOLDOWN_SECONDS` | `2.0` | Minimum shared cooldown after a provider 429; non-negative seconds. A longer Retry-After also applies. |
| `LLM_RETRIES` | `2` | Structured/provider retry count; non-negative integer. |
| `LLM_RETRY_DELAY` | `1` | Base retry delay in seconds; non-negative integer. |
| `RUN_ANNOUNCE_WINDOW_SECONDS` | `3600` | How recently a background run must have finished to be announced on reconnect; integer seconds from 0 through 86400. |

The default speech model connects to the direct OpenAI endpoint over WebSocket
and encodes the returned PCM locally to the existing MP3 interview format.
The deployment Dockerfile includes `ffmpeg` with `libmp3lame`; install it
and ensure it is on `PATH` when running directly outside Docker. If you
explicitly set `SPEECH_MODEL` on Railway or in a local environment, changing
the code default does not replace that override. Set it to
`openai:gpt-realtime-2.1-mini` (or remove the override) when promoting the
migration, and check that `OPENAI_BASE_URL` supports WebSocket upgrades to
`/v1/realtime`. The default voice `marin` is supported by Realtime; verify
any explicit `SPEECH_VOICE` against the
[Realtime voice list](https://developers.openai.com/api/docs/guides/realtime-conversations).
An explicit legacy speech model keeps using the speech endpoint, but
`tts-1`, `tts-1-hd`, and `gpt-4o-mini-tts` retire on January 6, 2027
([OpenAI notice](https://developers.openai.com/api/docs/guides/text-to-speech)).
If speech is unavailable or fails, interview text remains the source of truth
and available to the user.

Model IDs can use `openai:`, `gemini:`, or `deepseek:` prefixes. A bare model
ID uses Anthropic. Reasoning-effort strings are provider-specific. Leave them
unset unless the selected provider and model document support for the chosen
value.

All agents share one FIFO provider queue. Tool-loop hops, sync/async requests,
streaming, embeddings, audio, Decisions and DeepSeek search/fetch use the same
slots. A stream keeps its slot until the provider iterator closes. Provider 429s
pause queued calls together; ordinary run retries use exponential delay with
jitter and honor `Retry-After`. Failed or cancelled calls release capacity.
These deployment settings cannot be increased through a member's workspace.
After admission, each call rechecks its selected funding against current
allowance, platform caps and shared-access permission. A queued call cannot
keep spending after its funding is denied, including on later tool-loop hops.
The recheck preserves its key and endpoint; genuine BYOK remains exempt.
Choose `LLM_GLOBAL_CONCURRENCY` at or below the shared account's allowance;
use `1` for an account that permits only one concurrent request. Distinct keys
do not increase the allowance because they may fund the same gateway account.

The queue covers one Python process, matching the current single-process API
deployment. Separate API/CLI processes or replicas have independent queues;
divide the account allowance between them or enforce a distributed limit at
the gateway. Traffic from other applications still needs gateway enforcement.
For example, an account allowing five simultaneous requests can allocate
`LLM_GLOBAL_CONCURRENCY=4` to a single Railway process and `1` to a single local
process. These are separate budgets: setting both to five permits ten requests.
Reserve additional slots if other apps share that account; idle local capacity
is not automatically transferred to Railway. Keep `LLM_CONCURRENCY` at least
as high as the process budget to let one operation use its available slots.
Set `LLM_GLOBAL_REQUESTS_PER_MINUTE=0` only when no separate RPM cap is needed.
Environment edits take effect after restarting the app with limiter-enabled
code; saving Railway variables without a redeploy does not change running code.
The RPM cap counts SDK invocations, including runner retries and tool hops.
Agent model SDK retries are disabled so `AgentRunner` owns those retries;
direct audio/embedding SDK retries retain their SDK policy inside one slot.

Structured-output retries distinguish provider failures from generated JSON.
Complete JSON with a BOM, an outer JSON fence, a leading thinking block, or
trailing commas can be recovered and then validated against the original
Pydantic schema. Invalid output is retried within `LLM_RETRIES`, with bounded
validator feedback added to the original task. Recovery never fills missing
values, closes truncated JSON, or merges separate documents. Final failures
retain their provider/status/token diagnostics and the parsing reason.
The final assistant's original text is revalidated even when Agno has already
produced a typed object, so duplicate keys and merged documents cannot bypass
the checks. Structured streams fail instead of emitting a successful completion
for invalid JSON; correction retries are allowed only before visible output.

### Model choices

Economy (`CHEAP_MODEL`) offers economy and mid-level models. Mid (`MID_MODEL`)
offers all models. Advanced (`PREMIUM_MODEL`) offers mid-level and advanced
models. Availability still depends on your credentials, routing and plan.

| Provider | Economy models | Mid-level models | Advanced models |
| --- | --- | --- | --- |
| Anthropic | Claude Haiku 5.5 | Claude Sonnet 5.6 | Claude Opus 5.6 |
| OpenAI | GPT-6 Luna | GPT-6.2 Sol, GPT-6.1 Terra | GPT-6.3 Astra |
| Gemini | Gemini 4 Hydrogen, Gemini Helium | Gemini 4 Neon | Gemini 4 Carbon |
| DeepSeek | V4.1 Flash 1214 | V4 Pro 0813 | Uses V4 Pro 0813 for setup |

Initial provider setup prefers the first model in each column. The DeepSeek
API uses [stable names](https://api-docs.deepseek.com/quick_start/pricing/).
Use `deepseek:deepseek-flash` for the December 14 release. Saved V4 Flash
and Vision Exp selections upgrade to this ID. Pro uses `deepseek:deepseek-v4-pro`.

Saved Sonnet and Opus 5.5 selections keep their family and upgrade to 5.6.
Other retired built-in IDs resolve to the current provider and tier default.
If the replacement lacks the saved reasoning effort, the tier uses the default
effort. Explicit custom endpoints use their configured model IDs. Historical
usage prices remain available for billing.

The Antigravity subscription route uses the models advertised by the configured
Sub2API group. If the group offers Gemini 3.8 Flash, it fills the cheap or mid
tier when the corresponding Gemini 4 model is unavailable. Setup uses an
available model when the group has no option for a tier.

Saved OpenAI premium settings using `openai:gpt-6.2-astra` upgrade to
`openai:gpt-6.3-astra`. GPT-6.2 Sol and [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
accept `low`, `medium`, `high`, `xhigh`, and `max`.
Agents without reasoning send `low`. Standard rates change above 272,000 input
tokens. [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

[GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
also supports `none`, which the harness uses for calls without reasoning.

[Gemini Helium](https://aistudio.google.com/docs/models/gemini-helium)
uses `gemini:gemini-helium` and supports `minimal` through `xhigh`.
Gemini 4 Hydrogen and Neon accept `low`, `medium`, `high`, and `xhigh`.
Carbon accepts `low`, `medium`, and `high`. Agents without reasoning use `low`,
which still allows thinking. The Generate Content adapter uses a 15-minute
timeout and a single-hop output ceiling of 65,536 tokens for Helium, Hydrogen and Neon
or 32,768 for Carbon. Gemini 4 caching is implicit. The harness uses Google's
Standard paid rates, including Carbon's December 1 price change.
[Gemini thinking](https://aistudio.google.com/docs/thinking?generate-content=true)
[Gemini pricing](https://aistudio.google.com/docs/pricing)

[Opus 5.6](https://platform.claude.com/docs/en/models/opus-5-6/migration-guide)
and [Sonnet 5.6](https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide)
always use adaptive thinking. The harness uses `low` for non-reasoning calls
and defaults to `medium` for reasoning calls. Both accept all five efforts
from `low` through `max`. Opus 5.6 requires 30-day data retention unless
your organization qualifies for zero data retention.

Claude Haiku 5.5 reasoning defaults to `medium` and accepts `low`, `medium`,
`high`, `xhigh`, and `max`. Calls without reasoning send `thinking.type=disabled`
and omit effort overrides.

Haiku 5.5 Standard pricing uses two prompt-length bands: up to 100,000 input
tokens costs $0.10 input / $0.50 output per million; above that costs $0.50 /
$2.50. Cached input counts toward that threshold. The rate seed includes both
bands from its October 7, 2026 release, including 5-minute cache writes and
cache reads. [Model and pricing](https://platform.claude.com/docs/en/models/haiku-5-5/overview),
[thinking and effort](https://platform.claude.com/docs/en/build-with-claude/effort).

For every provider, every routing decision selects a credential and endpoint
together. `subscription` uses `SUB2API_<PROVIDER>_KEY` with
`SUB2API_<PROVIDER>_BASE_URL` (falling back to `SUB2API_BASE_URL`). `api` uses
the provider's normal `*_API_KEY` with its `*_BASE_URL`. `auto` chooses between
those pairs based on whether the provider has a Sub2API key. SDK process
defaults cannot mix one route's key with another route's endpoint.

For Gemini subscriptions configured with `/antigravity`, the setup wizard and
model picker offer built-in models advertised by the gateway key's group at
`/antigravity/v1beta/models`. If discovery fails, they use the built-in models
from Sub2API's default Antigravity mapping. Use **Custom model id** to enter a
group-specific public alias. The harness sends that ID to Sub2API, which applies
the account mapping. For saved `minimal` thinking settings, the harness sends
`low` so Sub2API picks the low tier where the account mapping provides one.

## API, storage, and runtime

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `DB_URL` | `sqlite:///data/resume_tailor_harness.db` | SQLAlchemy database URL. The supported Railway topology uses one SQLite replica and one persistent volume. |
| `APP_MODE` | `auto` in Docker | Container runtime mode: `local`, `hosted`, or `auto`. Outside the container, use the `serve --mode` option. |
| `API_TOKEN` | empty | Legacy token for the in-memory API guard. For a persistent hosted workspace use a personal access token issued by that server. Local mode ignores API/account authentication. |
| `PUBLIC_BROWSER_ENABLED` | `true` | Enables isolated public-page analysis and approved board re-pulls. Requires sandboxed Chromium. |
| `BROWSER_ENABLED` | `true` | Enables browser-backed connectors. The Docker image sets this to `false`. |
| `STREAM_ENABLED` | `true` | Enables streamed conversational turns; `false` uses the blocking fallback. |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated allowed browser origins. |
| `PULL_CONCURRENCY` | `4` | Concurrent connector fetches; integer at least 1. |
| `DETAIL_FETCH_CONCURRENCY` | `4` | Per-host detail-fetch workers; integer at least 1. |
| `SUGGESTION_BATCH_CONCURRENCY` | `3` | Suggestion worker lane size; integer from 1 through 16. |

## Hosted authentication, registration, and quotas

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `AUTH_USERNAME` | empty | Bootstrap administrator username in hosted mode. |
| `AUTH_PASSWORD_HASH` | empty | Bootstrap administrator password hash produced by `resume-tailor-harness hash-password`. |
| `SESSION_SECRET` | empty | Secret used to sign hosted sessions; use a long random value. |
| `APPLICATION_VAULT_KEYS` | empty | Dedicated Fernet keys for employer passwords, comma-separated newest first; deployment-owned. Empty disables the password manager. See [setup and rotation](application-password-manager.md). |
| `AUTH_EMAIL` | empty | Optional verified email assigned to the bootstrap administrator. |
| `APP_BASE_URL` | empty | Canonical public origin used for OAuth callbacks and email links. Use HTTPS in production. |
| `ALLOWED_HOSTS` | empty | Comma-separated `Host` header allowlist. |
| `SECURE_COOKIES` | `false` | Forces secure session cookies. The Docker image enforces `true` in hosted mode so canonical HTTPS validation cannot be bypassed. |
| `DISABLE_API_DOCS` | `false` | Disables `/docs`, `/redoc`, and `/openapi.json`. The Docker image defaults this to `true` only in hosted mode. |
| `REGISTRATION_MODE` | `invite` | `closed`, `invite`, or `open`. The Docker image defaults this to `open` only in hosted mode. |
| `GLOBAL_DAILY_SIGNUP_LIMIT` | `50` | Rolling 24-hour limit on registration requests, including eligible new Google sign-ins. Integer at least 1. |
| `GLOBAL_WEEKLY_TOKEN_BUDGET` | `50000000` | Legacy shared-key weekly token circuit breaker; non-negative integer, used while cost enforcement is in shadow mode. |
| `COST_QUOTA_ENFORCEMENT` | `shadow` | Local/library default. Hosted mode defaults to `enforce` when unset; explicit `shadow` dual-records USD with the legacy token guard, while `enforce` makes cost quotas authoritative. |
| `SPEND_GATE_TTL_SECONDS` | `30.0` | Seconds a spend decision may be reused; non-negative number, with `0` disabling reuse. |
| `GLOBAL_MONTHLY_COST_QUOTA_MICROS` | `500000000` | UTC calendar-month platform cap in USD micro-units; non-negative integer (`500000000` = USD 500). |
| `OPEN_SIGNUP_WEEKLY_TOKEN_BUDGET` | `250000` | Initial weekly token allowance for open-signup accounts; non-negative integer. |
| `OPEN_SIGNUP_MAX_ACTIVE_JOBS` | `100` | Initial active-job cap for open-signup accounts; non-negative integer. |
| `OPEN_SIGNUP_MAX_CONCURRENT_RUNS` | `1` | Initial concurrent-run cap for open-signup accounts; non-negative integer. |

See [Deploying to Railway](deploy-railway.md) for the production values that
must differ from local defaults, and [Cost quotas](cost-quotas.md) for quota
units and rollout behavior.

## Discovery and external sources

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `GITHUB_TOKEN` | empty | Optional GitHub token used for repository enrichment and API rate limits. |
| `ADZUNA_APP_ID` | empty | Adzuna connector application ID. |
| `ADZUNA_APP_KEY` | empty | Adzuna connector application key. |
| `LINKEDIN_EMAIL` | empty | Optional burner LinkedIn account email for browser-backed scraping. |
| `LINKEDIN_PASSWORD` | empty | Optional burner LinkedIn account password. |
| `LINKEDIN_USER_DATA_DIR` | `.linkedin_profile` | Browser profile directory that persists the LinkedIn session. |
| `SEARCH_MODE` | `auto` | `auto`, `native`, `tool`, or `off` for grounded advisor/source search. |
| `ADVISOR_MODEL` | empty | Advisor model override; blank falls back to `PREMIUM_MODEL`. |

## Skill taxonomy

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `CLUSTER_BATCH_SIZE` | `60` | First-pass taxonomy batch size; integer from 1 through 500. |
| `CLUSTER_RECONCILE_BATCH_SIZE` | `150` | Taxonomy reconciliation batch size; integer from 1 through 1000. |
| `DOMAINS_PER_CATEGORY_TARGET` | `12` | Soft domain-count target; integer from 3 through 50. The deprecated `DOMAINS_PER_CATEGORY_CAP` alias remains accepted for one compatibility release. |
| `SKILL_EMBEDDING_MODEL` | `openai:text-embedding-3-small` | Embedding model used to shortlist taxonomy candidates; lexical retrieval is the fallback. |
| `SKILL_EMBEDDING_BATCH_SIZE` | `256` | Embedding request/cache batch size; integer from 1 through 256. |
| `TAXONOMY_MAINTENANCE_MAX_CHURN` | `0.2` | Maximum maintenance churn ratio; number from 0.01 through 1.0. |
| `TAXONOMY_ESCALATION_MAX_SKILLS` | `300` | Maximum skill admissions per recovery round; `0` disables escalation (0–5000). |
| `TAXONOMY_RECOVERY_ROUNDS` | `3` | Maximum recovery rounds per regroup (1–5); least-attempted skills run first, within the shared usage budget. |
| `TAXONOMY_MAX_MODEL_CALLS` | `50` | Maximum application-level classification calls across the initial pass, canonical repairs, reconciliation and all recovery rounds (1–5000). Provider/runner retries are additional. |
| `TAXONOMY_MAX_PROMPT_BYTES` | `1000000` | Maximum cumulative UTF-8 task-prompt bytes admitted per regroup (1–100000000). Excludes system instructions, schemas, outputs, embeddings and retries; not a dollar cap. |
| `TAXONOMY_RECOVERY_MIN_BATCH_SIZE` | `10` | Minimum recovery batch target (1–500), capped by `CLUSTER_BATCH_SIZE`; the final partial batch can be smaller. Set `1` only to explicitly permit singleton repair within the usage budget. |
| `TAXONOMY_MAX_AUTO_ATTEMPTS` | `3` | Maximum durable recovery attempts per skill during ordinary regrouping (1–100). Explicitly selected skills may retry beyond this limit, within the same per-run budget. |
| `TAXONOMY_CANONICAL_REPAIR_MAX_SINGLETONS` | `500` | Maximum one-token calls the terminal canonicalize repair round may dispatch per run; overflow is kept as its own canonical. Integer from 0 through 5000. |
| `TAXONOMY_PLACEMENT_FLOOR` | `true` | Places eligible unresolved skills into deterministic general categories; `false` restores historical unassigned behavior. |


## Career skills and H-1B enrichment

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `CAREER_SKILL_ROOT` | `skills` | Root directory containing approved local career-skill packages. |
| `CAREER_SKILL_MANIFEST` | `skills-lock.json` | Hash-pinned career-skill manifest. |
| `H1B_MCP_ENABLED` | `false` | Enables optional historical H-1B enrichment. |
| `H1B_MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http`. |
| `H1B_MCP_COMMAND` | empty | Required only for enabled `stdio`; `H1B_MCP_URL` must then be empty. |
| `H1B_MCP_URL` | empty | Absolute credential-free HTTP(S) URL required only for enabled `streamable-http`; command must then be empty. |
| `H1B_MCP_TIMEOUT_SECONDS` | `30` | MCP timeout in seconds; integer from 1 through 300. |
| `H1B_MCP_MAX_RESULT_CHARS` | `200000` | Maximum accepted tool-result characters; integer from 1000 through 1000000. |
| `H1B_CACHE_TTL_DAYS` | `30` | Company-cache lifetime; integer from 1 through 365 days. |
| `COMPANY_INTELLIGENCE_TTL_DAYS` | `30` | Source-backed company-dossier freshness window; integer from 1 through 365 days. Expiry marks saved evidence stale but never refreshes it automatically. |
| `H1B_ENRICH_MAX_COMPANIES_PER_RUN` | `50` | Maximum uncached companies researched per run; non-negative integer, with `0` meaning unlimited. |

Historical H-1B data is advisory evidence. It cannot confirm a current
sponsorship policy or hard-reject a job.

For the bundled Docker service, leave these values at their defaults in `.env`
and start the `h1b` profile with:

```bash
docker compose -f compose.yaml -f compose.h1b.yaml --profile h1b up --build
```

The override injects a private `http://h1b-job-search-mcp:8000/mcp` URL only
for that profile. A container cannot use `localhost` to reach its companion
service.

## Hosted Stripe billing

Billing is disabled in local mode. See [Stripe deployment setup](stripe-billing.md)
for supported prices, customer portal configuration and signed webhooks.

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `STRIPE_ENABLED` | `false` | Enables member payment collection in hosted mode; requires keys, price mappings and an HTTPS APP_BASE_URL. |
| `STRIPE_MANAGED_PAYMENTS_ENABLED` | `false` | Enables Stripe's merchant-of-record Checkout per session. Requires eligible digital products and explicitly tax-inclusive prices. Stripe controls payment methods and local-currency presentment. |
| `STRIPE_SECRET_KEY` | empty | Deployment-owned Stripe server credential. Never exposed to the browser or read from tenant overlays. |
| `STRIPE_WEBHOOK_SECRET` | empty | Signing secret for the deployed Stripe webhook endpoint. |
| `STRIPE_CREDIT_PRICES` | `{}` | JSON map from one-time USD Stripe price IDs to durable credit amounts in integer USD micro-units. |
| `STRIPE_SUBSCRIPTION_PRICES` | `{}` | JSON map from recurring USD Stripe price IDs to existing paid quota tier IDs. Billing intervals must match tier cycles. |
| `STRIPE_PORTAL_CONFIGURATION_ID` | empty | Optional customer portal configuration; empty uses Stripe's default. Enable card updates, invoices and period-end cancellation; disable plan and quantity changes. |

## Gmail and platform mail

| Variable | Default | Accepted values and purpose |
| --- | --- | --- |
| `GOOGLE_OAUTH_CLIENT_ID` | empty | Google OAuth web application client used for sign-in. |
| `GOOGLE_OAUTH_CLIENT_SECRET` | empty | Platform Google OAuth Web application secret. |
| `WORKSPACE_ALLOW_NON_AGENT_REST` | `true` | Allow the standalone deterministic Gmail CLI to use REST. |
| `WORKSPACE_AGENT_OAUTH_CLIENT_ID` | `empty` | Dedicated Google AI agent OAuth web client for Gmail MCP. Register /api/gmail/callback. |
| `WORKSPACE_AGENT_OAUTH_CLIENT_SECRET` | `empty` | Secret for the dedicated Gmail agent client. |
| `WORKSPACE_MCP_USAGE_DB` | `empty` | Shared SQLite usage ledger path for processes using the same Cloud project. Defaults to the workspace storage root. |
| `WORKSPACE_MCP_DAILY_BUDGET` | `4500` | Background unit limit per project and Pacific day, 1–4500. Interactive operations can use 500 additional units. |
| `WORKSPACE_MCP_MAX_CONCURRENCY` | `4` | Concurrent Gmail tool calls per project on shared storage, 1–4. |
| `WORKSPACE_RAW_DATA_TTL_DAYS` | `7` | Gmail body, snippet and contextual draft lifetime, 1–7 days. |
| `WORKSPACE_DERIVED_DATA_TTL_DAYS` | `30` | Gmail evidence and classification cache lifetime, 1–30 days. |
| `MICROSOFT_OAUTH_CLIENT_ID` | empty | Server-side Microsoft OAuth app client ID for Outlook and Microsoft 365 mailbox connections. See [email provider setup](mailbox-connections.md#microsoft-administrator-setup). |
| `MICROSOFT_OAUTH_CLIENT_SECRET` | empty | Server-side Microsoft OAuth app client secret for mailbox connections. |
| `GMAIL_SYNC_INTERVAL_HOURS` | `6` | Hosted Gmail scheduler interval; non-negative integer, with `0` disabling the scheduler. |
| `FOLLOW_UP_DAYS` | `14` | Age at which stale-application reminders are proposed; non-negative integer, with `0` disabling reminders. |
| `INTERVIEW_REMINDER_HOURS` | `24` | Lead time for upcoming-interview reminders; non-negative integer, with `0` disabling these reminders. |
| `OFFER_DEADLINE_REMINDER_DAYS` | `2` | Lead time for offer-deadline reminders; non-negative integer, with `0` disabling these reminders. |
| `GMAIL_MAX_MESSAGES` | `50` | Positive page size, capped at 50 threads for Gmail MCP and 100 items for other mailboxes. Also limits recent draft context. `sync-status` uses its own `--max-results`. |
| `GMAIL_SYNC_MAX_PAGES` | `20` | Maximum processing pages per web/scheduled sync, 1–200. Remaining work resumes on the next sync. |
| `GMAIL_MAX_AI_CALLS` | `20` | Maximum optional AI classifications per sync, 0–200. `0` uses deterministic rules only. |
| `RESEND_API_KEY` | empty | Resend HTTPS mail credential. When present, Resend wins over SMTP. |
| `MAIL_FROM` | empty | Backend-neutral sender address; falls back to `SMTP_FROM`. |
| `SMTP_HOST` | empty | SMTP server; blank selects the null mailer unless Resend is configured. |
| `SMTP_PORT` | `587` | SMTP port; integer from 1 through 65535. |
| `SMTP_USERNAME` | empty | SMTP authentication username. Blank skips SMTP authentication. |
| `SMTP_PASSWORD` | empty | SMTP authentication password. |
| `SMTP_FROM` | empty | SMTP sender and fallback for `MAIL_FROM`. |
| `SMTP_STARTTLS` | `true` | Enables SMTP STARTTLS. |

The local CLI Gmail flow uses `config/gmail_credentials.json` instead of the
platform OAuth variables. Railway plans below Pro block outbound SMTP. Use the
Resend backend unless the deployment plan supports SMTP egress.
