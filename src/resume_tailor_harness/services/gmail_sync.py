"""One bounded, resumable pass: discover changes → cache evidence → propose updates.

Shared by the manual POST /api/gmail/sync run and the scheduler tick, so
the two share the same proposal and opt-in automation policy.
"""

from __future__ import annotations

from contextlib import contextmanager, ExitStack
from pathlib import Path
from threading import Lock
from typing import Any, Protocol
from weakref import WeakValueDictionary

from filelock import FileLock, Timeout
from sqlalchemy import func
from sqlmodel import select

from resume_tailor_harness.config import Settings, get_settings
from resume_tailor_harness.db import get_session
from resume_tailor_harness.gmail import agent_auth
from resume_tailor_harness.gmail.mcp_scan import McpMailbox
from resume_tailor_harness.gmail.processing import MessageProcessor
from resume_tailor_harness.gmail.mcp_transport import AccessPurpose, ApproveRead, connect
from resume_tailor_harness.gmail.automation import apply_confirmed_rejections
from resume_tailor_harness.gmail.classify import (
    build_classifier_llm,
    classifier_available,
    SyncClassifier,
)
from resume_tailor_harness.gmail.errors import GmailApiError
from resume_tailor_harness.llm_runner import Runner
from resume_tailor_harness.tracking.tables import Notification


class MailboxScan(Protocol):
    """Provider-owned discovery delivers normalized email to the shared processor."""

    def scan_pages(self, session, warn, classifier, reporter, settings) -> tuple[MessageProcessor, bool]: ...


class _Unset:
    __slots__ = ()


_UNSET = _Unset()
_SYNC_LOCKS: WeakValueDictionary[str, Lock] = WeakValueDictionary()
_LOCK_GUARD = Lock()


@contextmanager
def _sync_lock(engine):
    """Serialize manual/scheduled work, including different server processes."""
    database = engine.url.database or ""
    with _LOCK_GUARD:
        key = str(engine.url)
        lock = _SYNC_LOCKS.get(key)
        if lock is None:
            lock = Lock()
            _SYNC_LOCKS[key] = lock
    if not lock.acquire(blocking=False):
        raise GmailApiError("A Gmail sync is already running for this workspace.")
    try:
        if (
            engine.url.get_backend_name() == "sqlite"
            and database
            and engine.url.query.get("mode") != "memory"
        ):
            try:
                with FileLock(
                    str(Path(database).resolve()) + ".gmail-sync.lock", timeout=0
                ):
                    yield
            except Timeout as exc:
                raise GmailApiError(
                    "A Gmail sync is already running for this workspace."
                ) from exc
        else:
            yield
    finally:
        lock.release()


def run_gmail_sync(
    engine: Any,
    reporter: Any,
    *,
    service: MailboxScan | None = None,
    llm: Runner | None | _Unset = _UNSET,
    data_dir: Path | None = None,
    settings: Settings | None = None,
    background: bool = False,
    review_cleared: bool = False,
    approve_read: ApproveRead | None = None,
) -> dict:
    reporter.checkpoint()
    reporter.begin(1, "Scanning Gmail")
    settings = settings or get_settings()
    with _sync_lock(engine), ExitStack() as stack:
        if service is None:
            stack.enter_context(agent_auth.connection_lock(data_dir))
            purpose = AccessPurpose.SCHEDULED_SYNC if background else AccessPurpose.SYNC
            transport = stack.enter_context(connect(data_dir, engine, settings, purpose))
            transport.approve_read = approve_read
            service = McpMailbox(transport)
        return _run_sync(engine, reporter, service, llm, settings, review_cleared=review_cleared)


def _run_sync(engine, reporter, service, llm, settings, *, review_cleared: bool = False) -> dict:
    warnings: list[str] = []

    def warn(message: str) -> None:
        if message not in warnings:
            warnings.append(message)

    ai_available = llm is not None and not isinstance(llm, _Unset)
    if isinstance(llm, _Unset) and settings.gmail_max_ai_calls > 0:
        try:
            ai_available = classifier_available()
        except Exception:  # noqa: BLE001 — optional AI configuration cannot block rules
            warn("AI classification is unavailable. Synced using email rules only.")
            # Keep the enabled fingerprint. If uncertain mail reaches the lazy
            # factory, its existing failure handler leaves it retryable.
            ai_available = True
    classifier = SyncClassifier(
        None if isinstance(llm, _Unset) else llm,
        build_classifier_llm if isinstance(llm, _Unset) else None,
        settings.gmail_max_ai_calls,
        warn,
        ai_available=ai_available,
    )
    reporter.begin(settings.gmail_sync_max_pages, "Syncing Gmail")
    with get_session(engine) as session:
        processor, discovery_pending = service.scan_pages(session, warn, classifier, reporter, settings)
        auto_applied = 0
        if not discovery_pending:
            reporter.checkpoint()
            auto_applied = apply_confirmed_rejections(session, processor.account, processor.catalog)
        if review_cleared:
            reporter.checkpoint()
            processor.restore_cleared_proposals()
            session.commit()
        has_more = discovery_pending or bool(processor.stale_ids(1))
        pending = session.exec(
            select(func.count())
            .select_from(Notification)
            .where(Notification.state == "pending")
        ).one()
        stats = {**processor.stats, "ai_calls": classifier.calls, "auto_applied": auto_applied}
    if has_more:
        reporter.step(
            1,
            label="More emails remain. Progress is saved; the next sync continues where this one stopped.",
        )
    for warning in warnings:
        reporter.step(1, label=warning)
    reporter.step(
        1,
        label=(
            "Done with warnings"
            if warnings
            else "Sync complete; more emails remain" if has_more else "Done"
        ),
    )
    return {
        "pending": pending,
        "has_more": has_more,
        "stats": stats,
        **({"warnings": warnings} if warnings else {}),
    }
