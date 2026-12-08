# Gmail synchronization and drafts

Open **Settings → Email & notifications** and connect the dedicated Gmail agent OAuth client. Existing installations need fresh consent. Google sign-in uses the platform sign-in client. Each workspace stores its Gmail agent grant in `gmail_mcp_token.json`. The separate deterministic `sync-status` CLI retains its own credentials and can be disabled with `WORKSPACE_ALLOW_NON_AGENT_REST=false`. See [configuration](configuration.md).

## Reading mail

Manual and scheduled syncs search recruiting mail through Google's hosted Gmail MCP service. The first search spans the preceding 90 days. Later passes overlap the previous watermark by 24 hours. A search page contains at most 50 thread IDs. The app expands accessible threads, checks message dates and labels, and loads a bounded body only when matching or classification needs it.

Each window has a fixed upper bound. The app persists the page before expanding it, commits each processed message and completes the page before advancing. Cancellation, quota exhaustion and transient errors leave the unfinished window available to resume. An expired page token can restart the same window once. The `has_more` flag covers remaining pages and deferred classifications. Tenant, connection and message ID identify a receipt. An old thread can contribute a new incoming message.

Google can ask for approval before searching or reading mail even after OAuth consent. Start **Sync Gmail** in the app to review that request and continue the same sync. When Google offers **Always allow this tool**, choosing it can also authorize that read tool for future scheduled syncs. If Google requires approval each time, use manual sync for those reads. Declining or leaving the prompt unanswered stops the pass and keeps committed progress.

Search may omit messages under Gmail security policy. Messages restored from trash or imported outside the overlap, historical deletions and label-only updates can escape discovery. Review those cases in Gmail. Restricted mail is never sought through another transport. The MCP message date is used when an internal timestamp is unavailable.

## Decisions and drafts

Rules run before optional AI classification. Employer, requisition and chronology checks still govern proposals. The documented MCP message fields do not supply the trusted authentication headers used by the existing automatic rejection rule. These messages require review. User decisions and independent application records survive disconnection.

The draft writer searches for the selected employer and uses the latest matching incoming context. A reply references the original Gmail message ID. A user save can present a Google confirmation and grants at most one write per approval. Canceling stops the operation. A write with an uncertain outcome is held for reconciliation. For a creation with no confirmed draft ID, inspect Gmail Drafts before creating anything else. Updates check the remote MIME draft for attachments and refuse to write when the attachment state is unsafe. Avoid editing the same draft in Gmail during a save because the provider has no documented conditional update. Sending is outside the available tools.

## Storage and quotas

- The default lifetime of raw bodies, snippets, evidence excerpts and drafts generated from Gmail context is seven days. Metadata, decisions, expired search checkpoints and proposal links use a 30-day horizon. Retention runs hourly and on access. A stopped instance resumes cleanup when restarted.
- Disconnect removes local credentials, receipts, checkpoints, automation consent and Gmail-linked evidence from the workspace. It attempts Google-side revocation and does not remove anything in the user's Gmail mailbox. If Google cannot confirm revocation, check the account's third-party access page. Independent local drafts retain their text after remote bindings are cleared. User-maintained jobs, statuses and history are preserved.
- Application-managed backups omit Gmail grant files and remove Gmail evidence from workspace database copies. Existing external archives have their own custody and expiry requirements.
- On first migration the application retires old Gmail REST-derived caches and contextual drafts. Preview with `python scripts/preview_gmail_retention.py PATH_TO_TEST_SNAPSHOT`. This opens the supplied SQLite database read-only and runs the migration on an in-memory copy. Use a synthetic snapshot for development.
- The app counts attempts and observed successful units separately. Search costs ten units; each individual thread/message/draft call costs one. Discovery reserves an additional conservative local unit. At the default budget it warns at 3,500, slows scheduled reads at 4,000, and stops background reads at 4,500. Interactive reads and saves share the remaining 500 units. The window resets at midnight Pacific. Separate apps or hosts using the same project need a common usage ledger or externally allocated budgets. The ledger represents only participating clients.

The service validates the allowed tool names and parameters against the server's tool directory before use. A missing tool, changed schema, denied scope or failed connection stops the affected operation. Troubleshoot with the [official Gmail MCP setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server), [tool reference](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/search_threads) and [quota table](https://developers.google.com/workspace/gmail/api/guides/quotas).
