"""Historical REST pages for exercising matcher, classifier and cache regression cases offline."""

from sqlmodel import col, select

from resume_tailor_harness.gmail.client import (
    EmailMessage,
    authored_text,
    batch_read_messages,
    email_from_payload,
    extract_body,
)
from resume_tailor_harness.gmail.processing import MessageProcessor
from resume_tailor_harness.gmail.scan import HISTORY_TYPES, LANES, MailboxScanner
from resume_tailor_harness.gmail.tables import GmailReceipt


class HistoricalProcessor(MessageProcessor):
    def process(
        self, ids: list[str], *, recruiting: bool, refresh: bool = False
    ) -> None:
        if not ids:
            return
        self.catalog.refresh(self.session)
        existing = {
            row.message_id: row
            for row in self.session.exec(
                select(GmailReceipt).where(
                    GmailReceipt.account == self.account,
                    col(GmailReceipt.message_id).in_(ids),
                )
            ).all()
        }
        # History can rediscover a message already read by a backfill. Its
        # content is unchanged; only previously excluded/missing messages need
        # new metadata to detect recovery from spam/trash or a missing read.
        refresh_ids = {
            mid
            for mid in ids
            if refresh
            and (
                mid not in existing
                or not existing[mid].email_json
                or not existing[mid].email_json.get("incoming", True)
            )
        }
        work = [
            mid
            for mid in ids
            if mid in refresh_ids
            or mid not in existing
            or existing[mid].revision != self.catalog.revision
            or (
                recruiting
                and existing[mid].email_json
                and not existing[mid].email_json.get("recruiting_candidate")
            )
        ]
        self.stats["cached"] += len(ids) - len(work)
        fresh = [mid for mid in work if mid in refresh_ids or mid not in existing]
        metadata = (
            batch_read_messages(self.service, fresh, checkpoint=self.checkpoint)
            if fresh
            else {}
        )
        self.stats["metadata_reads"] += len(fresh)
        emails: dict[str, EmailMessage] = {}
        for mid in work:
            if mid in existing and existing[mid].email_json and mid not in refresh_ids:
                email = EmailMessage(**existing[mid].email_json)
                email.recruiting_candidate |= recruiting
                emails[mid] = email
                # Rematching still reuses saved evidence, even when the catalog
                # revision changed or classification needs another attempt.
                self.stats["cached"] += 1
            elif metadata.get(mid) is not None:
                emails[mid] = email_from_payload(
                    mid, metadata[mid] or {}, recruiting=recruiting
                )
                if mid in existing and emails[mid].incoming:
                    emails[mid].body = existing[mid].email_json.get("body")
        body_ids = [
            mid
            for mid, email in emails.items()
            if email.incoming
            and email.body is None
            and (
                email.recruiting_candidate
                or self.catalog.matcher.company_candidates(email)
                or self.catalog.matcher.match(email)
            )
        ]
        bodies = (
            batch_read_messages(
                self.service, body_ids, full=True, checkpoint=self.checkpoint
            )
            if body_ids
            else {}
        )
        self.stats["body_reads"] += len(body_ids)
        for mid in body_ids:
            if bodies[mid] is None:
                emails.pop(mid)
            else:
                emails[mid].body = authored_text(
                    extract_body((bodies[mid] or {}).get("payload", {}))
                )
        affected: set[int] = set()
        for mid in work:
            self.checkpoint()
            receipt = existing.get(mid) or GmailReceipt(
                account=self.account, message_id=mid
            )
            if receipt.application_id is not None:
                affected.add(receipt.application_id)
            self._record(receipt, emails.get(mid))
            if receipt.application_id is not None:
                affected.add(receipt.application_id)
            self.session.add(receipt)
        self.session.flush()
        self._propose_latest(affected)
        self.stats["processed"] += len(work)


def scan_pages(service, session, warn, classifier, reporter, settings):
    page_size = min(settings.gmail_max_messages, 500)
    scanner = MailboxScanner(service, session, warn)
    processor = HistoricalProcessor(
        service, session, scanner.account, classifier, reporter.checkpoint
    )
    # Snapshot stale work once: deferred AI/errors must not spin within this
    # run. Oldest attempts first keep one failing message from starving others.
    stale = processor.stale_ids(page_size)
    for page in range(settings.gmail_sync_max_pages):
        reporter.checkpoint()
        lane = scanner.next_lane(cached=bool(stale))
        if lane is None:
            break
        if lane == "cached":
            ids, stale = stale, []
        else:
            ids = scanner.take(lane, page_size)
        processor.process(
            ids,
            recruiting=lane not in ("inbox", "cached"),
            refresh=lane in HISTORY_TYPES,
        )
        scanner.complete(lane, len(ids))
        session.commit()
        reporter.step(
            page + 1,
            label=f"Processed {processor.stats['processed']} emails; reused {processor.stats['cached']} cached results",
        )
    return processor, any(scanner.has_work(lane) for lane in LANES)
