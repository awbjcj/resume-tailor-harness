import logging
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Callable
from uuid import uuid4

from sqlmodel import Session

from resume_tailor_harness.db import workspace_write
from resume_tailor_harness.models.evidence_portfolio import EvidencePortfolio
from resume_tailor_harness.models.resume import ResumeContent
from resume_tailor_harness.render.export import (
    cover_letter_pdf_name,
    export_job_artifacts,
    job_dir,
    resume_pdf_name,
)
from resume_tailor_harness.render.render_config import RenderConfig
from resume_tailor_harness.render.renderer import render_pdf
from resume_tailor_harness.render.templates import BUNDLED, template_path_for
from resume_tailor_harness.tenancy.context import current_context
from resume_tailor_harness.tenancy.paths import resolve_tenant_path
from resume_tailor_harness.tenancy.storage import (
    TenantPathError,
    artifact_path,
    artifact_pdf_identity,
)
from resume_tailor_harness.tracking.repository import (
    get_job,
    get_resume_version,
    referenced_pdf_paths,
)
from resume_tailor_harness.tracking.stages import advance
from resume_tailor_harness.tracking.tables import (
    CoverLetter,
    Job,
    JobStatus,
    ResumeVersion,
)

RenderFn = Callable[..., Path]
logger = logging.getLogger(__name__)


def render_version(
    session: Session,
    version_id: int,
    config: RenderConfig,
    render_fn: RenderFn = render_pdf,
) -> Path | None:
    """Render one resume version to PDF, store its path, mark the job rendered."""
    version: ResumeVersion | None = get_resume_version(session, version_id)
    if version is None:
        return None
    content = ResumeContent.model_validate(version.content_json or {})
    template_path = template_path_for(config)
    resolved_template = template_path.resolve()
    template_id = config.template or next(
        (item.id for item in BUNDLED.values() if item.path == resolved_template), None
    )

    render_kwargs: dict[str, int | list[str] | None] = {
        "fit_pages": 1 if config.fit_one_page else 2
    }
    if version.evidence_portfolio_json is not None:
        portfolio = EvidencePortfolio.model_validate(version.evidence_portfolio_json)
        render_kwargs["highlight_terms"] = portfolio.highlight_terms
    return publish_pdf(
        session,
        version,
        config.output_dir,
        lambda staged: render_fn(content, staged, template_path, **render_kwargs),
        template_id=template_id,
    )


def publish_pdf(
    session: Session,
    artifact: ResumeVersion | CoverLetter,
    output_dir: str | Path,
    render: Callable[[Path], Path],
    *,
    template_id: str | None = None,
) -> Path | None:
    """Stage a PDF and publish it only if its owning row still exists."""
    artifact_id, job_id, created_at = artifact.id, artifact.job_id, artifact.created_at
    if artifact_id is None:
        raise ValueError("Cannot render an unsaved artifact")
    job = get_job(session, job_id)
    context = current_context()
    output_base = context.paths.output_dir if context is not None else output_dir
    out_dir = (
        job_dir(output_base, job)
        if job is not None
        else resolve_tenant_path(output_base)
    )
    # Confine the directory, then replace the file without following links.
    filename = (
        resume_pdf_name(artifact)
        if isinstance(artifact, ResumeVersion)
        else cover_letter_pdf_name(artifact)
    )
    out_path = artifact_path(out_dir) / filename
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pdf-render-", dir=out_path.parent) as staging:
        staged = Path(staging) / out_path.name
        render(staged)
        # Compilation can take seconds. Hold the writer only during publication
        # and check that deletion did not win while the PDF was compiling.
        with workspace_write(session):
            current = session.get(type(artifact), artifact_id, populate_existing=True)
            if (
                current is None
                or current.job_id != job_id
                or current.created_at != created_at
            ):
                return None
            # Imported versions can point at the same PDF. Keep a private
            # filename once allocated so later style changes reuse it.
            private_prefix = f"{out_path.stem}-render-"
            existing = artifact_pdf_identity(current.pdf_path)
            if (
                existing is not None
                and existing.parent == out_path.parent.resolve()
                and existing.name.startswith(private_prefix)
                and existing.suffix == ".pdf"
            ):
                out_path = out_path.with_name(existing.name)
            destination = artifact_pdf_identity(out_path)
            if destination is None or referenced_pdf_paths(
                session,
                [destination],
                exclude_resume_ids=[artifact_id]
                if isinstance(current, ResumeVersion)
                else (),
                exclude_cover_letter_ids=[artifact_id]
                if isinstance(current, CoverLetter)
                else (),
            ):
                out_path = out_path.with_name(f"{private_prefix}{uuid4().hex}.pdf")
            current.pdf_path = str(out_path)
            current.pdf_file_key = out_path.name.casefold()
            job = session.get(Job, job_id, populate_existing=True)
            if isinstance(current, ResumeVersion):
                current.pdf_template_id = template_id
                if job is not None:
                    advance(job, JobStatus.rendered.value, never_regress=True)
            previous = Path(staging) / "previous.pdf"
            had_previous = out_path.is_symlink() or out_path.is_file()
            if had_previous:
                copyfile(out_path, previous, follow_symlinks=False)
            staged.replace(out_path)
            try:
                session.commit()
            except BaseException:
                if had_previous:
                    previous.replace(out_path)
                else:
                    out_path.unlink(missing_ok=True)
                raise
    if job is not None:
        try:
            export_job_artifacts(session, job_id, base=output_base)
        except (OSError, TenantPathError):
            logger.warning(
                "could not update artifact export for job %s", job_id, exc_info=True
            )
    return out_path
