from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import Field

from resume_tailor_harness.api.schemas.base import CamelModel


class EmailDraftRequest(CamelModel):
    draft_type: str
    instructions: str | None = None


class GmailDraftApproval(CamelModel):
    tool: Literal["create_draft", "update_draft"]
    request_state: str = Field(min_length=1, max_length=16384)


class EmailDraftOut(CamelModel):
    id: int
    job_id: int
    draft_type: str
    subject: str
    body: str
    to_addr: str
    gmail_thread_id: str | None = None
    gmail_draft_id: str | None = None
    state: str
    created_at: datetime
