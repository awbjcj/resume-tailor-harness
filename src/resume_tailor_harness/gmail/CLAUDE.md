# Gmail integration developer reference

- Additional transports live in `mailboxes/` and `services/mailboxes.py`.
  They normalize read-only IMAP/Microsoft Graph messages into `EmailMessage`
  and reuse `MessageProcessor.process_emails`. Receipts keep separate account
  and message identities; proposal chronology spans accounts, while explicit
  Gmail cleared-proposal recovery remains scoped to the connected Gmail account.
  The existing scheduler now includes these mailboxes. See
  `docs/mailbox-connections.md` for limits, OAuth setup, and secret custody.

- The server selects an access purpose. Web and scheduler Gmail reads, contextual
  drafts and user saves use the hosted MCP transport. The standalone rule-only
  CLI can use REST through `access_policy.open_rules_service`. A transport
  failure must preserve the boundary. See `docs/gmail-sync.md` for recovery.
- The web callback reconciles actual granted scopes before persisting the
  tenant's separate AI agent token. Keep the sign-in client and Gmail client
  independent. Keep Gmail token mutation, source cleanup and writes under
  the tenant connection lock. Local reminders also run without a Gmail token.
- The official MCP directory is verified on session use. Bound retries to reads;
  an ambiguous write requires reconciliation. Logs may contain tool names,
  latency, counts or coarse errors. Never log provider payloads or credentials.
- Only a manual sync can pause for interactive Google read approval. Keep the
  original arguments and opaque state in the worker. The run owner can choose
  only an offered option on the current, unexpired request. Scheduled reads
  must stop if approval is required. See `mcp_transport.py::_resume_read`
  and `api/runs/gmail_approval.py`. Read approval never grants a draft write.
- `mcp_scan.py` freezes each bounded recruiting window, stages thread IDs,
  deduplicates messages and advances only after processing. Keep the
  Google-filtered result boundary and treat absent authentication as unknown.
  The history scanner in `scan.py` represents the historical REST contract.

- **Company identity is only a candidate match.** Hydrate recruiting/company
  candidates before matching so HTML-only messages and body-only requisitions
  work. Prefer an exact JR/R/REQ reference from the job URL/source identity;
  otherwise use a unique role title for multiple applications at one company.
  Ambiguous or explicitly different requisitions must not update an arbitrary
  application. With explicit opt-in, only a future authenticated Gmail rejection
  with an exact employer and requisition can advance a Submitted application.
  Match the full registered sender domain against the tracked job links. Wait
  for all discovery lanes to catch up and record the decision as a timeline
  event in the same transaction that accepts its proposal.
- **Precision precedes a guessed decision.** Rules require decision phrases,
  discard quoted history, and avoid receipt/marketing/conditional messages.
  AI returns structured labels with confidence >= 0.9 and an exact evidence quote;
  ungrounded answers are discarded. `catalog.py` refreshes narrow scalar matching
  inputs at each page boundary, so committed Job/Application edits are visible
  without retaining expired ORM rows. Company/domain and requisition indexes
  rebuild only when matching inputs change; status refreshes do not invalidate
  classifications. A prior message-to-application association cannot transfer
  silently when another job is archived. Cached unmatched messages are reconsidered
  when the application catalog changes, without rereading available evidence.
- **Chronology spans runs.** Select the latest cached decision per application,
  using Gmail's receipt timestamp, so later backfill pages cannot resurrect old
  stages. Supersede older pending Gmail proposals; keep accepted/dismissed/cleared
  identities. Before normal proposal reconciliation, revalidate stale cached
  decisions for affected applications in bounded batches, reusing classifications
  and preserving bound identities and chronology tie-breaks. Explicit
  `POST /api/gmail/sync` with `reviewCleared: true` can restore
  a legacy cleared proposal from the latest current-revision cached decision;
  accepted/dismissed decisions stay put. Clearing run history preserves proposals.
  Automatically superseded cards become pending again if corrections make them
  the latest valid decision; this never revives an explicit Accept/Dismiss choice.
  Acceptance atomically claims a still-pending notification and applies
  only a forward transition against the current application status. A workspace
  lock serializes manual/scheduled syncs, including separate SQLite workers.
- **Cache custody.** `gmail_receipts` stores normalized metadata and at most 4,000
  body characters, not attachments. It is tenant/account-scoped and cleared by a
  jobs/all workspace reset. Bump `PROCESSING_VERSION` when decision semantics change.
  Completed classifications, including `none`, are fingerprinted by classifier
  input, rules version, and effective AI availability (budget and tenant provider
  funding), independently of the application catalog. Adding credentials must
  reconsider rules-only abstentions without rereading cached email evidence.
  Version v4 invalidates legacy receipts that omitted provider availability.
  Rematching must reuse them; failed/deferred classifications remain retryable.
  Gmail retention and disconnection retire source data. See `docs/gmail-sync.md`.
