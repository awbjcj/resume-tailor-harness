"""A separate, tenant-owned OAuth grant for the official Gmail MCP service."""

import json
import secrets
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from filelock import FileLock, Timeout
from sqlmodel import Session

from resume_tailor_harness.config import Settings
from resume_tailor_harness.gmail import auth
from resume_tailor_harness.gmail.errors import GmailApiError, GmailNotConnected
from resume_tailor_harness.progress import atomic_write_text
from resume_tailor_harness.tenancy.context import current_context

FILENAME = "gmail_mcp_token.json"


def token_path(data_dir: Path | None = None) -> Path:
    return auth.token_path(data_dir).with_name(FILENAME)


@contextmanager
def connection_lock(data_dir: Path | None, *, wait: bool = False):
    path = token_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(path) + ".lock", timeout=0, is_singleton=True)
    try:
        lock.acquire(timeout=-1 if wait else 0)
    except Timeout as exc:
        raise GmailApiError(
            "Another Gmail operation is running. Try again shortly."
        ) from exc
    try:
        yield
    finally:
        lock.release()


def credentials(data_dir, engine, settings: Settings):
    from resume_tailor_harness.gmail.retention import disconnect_data

    path = token_path(data_dir)
    with connection_lock(data_dir):
        if not path.exists():
            return None
        creds = auth._load_credentials(path, remove_revoked=False)
        if (
            creds is not None
            and creds.client_id != settings.workspace_agent_oauth_client_id
        ):
            return None
        if creds is None:
            with Session(engine) as session:
                disconnect_data(session)
            path.unlink(missing_ok=True)
            return None
        return creds


def install(raw: str, data_dir: Path, engine):
    from resume_tailor_harness.gmail.retention import disconnect_data

    grant = json.loads(raw)
    # The MCP service has no getProfile tool. Treat each successful consent
    # as a new connection so even switching Google accounts cannot reuse mail.
    grant["account"] = secrets.token_hex(24)
    path = token_path(data_dir)
    with connection_lock(data_dir), Session(engine) as session:
        disconnect_data(session)
        atomic_write_text(path, json.dumps(grant), root=path.parent)
        if current_context() is not None:
            auth.delete_token(data_dir)  # Superseded hosted REST grant.


def identity(creds) -> str:
    if not creds or not creds.account:
        raise GmailNotConnected(
            "Connect Gmail in Settings to authorize Workspace access."
        )
    return "mcp-" + sha256(creds.account.encode()).hexdigest()
