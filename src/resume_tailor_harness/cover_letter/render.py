from pathlib import Path
from typing import Callable

import typst
from sqlmodel import Session

from resume_tailor_harness.models.cover_letter import CoverLetterContent
from resume_tailor_harness.render.service import publish_pdf
from resume_tailor_harness.tracking.repository import get_cover_letter

TEMPLATE = "templates/cover_letter.typ"
RenderFn = Callable[[CoverLetterContent, str | Path, str | Path], Path]


def render_cover_letter_pdf(
    content: CoverLetterContent,
    output_path: str | Path,
    template_path: str | Path = TEMPLATE,
) -> Path:
    """Compile the cover-letter Typst template with JSON content into a PDF."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    typst.compile(
        str(template_path),
        output=str(out),
        sys_inputs={"data": content.model_dump_json()},
    )
    return out


def render_cover_letter(
    session: Session,
    cover_letter_id: int,
    output_dir: str | Path = "output",
    template_path: str | Path = TEMPLATE,
    render_fn: RenderFn = render_cover_letter_pdf,
) -> Path | None:
    """Render a stored cover letter to PDF and persist its path."""
    cover = get_cover_letter(session, cover_letter_id)
    if cover is None:
        return None
    content = CoverLetterContent.model_validate(cover.content_json or {})
    return publish_pdf(
        session,
        cover,
        output_dir,
        lambda staged: render_fn(content, staged, template_path),
    )
