"""Durable custody and lifecycle helpers for Career Lab transcripts."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from resume_tailor_harness.career_lab.models import (
    CareerLabArtifactMeta,
    CareerLabContextRefs,
    CareerLabSession,
)
from resume_tailor_harness.career_skills.models import AgentRunMeta, SkillRef
from resume_tailor_harness.sessions.store import SessionStore, now_iso

store = SessionStore(CareerLabSession, label="career lab")


def create_session(
    root: Path | str,
    *,
    session_id: str | None = None,
    goal: str = "",
    title: str = "",
    job_id: int | None = None,
) -> dict:
    """Create one active session per job, rejecting a second for the same job.

    Anchoring is per job because a thread about one role must not lock out a
    thread about another. ``job_id=None`` is its own bucket: the un-anchored
    Career Lab thread still allows only one at a time.
    """
    with store.lock():
        if active_session_for_job(root, job_id) is not None:
            raise ValueError("an active Career Lab session already exists")
        session = CareerLabSession(
            session_id=session_id or uuid.uuid4().hex,
            started_at=now_iso(),
            goal=goal.strip(),
            title=(title.strip() or goal.strip())[:120],
            job_id=job_id,
        )
        store.write(root, session.model_dump(mode="json"))
        return store.load(root, session.session_id)


def load_session(root: Path | str, session_id: str) -> dict:
    return store.load(root, session_id)


def list_sessions(
    root: Path | str,
    *,
    job_id: int | None = None,
    include_archived: bool = False,
) -> list[dict]:
    rows = store.list(root, include_archived=include_archived)
    if job_id is not None:
        rows = [row for row in rows if row.get("job_id") == job_id]
    return rows


def list_session_summaries(
    root: Path | str,
    *,
    job_id: int | None = None,
    include_archived: bool = False,
) -> list[dict]:
    """List compact history rows while validating the complete source file."""
    rows = store.list_projected(
        root,
        lambda session: {
            "session_id": session.session_id,
            "title": session.title,
            "goal": session.goal,
            "started_at": session.started_at,
            "ended_at": session.ended_at,
            "status": session.status,
            "archived_at": session.archived_at,
            "job_id": session.job_id,
            "turn_count": len(session.turns),
        },
        include_archived=include_archived,
    )
    if job_id is not None:
        rows = [row for row in rows if row["job_id"] == job_id]
    return rows


def active_session_for_job(root: Path | str, job_id: int | None) -> dict | None:
    """The open thread for one job — or the un-anchored one when ``job_id`` is None."""
    return next(
        (row for row in store.active(root) if row.get("job_id") == job_id),
        None,
    )


def delete_sessions_for_job(
    root: Path | str, job_id: int, *, session_ids: set[str] | None = None
) -> int:
    """Drop every thread anchored to a deleted job. Returns how many were removed."""
    return store.delete_where(
        root,
        lambda row: (
            row.get("job_id") == job_id
            and (session_ids is None or row["session_id"] in session_ids)
        ),
    )


def rename_session(root: Path | str, session_id: str, title: str) -> dict:
    """Change only the user-facing thread title, preserving its agent goal."""
    cleaned = title.strip()
    if not cleaned:
        raise ValueError("title is empty")
    if len(cleaned) > 120:
        raise ValueError("title is too large")

    def apply(session: dict) -> None:
        session["title"] = cleaned

    return store.mutate(root, session_id, apply)


def append_turns(
    root: Path | str,
    session_id: str,
    *,
    user_text: str,
    context_refs: CareerLabContextRefs | dict[str, Any] | None,
    assistant_text: str,
    skill_ref: SkillRef,
    agent_meta: AgentRunMeta,
    artifact: CareerLabArtifactMeta | None = None,
    notice: str = "",
    expected_turn_count: int | None = None,
    continuation: dict | None = None,
    recovery_id: str | None = None,
    recovery_attempt: int | None = None,
) -> dict:
    """Validate both turns and commit them in one atomic session mutation."""
    user = user_text.strip()
    if not user:
        raise ValueError("message is empty")
    if len(user) > 100_000:
        raise ValueError("message is too large")
    assistant = assistant_text.strip()
    if not assistant:
        raise ValueError("assistant message is empty")
    refs = (
        context_refs
        if isinstance(context_refs, CareerLabContextRefs)
        else CareerLabContextRefs.model_validate(context_refs or {})
    )
    with store.lock():
        session = store.load(root, session_id)
        if session["status"] != "active":
            raise ValueError("session ended")
        _check_turn_count(session, expected_turn_count)
        if recovery_id is not None:
            receipt = session.get("recovery") or {}
            if (
                receipt.get("operation_id") != recovery_id
                or receipt.get("stage") == "committed"
                or receipt.get("attempts") != recovery_attempt
            ):
                raise ValueError("Recovery operation changed; reload the conversation.")
            receipt["stage"] = "committed"
            session["recovery"] = receipt
        if continuation is not None:
            from resume_tailor_harness.career_lab.continuation import validated

            validated({**session, "continuation": continuation})
            session["continuation"] = continuation
        first_id = f"t{len(session['turns']) + 1}"
        second_id = f"t{len(session['turns']) + 2}"
        at = now_iso()
        from resume_tailor_harness.career_lab.models import CareerLabTurnRecord

        user_turn = CareerLabTurnRecord(
            turn_id=first_id,
            role="user",
            text=user,
            at=at,
            context_refs=refs,
        )
        assistant_turn = CareerLabTurnRecord(
            turn_id=second_id,
            role="assistant",
            text=assistant,
            at=at,
            skill_ref=skill_ref,
            agent_meta=agent_meta,
            artifact=artifact,
            notice=notice,
        )
        session["turns"].extend(
            [
                user_turn.model_dump(mode="json"),
                assistant_turn.model_dump(mode="json"),
            ]
        )
        store.write(root, session)
        return store.load(root, session_id)


def append_clarification_turns(
    root: Path | str,
    session_id: str,
    *,
    user_text: str,
    context_refs: CareerLabContextRefs | dict[str, Any] | None,
    assistant_text: str,
    agent_meta: AgentRunMeta,
    expected_turn_count: int | None = None,
    continuation: dict | None = None,
    recovery_id: str | None = None,
    recovery_attempt: int | None = None,
) -> dict:
    """Commit a user observation and the router's next question atomically."""
    user = user_text.strip()
    if not user:
        raise ValueError("message is empty")
    if len(user) > 100_000:
        raise ValueError("message is too large")
    assistant = assistant_text.strip()
    if not assistant:
        raise ValueError("assistant message is empty")
    if agent_meta.skill_ref is not None:
        raise ValueError("clarification metadata cannot carry a skill")
    refs = (
        context_refs
        if isinstance(context_refs, CareerLabContextRefs)
        else CareerLabContextRefs.model_validate(context_refs or {})
    )
    with store.lock():
        session = store.load(root, session_id)
        if session["status"] != "active":
            raise ValueError("session ended")
        _check_turn_count(session, expected_turn_count)
        if recovery_id is not None:
            receipt = session.get("recovery") or {}
            if (
                receipt.get("operation_id") != recovery_id
                or receipt.get("stage") == "committed"
                or receipt.get("attempts") != recovery_attempt
            ):
                raise ValueError("Recovery operation changed; reload the conversation.")
            receipt["stage"] = "committed"
            session["recovery"] = receipt
        if continuation is not None:
            from resume_tailor_harness.career_lab.continuation import validated

            validated({**session, "continuation": continuation})
            session["continuation"] = continuation
        first_id = f"t{len(session['turns']) + 1}"
        second_id = f"t{len(session['turns']) + 2}"
        at = now_iso()
        from resume_tailor_harness.career_lab.models import CareerLabTurnRecord

        user_turn = CareerLabTurnRecord(
            turn_id=first_id,
            role="user",
            text=user,
            at=at,
            context_refs=refs,
        )
        assistant_turn = CareerLabTurnRecord(
            turn_id=second_id,
            role="assistant",
            text=assistant,
            at=at,
            agent_meta=agent_meta,
        )
        session["turns"].extend(
            [
                user_turn.model_dump(mode="json"),
                assistant_turn.model_dump(mode="json"),
            ]
        )
        store.write(root, session)
        return store.load(root, session_id)


def _check_turn_count(session: dict, expected: int | None) -> None:
    if expected is not None and len(session["turns"]) != expected:
        raise ValueError(
            "The conversation changed during this reply. Please try again."
        )


def end_session(root: Path | str, session_id: str) -> dict:
    def apply(session: dict) -> None:
        if session["status"] != "active":
            raise ValueError("session ended")
        session["status"] = "ended"
        session["ended_at"] = now_iso()

    return store.mutate(root, session_id, apply)


def archive_session(root: Path | str, session_id: str) -> dict:
    return store.archive(root, session_id)


def unarchive_session(root: Path | str, session_id: str) -> dict:
    return store.unarchive(root, session_id)


def delete_session(root: Path | str, session_id: str) -> None:
    store.delete(root, session_id)
