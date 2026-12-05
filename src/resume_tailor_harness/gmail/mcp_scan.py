"""Recruiting-only Gmail searches with a frozen upper bound and durable per-thread progress."""

import time
from copy import deepcopy

from sqlmodel import Session, col, select

from resume_tailor_harness.gmail.classify import _rule_label
from resume_tailor_harness.gmail.client import BACKFILL_QUERY, EmailMessage
from resume_tailor_harness.gmail.errors import GmailApiError
from resume_tailor_harness.gmail.mcp_budget import BudgetExhausted
from resume_tailor_harness.gmail.mcp_transport import (
    GmailMcp,
    PageExpired,
    UnavailableMessage,
)
from resume_tailor_harness.gmail.processing import MessageProcessor
from resume_tailor_harness.gmail.retention import expire_data
from resume_tailor_harness.gmail.tables import GmailReceipt, GmailSyncState

OVERLAP_SECONDS = 24 * 3600


class McpMailbox:
    def __init__(self, transport: GmailMcp):
        self.transport = transport

    def scan_pages(self, session: Session, warn, classifier, reporter, settings):
        expire_data(session)
        account = self.transport.account
        row = session.get(GmailSyncState, account) or GmailSyncState(account=account)
        cursor = deepcopy(row.cursors)
        processor = MessageProcessor(
            None, session, account, classifier, reporter.checkpoint
        )
        limit = min(settings.gmail_max_messages, 50)
        stale = processor.stale_ids(limit)
        if stale:
            receipts = session.exec(
                select(GmailReceipt).where(
                    GmailReceipt.account == account,
                    col(GmailReceipt.message_id).in_(stale),
                )
            ).all()
            processor.process_emails(
                [EmailMessage(**r.email_json) for r in receipts if r.email_json]
            )
            session.commit()
        now = int(time.time())
        if (
            self.transport.background
            and self.transport.budget.used() >= 4000
            and now - cursor.get("last_background", 0) < 12 * 3600
        ):
            warn(
                "Background Gmail reads are running every twelve hours to conserve quota."
            )
            return processor, True
        if self.transport.background:
            cursor["last_background"] = now
        upper = cursor.setdefault("until", now)
        lower = max(
            0,
            cursor["watermark"] - OVERLAP_SECONDS
            if "watermark" in cursor
            else upper - 90 * 86400,
        )
        query = f"{BACKFILL_QUERY} after:{lower} before:{upper}"

        def save():
            row.cursors = deepcopy(cursor)
            session.add(row)
            session.commit()

        save()
        try:
            for page in range(settings.gmail_sync_max_pages):
                reporter.checkpoint()
                if "pending" not in cursor:
                    args = {
                        "query": query,
                        "pageSize": limit,
                        "view": "THREAD_VIEW_IDS_ONLY",
                    }
                    if cursor.get("page"):
                        args["pageToken"] = cursor["page"]
                    try:
                        result = self.transport.call("search_threads", args)
                    except PageExpired:
                        if not cursor.get("page") or cursor.get("restarted"):
                            raise
                        cursor.pop("page")
                        cursor.pop("visited_pages", None)
                        cursor["restarted"] = True
                        save()
                        warn(
                            "A Gmail page cursor expired. Rechecking the saved search window."
                        )
                        continue
                    if result.get("omittedContent"):
                        warn(
                            "Google withheld some Gmail results under its security policy."
                        )
                    token = result.get("nextPageToken")
                    if token and (
                        token == cursor.get("page")
                        or token in cursor.get("visited_pages", [])
                    ):
                        raise GmailApiError("Gmail repeated a page cursor.")
                    cursor["pending"] = list(
                        dict.fromkeys(
                            thread["id"] for thread in result.get("threads", [])
                        )
                    )
                    cursor["next"] = token
                    save()
                while cursor["pending"]:
                    reporter.checkpoint()
                    thread = cursor["pending"][0]
                    try:
                        self._process_thread(
                            thread, lower, upper, processor, session, reporter, warn
                        )
                    except UnavailableMessage:
                        warn("A Gmail thread is unavailable.")
                    cursor["pending"].pop(0)
                    save()
                if cursor.get("page"):
                    cursor.setdefault("visited_pages", []).append(cursor["page"])
                cursor["page"] = cursor.pop("next")
                del cursor["pending"]
                reporter.step(
                    page + 1,
                    label=f"Processed {processor.stats['processed']} emails; reused {processor.stats['cached']} cached results",
                )
                if not cursor["page"]:
                    cursor = {
                        "watermark": upper,
                        "last_background": cursor.get("last_background", 0),
                    }
                    save()
                    return processor, False
                save()
        except BudgetExhausted as exc:
            warn(str(exc))
        return processor, True

    def _process_thread(self, thread, lower, upper, processor, session, reporter, warn):
        # search_threads may truncate messages even on a one-thread page.
        for email in self.transport.thread(thread):
            reporter.checkpoint()
            if (
                not email.incoming
                or not lower * 1000 <= email.internal_date < upper * 1000
            ):
                continue
            mid = email.message_id
            if not mid:
                raise GmailApiError("Gmail returned a message without an identity.")
            old = session.get(GmailReceipt, (self.transport.account, mid))
            if old is not None:
                processor.stats["cached"] += 1
                continue
            processor.stats["metadata_reads"] += 1
            matcher = processor.catalog.matcher
            if matcher.jobs and (
                _rule_label(email) == "none" or matcher.match(email) is None
            ):
                try:
                    self.transport.hydrate(email)
                    processor.stats["body_reads"] += 1
                except UnavailableMessage:
                    session.add(
                        GmailReceipt(
                            account=self.transport.account,
                            message_id=mid,
                            outcome="inaccessible",
                            revision=processor.catalog.revision,
                        )
                    )
                    session.commit()
                    warn("A Gmail message is unavailable.")
                    continue
            processor.process_emails([email])
            # An interruption in a long thread replays only unseen message IDs.
            session.commit()
