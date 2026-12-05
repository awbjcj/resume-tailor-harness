"""Workspace mail evidence has a fixed lifetime independent of cache hits or rematching."""

import re
from datetime import datetime, timedelta

from sqlalchemy import delete, inspect, or_, update
from sqlmodel import Session, col, select

from resume_tailor_harness.config import get_settings
from resume_tailor_harness.gmail.tables import (
    GmailAutomationPreference,
    GmailReceipt,
    GmailSyncState,
)
from resume_tailor_harness.tracking.tables import (
    ApplicationEvent,
    EmailDraft,
    Notification,
    utcnow,
)


def _gmail_notice():
    # Before account-qualified IDs, only Gmail produced mailbox proposals.
    return (col(Notification.proposed_status) != "") & ~col(
        Notification.message_id
    ).startswith("mailbox:")


def _clear_bindings(session, condition):
    session.execute(
        delete(EmailDraft).where(
            condition, col(EmailDraft.gmail_thread_id).is_not(None)
        )
    )
    session.execute(
        update(EmailDraft)
        .where(condition)
        .values(
            gmail_draft_id=None,
            gmail_source_account=None,
            gmail_saved_hash=None,
            state="generated",
        )
    )


def disconnect_data(session: Session):
    """The tenant has a single Gmail connection. Preserve other mailboxes and application history."""
    session.execute(
        delete(GmailReceipt).where(~col(GmailReceipt.account).startswith("mailbox-"))
    )
    session.execute(
        delete(GmailSyncState).where(
            ~col(GmailSyncState.account).startswith("mailbox-")
        )
    )
    session.execute(delete(GmailAutomationPreference))
    session.execute(delete(Notification).where(_gmail_notice()))
    _clear_bindings(
        session,
        or_(
            col(EmailDraft.gmail_thread_id).is_not(None),
            col(EmailDraft.gmail_draft_id).is_not(None),
            col(EmailDraft.gmail_source_account).is_not(None),
        ),
    )
    session.commit()


def expire_data(session: Session, now: datetime | None = None):
    settings = get_settings()
    now = now or utcnow()
    raw = now - timedelta(days=settings.workspace_raw_data_ttl_days)
    derived = now - timedelta(days=settings.workspace_derived_data_ttl_days)
    gmail = ~col(GmailReceipt.account).startswith("mailbox-")
    session.execute(
        delete(GmailReceipt).where(gmail, col(GmailReceipt.fetched_at) <= derived)
    )
    # SQLite JSON functions avoid materializing the tenant's historical mailbox.
    from sqlalchemy import func

    cursor_age = func.coalesce(
        func.json_extract(col(GmailSyncState.cursors), "$.until"),
        func.json_extract(col(GmailSyncState.cursors), "$.watermark"),
    )
    session.execute(
        delete(GmailSyncState).where(
            col(GmailSyncState.account).startswith("mcp-"),
            cursor_age <= int(derived.timestamp()),
        )
    )
    email = col(GmailReceipt.email_json)
    session.execute(
        update(GmailReceipt)
        .where(
            gmail,
            col(GmailReceipt.fetched_at) <= raw,
            or_(
                func.json_extract(email, "$.body") != "",
                func.json_extract(email, "$.snippet") != "",
            ),
        )
        .values(email_json=func.json_set(email, "$.body", None, "$.snippet", ""))
    )
    session.execute(
        delete(Notification).where(
            _gmail_notice(), col(Notification.created_at) <= derived
        )
    )
    session.execute(
        update(Notification)
        .where(
            _gmail_notice(),
            col(Notification.created_at) <= raw,
            col(Notification.evidence) != "",
        )
        .values(evidence="")
    )
    session.execute(
        delete(EmailDraft).where(
            col(EmailDraft.gmail_thread_id).is_not(None),
            col(EmailDraft.created_at) <= raw,
        )
    )
    _clear_bindings(
        session,
        (col(EmailDraft.created_at) <= derived)
        & col(EmailDraft.gmail_source_account).is_not(None),
    )
    session.commit()


def upgrade_workspace(engine):
    """Retire pre-MCP cache rows once so a Graph/IMAP rematch cannot feed REST mail to AI."""
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        draft_columns = {
            col["name"] for col in inspect(connection).get_columns("email_drafts")
        }
        for name in ("gmail_source_account", "gmail_reply_to", "gmail_saved_hash"):
            if name not in draft_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE email_drafts ADD COLUMN {name} VARCHAR"
                )
        receipt_columns = {
            col["name"] for col in inspect(connection).get_columns("gmail_receipts")
        }
        if "fetched_at" in receipt_columns:
            return
        connection.exec_driver_sql(
            "ALTER TABLE gmail_receipts ADD COLUMN fetched_at DATETIME"
        )
        connection.exec_driver_sql(
            "UPDATE gmail_receipts SET fetched_at = attempted_at"
        )
        with Session(bind=connection) as session:
            legacy_ids = select(Notification.message_id).where(_gmail_notice())
            keys = set(session.exec(legacy_ids))
            for event in session.exec(
                select(ApplicationEvent).where(
                    ApplicationEvent.source == "mailbox",
                    col(ApplicationEvent.notes).is_not(None),
                )
            ):
                notes = event.notes or ""
                if notes.startswith(
                    "Automatically applied from Gmail.\nhttps://mail.google.com/"
                ):
                    event.notes = "Automatically applied from Gmail."
                else:
                    match = re.search(r"(?:^|\n\n)Message: ([^\n]+)\n", notes)
                    if match and (match[1].startswith("gmail:") or match[1] in keys):
                        event.notes = notes[: match.start()] or None
            disconnect_data(session)
