"""Short-lived user decisions for a suspended manual Gmail read."""

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

from resume_tailor_harness.gmail.errors import GmailApiError
from resume_tailor_harness.gmail.mcp_transport import ReadApproval

_WAIT_SECONDS = 120
_lock = Lock()


@dataclass
class PendingReadApproval:
    prompt: ReadApproval
    id: str = field(default_factory=lambda: uuid4().hex)
    expires_at: float = field(default_factory=lambda: monotonic() + _WAIT_SECONDS)
    ready: Event = field(default_factory=Event)
    choice: str | None = None


_pending: dict[str, PendingReadApproval] = {}


def pending_approval(run_id: str) -> PendingReadApproval | None:
    with _lock:
        pending = _pending.get(run_id)
        if pending is None or monotonic() >= pending.expires_at:
            return None
        return pending


def decide(run_id: str, approval_id: str, choice: str) -> bool:
    with _lock:
        pending = _pending.get(run_id)
        if (
            pending is None
            or monotonic() >= pending.expires_at
            or pending.id != approval_id
            or choice not in dict(pending.prompt.choices)
        ):
            return False
        _pending.pop(run_id)
        pending.choice = choice
        pending.ready.set()
        return True


def wait_for_decision(
    run_id: str, prompt: ReadApproval, checkpoint: Callable[[], None]
) -> str:
    checkpoint()
    pending = PendingReadApproval(prompt)
    with _lock:
        _pending[run_id] = pending
    try:
        while True:
            remaining = max(0.0, pending.expires_at - monotonic())
            pending.ready.wait(timeout=min(0.25, remaining))
            checkpoint()
            if remaining == 0:
                # Synchronize with a decision made just before expiry.
                with _lock:
                    if not pending.ready.is_set():
                        raise GmailApiError(
                            "Gmail approval expired. Start Sync Gmail again to continue."
                        )
            if pending.ready.is_set():
                assert pending.choice is not None
                return pending.choice
    finally:
        with _lock:
            _pending.pop(run_id, None)
