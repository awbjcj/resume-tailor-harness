from collections.abc import Iterator
from typing import Any, NamedTuple

from pydantic import Field

from resume_tailor_harness.models.base import ExtensibleModel, FactItem
from resume_tailor_harness.models.profile import (
    Award,
    Certification,
    Experience,
    ProfileFacts,
    Project,
    Publication,
    Skill,
    Volunteer,
)
from resume_tailor_harness.models.resume import ResumeContent
from resume_tailor_harness.models.review import (
    PROVENANCE_REVIEWER,
    ReviewCritique,
    ReviewIssue,
    Severity,
)


class ProvenanceReport(ExtensibleModel):
    """Result of the deterministic provenance check."""

    ok: bool
    missing: list[str] = Field(default_factory=list)
    invalid: list[str] = Field(default_factory=list)


def index_facts(facts: ProfileFacts) -> dict[str, Any]:
    """Map every provenance-addressable fact id to its fact object."""
    index: dict[str, Any] = {}
    for exp in facts.experience:
        index[exp.id] = exp
        for bullet in exp.bullets:
            index[bullet.id] = bullet
    for proj in facts.projects:
        index[proj.id] = proj
        for highlight in proj.highlights:
            index[highlight.id] = highlight
    for skills in facts.skills.values():
        for skill in skills:
            index[skill.id] = skill
    for record in (
        *facts.education,
        *facts.publications,
        *facts.certifications,
        *facts.awards,
        *facts.languages,
        *facts.volunteer,
    ):
        index[record.id] = record
    for section in facts.additional_sections:
        for entry in section.entries:
            index[entry.id] = entry
    return index


class _Citation(NamedTuple):
    fact_id: str
    expected: type[FactItem] = FactItem
    owner_id: str | None = None


def _referenced_uses(content: ResumeContent) -> Iterator[_Citation]:
    for fact_id in content.summary_provenance:
        yield _Citation(fact_id)
    for record in (*content.education, *content.languages):
        yield _Citation(record.id, type(record))
    for owners, kind in (
        (content.experience, Experience),
        ((*content.projects, *content.portfolio), Project),
        (content.volunteer, Volunteer),
    ):
        for owner in owners:
            yield _Citation(owner.provenance, kind)
            for bullet in owner.bullets:
                yield _Citation(bullet.provenance, owner_id=owner.provenance)
    for skills in content.skills.values():
        for skill in skills:
            yield _Citation(skill.provenance, Skill)
    for publication in content.publications:
        yield _Citation(publication.provenance, Publication)
    for certificate in content.certifications:
        yield _Citation(certificate.provenance, Certification)
    for award in content.awards:
        yield _Citation(award.provenance, Award)
    for section in content.additional_sections:
        for entry in section.entries:
            yield _Citation(entry.id, type(entry))


def _owns_evidence(owner: FactItem, fact_id: str) -> bool:
    if owner.id == fact_id:
        return True
    if isinstance(owner, Experience):
        return any(bullet.id == fact_id for bullet in owner.bullets)
    if isinstance(owner, Project):
        return any(highlight.id == fact_id for highlight in owner.highlights)
    return False


def referenced_ids(content: ResumeContent) -> set[str]:
    """Every provenance id the resume claims to draw from."""
    return {use.fact_id for use in _referenced_uses(content)}


def _inferred_skill_problems(
    fact_id: str, fact: Any, index: dict[str, Any]
) -> list[str]:
    """Why an inferred skill may not be rendered as a skills-section entry.

    Empty means the pointer is renderable. `check_provenance` turns these into
    invalid-citation messages and `renderable_skill_pointer` reads them as a
    boolean, so this fact-lock rule is stated exactly once.
    """
    problems: list[str] = []
    if getattr(fact, "category", None) != "hard":
        problems.append(f"{fact_id}: inferred soft/domain skills cannot be rendered")
    evidence_ids = getattr(fact, "evidence_fact_ids", []) or []
    if not evidence_ids:
        problems.append(f"{fact_id}: inferred skill has no evidence_fact_ids")
        return problems
    for evidence_id in evidence_ids:
        evidence = index.get(evidence_id)
        if evidence is None:
            problems.append(
                f"{fact_id}: inferred skill evidence not found: {evidence_id}"
            )
        elif getattr(evidence, "inferred", False):
            problems.append(
                f"{fact_id}: inferred skill evidence must be literal: {evidence_id}"
            )
    return problems


def renderable_skill_pointer(fact: Any, index: dict[str, Any]) -> bool:
    """True when this skill fact may legally appear as a skills-section entry.

    A literal skill always may. An inferred one may only under the conditions
    `check_provenance` enforces, which is why both read the same rule.
    """
    if not getattr(fact, "inferred", False):
        return True
    return not _inferred_skill_problems(getattr(fact, "id", ""), fact, index)


def check_provenance(content: ResumeContent, facts: ProfileFacts) -> ProvenanceReport:
    """Check that each citation resolves to the right fact and evidence owner.

    `summary_provenance` defaults to an empty list so a resume stored before the
    field existed still deserializes, but a *newly checked* round with prose in
    `summary` and nothing in `summary_provenance` is an unsupported claim the
    fact-check reviewer would otherwise never notice was missing evidence for.
    This function only runs against freshly produced content (tailor/revise
    rounds), never against stored content on load, so it can enforce the
    stricter rule without breaking legacy deserialization.
    """
    index = index_facts(facts)
    missing: set[str] = set()
    invalid: set[str] = set()
    if content.contact != facts.contact:
        invalid.add("contact: must match the verified profile verbatim")
    duplicate_projects = {p.provenance for p in content.projects} & {
        p.provenance for p in content.portfolio
    }
    if duplicate_projects:
        invalid.add(
            "portfolio: do not repeat the same project in projects and portfolio"
        )
    for section in content.additional_sections:
        originals = {
            entry.id: entry
            for source in facts.additional_sections
            if source.title == section.title
            for entry in source.entries
        }
        for entry in section.entries:
            if not same_fact_values(entry, originals.get(entry.id)):
                invalid.add(
                    f"{section.title}:{entry.id}: must match a verified source section verbatim"
                )
    if any(interest not in facts.interests for interest in content.interests):
        invalid.add("interests: must match verified profile interests verbatim")
    for project in (*content.projects, *content.portfolio):
        original = index.get(project.provenance)
        for field in ("url", "repo_url", "role", "start", "end"):
            value = getattr(project, field)
            if value is not None and value != getattr(original, field, None):
                invalid.add(
                    f"projects:{project.provenance}:{field}: must match the cited project"
                )
    for certificate in content.certifications:
        if (
            certificate.credential_id is not None
            and certificate.credential_id
            != getattr(index.get(certificate.provenance), "credential_id", None)
        ):
            invalid.add(
                f"certifications:{certificate.provenance}:credential_id: must match the cited credential"
            )
    for section in ("education", "languages"):
        originals = {record.id: record for record in getattr(facts, section)}
        for record in getattr(content, section):
            if not same_fact_values(record, originals.get(record.id)):
                invalid.add(
                    f"{section}:{record.id}: must match a verified profile entry verbatim"
                )
    if content.summary and not content.summary_provenance:
        invalid.add("summary: nonempty summary has no summary_provenance ids")
    for fact_id, expected, owner_id in _referenced_uses(content):
        fact = index.get(fact_id)
        if fact is None:
            missing.add(fact_id)
            continue
        if not isinstance(fact, expected):
            invalid.add(f"{fact_id}: expected a {expected.__name__} fact")
        elif owner_id in index and not _owns_evidence(index[owner_id], fact_id):
            invalid.add(f"{fact_id}: bullet must cite evidence belonging to {owner_id}")
        elif isinstance(fact, Skill) and fact.inferred:
            if expected is Skill:
                invalid.update(_inferred_skill_problems(fact_id, fact, index))
                continue
            invalid.add(
                f"{fact_id}: inferred provenance is only valid for a skills-section entry"
            )
    return ProvenanceReport(
        ok=not missing and not invalid,
        missing=sorted(missing),
        invalid=sorted(invalid),
    )


def same_fact_values(candidate: FactItem, original: FactItem | None) -> bool:
    """Compare source values exactly while ignoring optional ranking metadata."""
    # Writers may omit or recompute ranking metadata when copying a record.
    # Every pre-existing field still has to match its source exactly.
    excluded = {"importance", "importance_score"}
    return original is not None and (
        candidate.model_dump(exclude=excluded) == original.model_dump(exclude=excluded)
    )


def provenance_critique(content: ResumeContent, facts: ProfileFacts) -> ReviewCritique:
    """The fact-lock gate as a critique: every cited id must resolve to a real fact.

    A deterministic gate — no LLM. Failing ids become blocking issues, so the
    verdict's gate logic sees provenance through the same shape as a reviewer gate.
    """
    report = check_provenance(content, facts)
    return ReviewCritique(
        reviewer=PROVENANCE_REVIEWER,
        score=100 if report.ok else 0,
        passed=report.ok,
        issues=[
            ReviewIssue(
                severity=Severity.blocking,
                message=f"provenance id not found in profile facts: {missing_id}",
            )
            for missing_id in report.missing
        ]
        + [
            ReviewIssue(
                severity=Severity.blocking,
                message=f"invalid provenance: {invalid}",
            )
            for invalid in report.invalid
        ],
    )


def renderable_profile(facts: ProfileFacts) -> ProfileFacts:
    """The writer's view of the profile: only facts it is allowed to render.

    `check_provenance` rejects an inferred soft/domain skill wherever it is
    cited, but those skills are still legal facts that the matrix and the match
    plan legitimately use. Handing them to the writer as ordinary facts and then
    failing the round for citing them makes the rule unlearnable, so the writer
    is given a profile in which the forbidden pointers simply do not exist.

    The gate keeps indexing the *full* facts, so a forbidden id arriving by any
    other route still fails. This narrows the menu; it does not relax the rule.
    """
    index = index_facts(facts)
    return facts.model_copy(
        update={
            "skills": {
                category: [
                    skill for skill in skills if renderable_skill_pointer(skill, index)
                ]
                for category, skills in facts.skills.items()
            }
        }
    )


def resolve_evidence(content: ResumeContent, facts: ProfileFacts) -> dict[str, Any]:
    """Return cited facts plus literal evidence backing cited inferred skills."""
    index = index_facts(facts)
    expanded = set(referenced_ids(content))
    for fact_id in tuple(expanded):
        fact = index.get(fact_id)
        if isinstance(fact, Skill):
            expanded.update(
                evidence_id
                for evidence_id in fact.evidence_fact_ids
                if evidence_id in index
            )
    evidence = {
        fact_id: index[fact_id].model_dump(mode="json")
        for fact_id in sorted(expanded)
        if fact_id in index
    }
    # Legacy interests have no individual fact IDs. Include their actual source
    # so the evidence reviewer can assess this deterministically checked section.
    if content.interests:
        evidence["profile:interests"] = {"interests": facts.interests}
    return evidence
