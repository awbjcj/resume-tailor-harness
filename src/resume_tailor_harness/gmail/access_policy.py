"""Server-selected data purpose. Only the standalone, deterministic CLI can open REST."""

from enum import Enum

from resume_tailor_harness.config import get_settings
from resume_tailor_harness.gmail.errors import GmailApiError


class AccessPurpose(Enum):
    SYNC = "sync"
    SCHEDULED_SYNC = "scheduled_sync"
    DRAFT_CONTEXT = "draft_context"
    SAVE_DRAFT = "save_draft"
    RULES_CLI = "rules_cli"


def open_rules_service(purpose: AccessPurpose):
    if (
        purpose is not AccessPurpose.RULES_CLI
        or not get_settings().workspace_allow_non_agent_rest
    ):
        raise GmailApiError("Direct Gmail access is disabled for this operation.")
    from resume_tailor_harness.gmail.auth import build_gmail_service_interactive

    return build_gmail_service_interactive()
