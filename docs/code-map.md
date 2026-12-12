# Developer code map

Paths below are relative to [the Python package](../src/resume_tailor_harness/), except tests. For changes in a subsystem, read its guide and check the current implementation. For the system overview, see the [architecture blueprint](../Project_Architecture_Blueprint.md).

For repeatable workspace read measurements and regression checks, see the [performance log](PERF.md).

## Subsystem guides

- [API layer, runs, auth, job-scoped surfaces](../src/resume_tailor_harness/api/CLAUDE.md)
- [Core package: `llm_runner.py` provider seam, deployment, cross-cutting infra](../src/resume_tailor_harness/CLAUDE.md)
- [Tenancy (ADR-0003, ADR-0009)](../src/resume_tailor_harness/tenancy/CLAUDE.md)
- [Public network trust boundary (ADR-0008)](../src/resume_tailor_harness/security/CLAUDE.md)
- [Tailoring pipeline: fact-lock, review/scoring](../src/resume_tailor_harness/tailor/CLAUDE.md)
- [Career skill registry: hash verification, `SkillRef`, agent families](../src/resume_tailor_harness/career_skills/registry.py)
- [Agent prompts (registry + guidance layer)](../src/resume_tailor_harness/prompts/CLAUDE.md)
- [Rendering (template-id, Typst)](../src/resume_tailor_harness/render/CLAUDE.md)
- [Tracking / board: archive-delete-prune, redo, dedup](../src/resume_tailor_harness/tracking/CLAUDE.md)
- [Discovery pipeline: source priority, concurrency](../src/resume_tailor_harness/discovery/CLAUDE.md)
- [ATS/job-board connectors (detection, readers, Workday, Tesla/Google, pooled HTTP)](../src/resume_tailor_harness/discovery/connectors/CLAUDE.md)
- [H-1B sponsorship evidence](../src/resume_tailor_harness/h1b/CLAUDE.md)
- [Profile: coaching, GitHub harvest, synthesis](../src/resume_tailor_harness/profile/CLAUDE.md)
- [Skill taxonomy / skill groups](../src/resume_tailor_harness/taxonomy/CLAUDE.md)
- [Session substrate (coach, interview, Career Lab adapters)](../src/resume_tailor_harness/sessions/CLAUDE.md)
- [Career Lab](../src/resume_tailor_harness/career_lab/CLAUDE.md)
- [Gmail integration](../src/resume_tailor_harness/gmail/CLAUDE.md)
- [Calendar export (`.ics`, RFC 5545, reminder lead-time split)](../src/resume_tailor_harness/calendar/CLAUDE.md)
- [Services layer: settings bundle](../src/resume_tailor_harness/services/CLAUDE.md)
- [Agent-quality evals: how to run them, what the numbers mean](../evals/README.md)

## Implementation entry points

| File | Responsibility |
| --- | --- |
| [`llm_runner.py`](../src/resume_tailor_harness/llm_runner.py) | `build_model` provider seam + `AgentRunner` adapter |
| [`tenancy/quota_queries.py`](../src/resume_tailor_harness/tenancy/quota_queries.py) | Admin cost allowance filters, page-level usage and tier totals. [`tenancy/quotas.py`](../src/resume_tailor_harness/tenancy/quotas.py) owns renewal and ledger writes. |
| [`profile/corpus.py`](../src/resume_tailor_harness/profile/corpus.py) | Source registry: manifest + add/remove + legacy migration |
| [`profile/matrix.py`](../src/resume_tailor_harness/profile/matrix.py) | Derived skill matrix + overrides (ban/alias/forbid/category) |
| [`taxonomy/groups.py`](../src/resume_tailor_harness/taxonomy/groups.py) | Skill-group vocabulary + durable token-to-group taxonomy + delta classifier |
| [`profile/synthesis.py`](../src/resume_tailor_harness/profile/synthesis.py) | Verified synthesis: deck → excerpt-backed facts (synthesize → verify → one repair round) |
| [`profile/fragments.py`](../src/resume_tailor_harness/profile/fragments.py) | Fragment cache walk: one cache/staleness policy, per-mode producers (literal, synthesis, project), concurrent production |
| [`profile/github_harvest.py`](../src/resume_tailor_harness/profile/github_harvest.py) | Deterministic GitHub project-source selection, materialization, supersession, and cleanup |
| [`profile/project_extractor.py`](../src/resume_tailor_harness/profile/project_extractor.py) | Project-only structured extraction that cannot emit employment or education facts |
| [`profile/coach.py`](../src/resume_tailor_harness/profile/coach.py) | Coach turn validation, topic-aware context, and structured-output agents |
| [`profile/depth.py`](../src/resume_tailor_harness/profile/depth.py) | Evidence-owner supply, agenda seeds, and safe unmined-source question material |
| [`profile/aspects.py`](../src/resume_tailor_harness/profile/aspects.py) | Closed bullet-aspect vocabulary shared by extraction and depth measurement |
| [`tailor/depth.py`](../src/resume_tailor_harness/tailor/depth.py) | Advisory rendered-depth measurement against the source-clamped owner plan |
| [`interview/agent.py`](../src/resume_tailor_harness/interview/agent.py) | Mock Interviewer persona, turn/debrief validation, transcript elision |
| [`services/profile_coach.py`](../src/resume_tailor_harness/services/profile_coach.py) | Coach session turns, draft approval, recap, rebuild, and impact orchestration |
| [`sessions/store.py`](../src/resume_tailor_harness/sessions/store.py) | Shared persistence and lifecycle for turn-based sessions (ADR 0006) |
| [`discovery/connectors/detect.py`](../src/resume_tailor_harness/discovery/connectors/detect.py) | ATS detection (singleton → L1 → L2) |
| [`discovery/connectors/companies.py`](../src/resume_tailor_harness/discovery/connectors/companies.py) | Dispatch table + per-URL fail isolation |
| [`discovery/scraper/dashboard.py`](../src/resume_tailor_harness/discovery/scraper/dashboard.py) | Opt-in learned-recipe browser replay; cache in `data/scraper_recipes/` |
| [`discovery/connectors/workday.py`](../src/resume_tailor_harness/discovery/connectors/workday.py) | Workday CXS list → gate → detail |
| [`discovery/connectors/tesla.py`](../src/resume_tailor_harness/discovery/connectors/tesla.py) | Tesla visible-browser portal: state capture + same-origin detail fetches |
| [`discovery/connectors/google.py`](../src/resume_tailor_harness/discovery/connectors/google.py) | Google Careers results parser |
| [`discovery/connectors/text.py`](../src/resume_tailor_harness/discovery/connectors/text.py) | Relevance gates + `html_to_text` |
| [`job_description.py`](../src/resume_tailor_harness/job_description.py) | Pure description normalization and previews shared by ingestion and board reads |
| [`discovery/connectors/runner.py`](../src/resume_tailor_harness/discovery/connectors/runner.py) | Pull orchestration: concurrent fetch (bounded by `pull_concurrency`), serial canonical-order ingest, `+N added` telemetry |
| [`concurrency.py`](../src/resume_tailor_harness/concurrency.py) | `gather_isolated` — ordered, error-isolated async fan-out |
| [`discovery/ingest.py`](../src/resume_tailor_harness/discovery/ingest.py) | Ingest and source priority, with merge decisions in `discovery/merge.py` |
| [`tracking/dedup.py`](../src/resume_tailor_harness/tracking/dedup.py) | `compute_dedup_key` combines normalized company and title. Location compatibility is checked separately. |
| [`tests/test_discovery_ingest.py`](../tests/test_discovery_ingest.py) | Ingest + dedup + priority tests |
| [`settings_sections.py`](../src/resume_tailor_harness/settings_sections.py) | Single enumeration of customizable settings: bundle scope + reset targets |
| [`tracking/event_vocab.py`](../src/resume_tailor_harness/tracking/event_vocab.py) | Closed event vocabularies + kind→status mapping + funnel order |
| [`tracking/status_rules.py`](../src/resume_tailor_harness/tracking/status_rules.py) | Progression-vs-terminal application status (ADR-0012) |
| [`services/application_events.py`](../src/resume_tailor_harness/services/application_events.py) | Timeline event validation, sequencing, status advancement |
| [`tracking/timeline_pivot.py`](../src/resume_tailor_harness/tracking/timeline_pivot.py) | Event log → application rows; the one source for grid, CSVs, exports |
| [`tracking/funnel.py`](../src/resume_tailor_harness/tracking/funnel.py) | Sankey flow edges + median stage cycle times |
