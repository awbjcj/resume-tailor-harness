"""Explicit user saves. Gmail's update_draft replaces attachments, including inline parts."""

import base64
import json
from email import policy
from email.parser import BytesParser
from hashlib import sha256

from sqlmodel import Session

from resume_tailor_harness.gmail.auth import has_compose
from resume_tailor_harness.gmail.errors import (
    GmailApiError,
    GmailError,
    GmailScopeMissing,
)
from resume_tailor_harness.gmail.mcp_transport import GmailMcp, WriteUncertain
from resume_tailor_harness.tracking.repository import save_email_draft
from resume_tailor_harness.tracking.tables import EmailDraft


def _attachment_free(service: GmailMcp, draft_id: str):
    result = service.call("get_draft", {"draftId": draft_id, "messageFormat": "RAW"})
    try:
        raw = result["raw"]
        if result["id"] != draft_id or not isinstance(raw, str) or not raw:
            raise ValueError("Missing draft")
        message = BytesParser(policy=policy.default).parsebytes(
            base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=True)
        )
    except (KeyError, TypeError, ValueError):
        raise GmailApiError("Gmail could not verify the draft's attachments.") from None
    for part in message.walk():
        if (
            part.defects
            or part.get_filename()
            or part.get_content_disposition()
            or part.get("Content-ID")
            or part.get_content_type()
            not in {"text/plain", "text/html", "multipart/alternative"}
        ):
            raise GmailApiError("Edit this draft in Gmail to preserve its attachments.")
    return message


def save(session: Session, draft: EmailDraft, service: GmailMcp, approval=None):
    if not has_compose(service.creds):
        raise GmailScopeMissing("Reconnect Gmail to grant draft permission.")
    if draft.gmail_source_account and draft.gmail_source_account != service.account:
        raise GmailApiError("This draft belongs to a different Gmail connection.")
    args: dict[str, str | list[str]] = {"subject": draft.subject, "body": draft.body}
    if draft.to_addr:
        args["to"] = [draft.to_addr]
    signature = sha256(
        json.dumps([args, draft.gmail_reply_to], sort_keys=True).encode()
    ).hexdigest()
    if draft.state == "saving":
        if draft.gmail_draft_id:
            remote = _attachment_free(service, draft.gmail_draft_id)
            body = remote.get_body(preferencelist=("plain",))
            if (
                body
                and body.get_content().replace("\r\n", "\n").rstrip("\n")
                == draft.body.replace("\r\n", "\n").rstrip("\n")
                and str(remote.get("Subject", "")) == draft.subject
                and str(remote.get("To", "")) == draft.to_addr
            ):
                draft.gmail_saved_hash = signature
                draft.state = "saved"
                return save_email_draft(session, draft)
        raise WriteUncertain(
            "An earlier save has an unknown result. Check Gmail Drafts."
        )
    if draft.gmail_draft_id:
        if draft.gmail_saved_hash == signature:
            return draft
        tool = "update_draft"
        args["draftId"] = draft.gmail_draft_id
        _attachment_free(service, draft.gmail_draft_id)
    else:
        tool = "create_draft"
        if draft.gmail_thread_id:
            if not draft.gmail_reply_to:
                raise GmailApiError(
                    "Generate a new reply to identify its original message."
                )
            args["replyToMessageId"] = draft.gmail_reply_to
    previous = draft.state
    draft.state = "saving"
    draft.gmail_source_account = service.account
    session.add(draft)
    session.commit()
    try:
        response = service.call(tool, args, approval=approval)
        if not response.get("id") or (
            draft.gmail_draft_id and response["id"] != draft.gmail_draft_id
        ):
            raise WriteUncertain("Gmail did not confirm the saved draft's identity.")
    except WriteUncertain:
        raise
    except GmailError:
        draft.state = previous
        save_email_draft(session, draft)
        raise
    draft.gmail_saved_hash = signature
    draft.gmail_draft_id = response["id"]
    draft.state = "saved"
    return save_email_draft(session, draft)
