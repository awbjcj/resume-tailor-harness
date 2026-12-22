from resume_tailor_harness.models.cover_letter import CoverLetterContent
from resume_tailor_harness.models.profile import ProfileFacts, Skill
from resume_tailor_harness.tailor.provenance import index_facts


def collect_fact_ids(
    facts: ProfileFacts, *, include_inferred: bool = False
) -> set[str]:
    """Snapshots include inferred skills, but those pointers cannot support prose."""
    ids = {
        fact_id
        for fact_id, fact in index_facts(facts).items()
        if include_inferred or not isinstance(fact, Skill) or not fact.inferred
    }
    if facts.github_profile is not None:
        ids.add(facts.github_profile.id)
    return ids


def unsupported_provenance(
    content: CoverLetterContent, fact_ids: set[str]
) -> list[str]:
    """Provenance ids cited by the letter that do not exist in the profile."""
    return [
        pid
        for paragraph in content.paragraphs
        for pid in paragraph.provenance
        if pid not in fact_ids
    ]
