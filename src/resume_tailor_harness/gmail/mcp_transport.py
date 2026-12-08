"""Stateless tools/call client for Google's hosted Gmail MCP v1 endpoint."""

import json
import logging
import random
import re
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from pathlib import Path

from resume_tailor_harness.config import Settings
from resume_tailor_harness.gmail import agent_auth, auth
from resume_tailor_harness.gmail.access_policy import AccessPurpose
from resume_tailor_harness.gmail.client import BODY_CHAR_LIMIT, EmailMessage
from resume_tailor_harness.gmail.errors import (
    GmailApiError,
    GmailNotConnected,
    GmailScopeMissing,
)
from resume_tailor_harness.gmail.mcp_budget import ProjectBudget
from resume_tailor_harness.gmail.mcp_session import RequestFailure, open_session
from resume_tailor_harness.progress import RunCancelled
from resume_tailor_harness.tenancy.context import current_context

ENDPOINT = "https://gmailmcp.googleapis.com/mcp/v1"
READ = {"search_threads", "get_thread", "get_message", "get_draft"}
WRITE = {"create_draft", "update_draft"}
SYNC_TOOLS = READ - {"get_draft"}
_MAX_APPROVAL_ROUNDS = 3
_READ_APPROVAL_LABELS = {
    "ALLOW_ONCE": "Allow once",
    "ALLOW_TOOL_ALWAYS": "Always allow this tool",
    "ALLOW_RESOURCE_ALWAYS": "Always allow for this item",
    "ALLOW_OWNER_ALWAYS": "Always allow for this owner",
    "DENY_ONCE": "Don't allow",
}


@dataclass(frozen=True)
class ReadApproval:
    tool: str
    title: str
    message: str
    choices: tuple[tuple[str, str], ...]


ApproveRead = Callable[[ReadApproval], str]


class PageExpired(GmailApiError):
    """Google rejected a continuation token for the fixed search window."""


class UnavailableMessage(GmailApiError):
    """A specific resource is missing or Google omitted it under a security policy."""


class ApprovalRequired(GmailApiError):
    code = "GMAIL_APPROVAL_REQUIRED"

    def __init__(self, message: str, state: str, tool: str):
        super().__init__(message)
        self.state, self.tool = state, tool


class WriteUncertain(GmailApiError):
    """The write may have reached Gmail. Replaying a create could duplicate it."""


def normalize(message: dict, thread: str) -> EmailMessage:
    mid = message.get("id")
    if not isinstance(mid, str) or not mid:
        raise GmailApiError("Gmail returned a message without an identity.")
    try:
        stamp = (
            int(message["internalDate"])
            if message.get("internalDate")
            else int(datetime.fromisoformat(message["date"]).timestamp() * 1000)
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise GmailApiError("Gmail returned a message without a valid date.") from exc
    sender = message.get("sender", "")
    return EmailMessage(
        sender=sender,
        sender_domain=parseaddr(sender)[1].rpartition("@")[2].lower(),
        subject=message.get("subject", ""),
        snippet=message.get("snippet", "")[:BODY_CHAR_LIMIT],
        message_id=mid,
        thread_id=thread,
        internal_date=stamp,
        recruiting_candidate=True,
        incoming=not bool(
            {"SPAM", "SENT", "DRAFT", "TRASH"} & set(message.get("labelIds", []))
        ),
        body=(message.get("plaintextBody") or "")[:BODY_CHAR_LIMIT] or None,
    )


class GmailMcp:
    def __init__(self, creds, budget: ProjectBudget, wire, purpose: AccessPurpose):
        self.creds, self.budget, self.wire = creds, budget, wire
        self.purpose = purpose
        self.background = purpose is AccessPurpose.SCHEDULED_SYNC
        self.account = agent_auth.identity(creds)
        self.approve_read: ApproveRead | None = None

    def call(
        self, tool: str, arguments: dict, *, approval: tuple[str, str] | None = None
    ) -> dict:
        writing = tool in WRITE
        allowed = (
            WRITE | {"get_draft"}
            if self.purpose is AccessPurpose.SAVE_DRAFT
            else SYNC_TOOLS
        )
        if tool not in allowed:
            raise GmailApiError("This Gmail operation is unavailable.")
        if writing and not auth.has_compose(self.creds):
            raise GmailScopeMissing("Reconnect Gmail to grant draft permission.")
        result = self._request(tool, arguments, writing, approval)
        if tool in SYNC_TOOLS and not approval:
            for _ in range(_MAX_APPROVAL_ROUNDS):
                if result.get("resultType") != "input_required":
                    break
                result = self._resume_read(tool, arguments, result)
            if result.get("resultType") == "input_required":
                raise GmailApiError(
                    "Google repeatedly asked for approval. Start Sync Gmail again to continue."
                )
        return self._decode(tool, arguments, writing, approval, result)

    def _resume_read(self, tool: str, arguments: dict, result: dict) -> dict:
        if self.purpose is not AccessPurpose.SYNC or self.approve_read is None:
            if self.purpose in {AccessPurpose.SYNC, AccessPurpose.SCHEDULED_SYNC}:
                raise GmailApiError(
                    "Google requires approval to read Gmail. Start Sync Gmail in the app to review it."
                )
            raise GmailApiError(
                "Google requires approval before Gmail can provide email context."
            )
        try:
            request = result["inputRequests"]["approval_choice"]
            form = request["params"]
            if request["method"] != "elicitation/create" or form["mode"] != "form":
                raise ValueError
            field = form["requestedSchema"]["properties"]["approval_choice"]
            options = field["enum"]
            labels = field.get("enumNames", [])
            state = result["requestState"]
            if (
                not isinstance(state, str)
                or not state
                or not isinstance(options, list)
                or not isinstance(labels, list)
            ):
                raise ValueError
            choices = tuple(
                (
                    option,
                    labels[index]
                    if index < len(labels) and isinstance(labels[index], str)
                    else _READ_APPROVAL_LABELS[option],
                )
                for index, option in enumerate(options)
                if isinstance(option, str) and option in _READ_APPROVAL_LABELS
            )
            if not choices:
                raise ValueError
            prompt = ReadApproval(
                tool, str(field["title"]), str(form["message"]), choices
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            raise GmailApiError(
                "Google returned an invalid Gmail approval request."
            ) from None

        # The browser supplies only a decision. The exact arguments and opaque
        # Google state stay with the suspended call in this worker.
        choice = self.approve_read(prompt)
        if choice not in dict(choices):
            raise GmailApiError("Google did not offer that Gmail approval choice.")
        result = self._request(tool, arguments, False, (tool, state), choice)
        if choice == "DENY_ONCE":
            raise RunCancelled
        return result

    def _request(
        self,
        tool: str,
        arguments: dict,
        writing: bool,
        approval: tuple[str, str] | None,
        approval_choice: str = "ALLOW_ONCE",
    ) -> dict:
        with self.budget.slot():
            for attempt in range(3):
                start = time.monotonic()
                try:
                    return self.wire.invoke(
                        tool, arguments, approval, approval_choice=approval_choice
                    )
                except RequestFailure as exc:
                    status = exc.status
                    if status == 401:
                        raise GmailNotConnected(
                            "Reconnect the Gmail agent in Settings."
                        ) from None
                    if status == 403:
                        raise GmailScopeMissing(
                            "Google denied this Gmail operation. Check consent and admin policy."
                        ) from None
                    if (
                        status == 400
                        and tool == "search_threads"
                        and arguments.get("pageToken")
                    ):
                        raise PageExpired(
                            "Google rejected the Gmail page cursor."
                        ) from None
                    if exc.protocol:
                        raise GmailApiError(
                            "Google rejected the MCP request."
                        ) from None
                    if writing and 200 <= status < 300:
                        raise WriteUncertain(
                            "Check Gmail Drafts before retrying this save."
                        ) from None
                    if not (status == 429 or status >= 500 or status == 0):
                        raise GmailApiError(
                            "Gmail returned an invalid response."
                        ) from None
                    if writing:
                        if status == 429:
                            raise GmailApiError(
                                "Gmail rate limit reached. Try again later."
                            ) from None
                        raise WriteUncertain(
                            "Check Gmail Drafts before creating another draft."
                        ) from None
                    delay = exc.retry_after or str(2**attempt)
                    if (
                        approval
                        or attempt == 2
                        or not delay.isdigit()
                        or int(delay) > 8
                    ):
                        raise GmailApiError(
                            "Gmail is temporarily unavailable. Try syncing again later."
                        ) from None
                    time.sleep(int(delay) + random.uniform(0, 0.25))
                finally:
                    logging.getLogger(__name__).info(
                        "Gmail MCP tool=%s attempt=%d latency_ms=%d",
                        tool,
                        attempt + 1,
                        (time.monotonic() - start) * 1000,
                    )
        raise GmailApiError("Gmail did not return a response.")

    def _decode(
        self, tool: str, arguments: dict, writing: bool, approval, result: dict
    ) -> dict:
        try:
            if result.get("resultType") == "input_required":
                form = result["inputRequests"]["approval_choice"]["params"]
                field = form["requestedSchema"]["properties"]["approval_choice"]
                if (
                    not writing
                    or approval
                    or "ALLOW_ONCE" not in field["enum"]
                    or not isinstance(result.get("requestState"), str)
                ):
                    raise GmailApiError(
                        "Google requires interactive approval for this operation."
                    )
                raise ApprovalRequired(
                    str(form["message"]) + "\n\n" + str(field["title"]),
                    result["requestState"],
                    tool,
                )
            if result.get("isError"):
                info = result.get("_meta", {}).get("google.com/error", {})
                if (
                    tool == "search_threads"
                    and arguments.get("pageToken")
                    and info.get("status") == "INVALID_ARGUMENT"
                ):
                    raise PageExpired("Google rejected the Gmail page cursor.")
                if (
                    tool in {"get_thread", "get_message"}
                    and info.get("status") == "NOT_FOUND"
                ):
                    raise UnavailableMessage("Gmail omitted this message.")
                raise GmailApiError("Google declined the Gmail operation.")
            obj = result.get("structuredContent")
            if obj is None:
                obj = json.loads(result["content"][0]["text"])
            if not isinstance(obj, dict):
                raise ValueError("Expected an object")
            return obj
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            error = WriteUncertain if writing else GmailApiError
            raise error("Gmail returned an incomplete MCP response.") from None

    def thread(self, thread_id: str) -> list[EmailMessage]:
        result = self.call(
            "get_thread", {"threadId": thread_id, "messageFormat": "MINIMAL"}
        )
        if result.get("id") != thread_id:
            raise GmailApiError("Gmail returned an unexpected thread.")
        messages = result.get("messages", [])
        if result.get("messageCount", len(messages)) > len(messages):
            # get_thread has no message cursor; the server may have excluded
            # drafts or restricted content. Never fetch IDs outside its result.
            logging.getLogger(__name__).info("Gmail omitted messages from a thread")
        return [normalize(message, thread_id) for message in messages]

    def hydrate(self, email: EmailMessage):
        result = self.call(
            "get_message",
            {"messageId": email.message_id, "messageFormat": "PLAIN_TEXT"},
        )
        if (
            result.get("id") != email.message_id
            or result.get("threadId", email.thread_id) != email.thread_id
        ):
            raise GmailApiError("Gmail returned an unexpected message.")
        email.body = (result.get("plaintextBody") or "")[:BODY_CHAR_LIMIT] or None


@contextmanager
def connect(data_dir: Path | None, engine, settings: Settings, purpose: AccessPurpose):
    if purpose not in (
        AccessPurpose.SYNC,
        AccessPurpose.SCHEDULED_SYNC,
        AccessPurpose.DRAFT_CONTEXT,
        AccessPurpose.SAVE_DRAFT,
    ):
        raise GmailApiError("A Gmail agent access purpose is required.")
    creds = agent_auth.credentials(data_dir, engine, settings)
    if creds is None:
        raise GmailNotConnected(
            "Connect Gmail in Settings to authorize Workspace access."
        )
    if auth.SCOPE_READONLY not in auth.granted_scopes(creds):
        raise GmailScopeMissing("Reconnect Gmail to grant read permission.")
    # Google's OAuth client ID begins with the Cloud project number. Multiple clients
    # of one project must share the exact same ledger.
    match = re.fullmatch(r"(\d+)-[\w-]+\.apps\.googleusercontent\.com", creds.client_id)
    if not match:
        raise GmailApiError("Cannot identify the Gmail OAuth client's Cloud project.")
    ctx = current_context()
    root = (
        ctx.paths.root.parent.parent if ctx else agent_auth.token_path(data_dir).parent
    )
    database = (
        Path(settings.workspace_mcp_usage_db)
        if settings.workspace_mcp_usage_db
        else root / "gmail_mcp_usage.sqlite"
    )
    budget = ProjectBudget(
        database,
        match[1],
        settings.workspace_mcp_daily_budget,
        settings.workspace_mcp_max_concurrency,
    )
    with open_session(
        ENDPOINT, creds.token, budget, purpose is AccessPurpose.SCHEDULED_SYNC
    ) as wire:
        yield GmailMcp(creds, budget, wire, purpose)
