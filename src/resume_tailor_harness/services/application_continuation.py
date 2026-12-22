"""The next useful work for a Job, independent of its processing high-water mark."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import or_
from sqlalchemy import select as sql_select
from sqlalchemy.orm import Session as SQLAlchemySession
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import Session, col, select

from resume_tailor_harness.models.review import stored_fact_lock_passed
from resume_tailor_harness.tenancy.storage import resolve_artifact_pdf
from resume_tailor_harness.tracking.repository import select_surfaced
from resume_tailor_harness.tracking.tables import (
    Application,
    ApplicationEvent,
    Job,
    ResumeVersion,
)

NextStepKind = Literal[
    "triage", "approve", "tailor", "review", "render", "apply", "track"
]


@dataclass(frozen=True)
class ApplicationNextStep:
    job_id: int
    kind: NextStepKind
    href: str
    resume_version_id: int | None = None


@dataclass(frozen=True)
class _ResumeCandidate:
    id: int
    eligible: bool
    pdf_path: str | None
    score: int
    round: int


def _resume_next_step(
    versions: list[_ResumeCandidate], selected_id: int | None
) -> tuple[NextStepKind, int | None]:
    if selected_id:
        version = next((row for row in versions if row.id == selected_id), None)
    else:
        version, _, _ = select_surfaced(
            versions,
            is_clean=lambda row: row.eligible,
            score_key=lambda row: (row.score, row.round, row.id),
            latest_key=lambda row: (row.round, row.id),
        )
    if version is None:
        return ("review" if selected_id else "tailor"), None
    if not version.eligible:
        return "review", version.id
    if resolve_artifact_pdf(version.pdf_path):
        return "apply", version.id
    return "render", version.id


_DESTINATIONS = {
    "triage": ("triage", "job"),
    "approve": ("shortlist", "job"),
    "track": ("pipeline", "tracking"),
}


def application_progress_clause() -> ColumnElement[bool]:
    """Submission history survives a manual reset of the current status."""
    submitted_events = select(ApplicationEvent.application_id).where(
        ApplicationEvent.kind == "application_submitted"
    )
    return or_(
        col(Application.status) != "ready",
        col(Application.submitted_at).is_not(None),
        col(Application.id).in_(submitted_events),
    )


def _resume_candidates(
    session: SQLAlchemySession,
    unresolved_ids: list[int],
    selected: dict[int, int | None],
) -> dict[int, list[_ResumeCandidate]]:
    """Read only the resume rows needed by unresolved continuation work."""
    # A zero pointer follows the same ranking path as a missing selection.
    unselected_ids = {job_id for job_id in unresolved_ids if not selected.get(job_id)}
    selected_ids = {version_id for version_id in selected.values() if version_id}
    version_filters = []
    if unselected_ids:
        version_filters.append(col(ResumeVersion.job_id).in_(unselected_ids))
    if selected_ids:
        version_filters.append(col(ResumeVersion.id).in_(selected_ids))
    if not version_filters:
        return {}

    # SQLAlchemy types the full projection, including all eight columns.
    versions: dict[int, list[_ResumeCandidate]] = {}
    for (
        version_id,
        job_id,
        passed,
        path,
        critiques,
        gates,
        score,
        round_number,
    ) in session.execute(
        sql_select(
            col(ResumeVersion.id),
            col(ResumeVersion.job_id),
            col(ResumeVersion.fact_check_passed),
            col(ResumeVersion.pdf_path),
            col(ResumeVersion.critique_json),
            col(ResumeVersion.gate_reviewers_json),
            col(ResumeVersion.review_score),
            col(ResumeVersion.round),
        ).where(or_(*version_filters))
    ).all():
        # A stale cross-Job selection must never supply someone else's choice.
        if job_id not in unselected_ids and selected.get(job_id) != version_id:
            continue
        versions.setdefault(job_id, []).append(
            _ResumeCandidate(
                id=version_id,
                eligible=stored_fact_lock_passed(passed, critiques, gates),
                pdf_path=path,
                score=score if score is not None else -1,
                round=round_number,
            )
        )
    return versions


def application_next_steps(
    session: Session,
    job_ids: Collection[int] | None = None,
    *,
    include_archived: bool = False,
) -> dict[int, ApplicationNextStep]:
    """Batch projection: no full descriptions/resume content, no writes, no N+1.

    An explicit selection wins even when it needs repair; choosing a different
    safe resume silently would make preparation disagree with the user's choice.
    """
    if job_ids is not None and not job_ids:
        return {}
    jobs_query = select(Job.id, Job.status).order_by(col(Job.id))
    if not include_archived:
        jobs_query = jobs_query.where(col(Job.archived_at).is_(None))
    if job_ids is not None:
        jobs_query = jobs_query.where(col(Job.id).in_(job_ids))
    jobs = session.exec(jobs_query).all()
    ids = [job_id for job_id, _ in jobs if job_id is not None]
    if not ids:
        return {}
    progressed = set(
        session.exec(
            select(Application.job_id).where(
                col(Application.job_id).in_(ids), application_progress_clause()
            )
        ).all()
    )
    classified: list[tuple[int, NextStepKind | None]] = []
    for job_id, status in jobs:
        if job_id is None:
            continue
        if job_id in progressed:
            classified.append((job_id, "track"))
        elif status == "rejected":
            continue
        elif status in {"raw", "extracted", "filtered"}:
            classified.append((job_id, "triage"))
        elif status == "shortlisted":
            classified.append((job_id, "approve"))
        else:
            classified.append((job_id, None))

    unresolved_ids = [job_id for job_id, kind in classified if kind is None]

    selected: dict[int, int | None] = {}
    if unresolved_ids:
        for job_id, version_id in session.exec(
            select(Application.job_id, Application.resume_version_id)
            .where(col(Application.job_id).in_(unresolved_ids))
            .order_by(col(Application.id))
        ).all():
            # A missing selection on the first row is itself authoritative.
            selected.setdefault(job_id, version_id)

    versions = _resume_candidates(session, unresolved_ids, selected)
    result: dict[int, ApplicationNextStep] = {}
    for job_id, kind in classified:
        version_id = None
        if kind is None:
            kind, version_id = _resume_next_step(
                versions.get(job_id, []), selected.get(job_id)
            )
        board, tab = _DESTINATIONS.get(kind, ("pipeline", "resumes"))
        result[job_id] = ApplicationNextStep(
            job_id, kind, f"/{board}?job={job_id}&tab={tab}", version_id
        )
    return result
