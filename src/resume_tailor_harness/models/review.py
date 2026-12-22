from collections.abc import Iterable, Mapping
from enum import Enum

from pydantic import Field

from resume_tailor_harness.models.base import ExtensibleModel

# Canonical names are shared by the emitters, configuration and stored
# verdicts. Reading a saved decision need not load the rendering pipeline.
FACT_CHECK_REVIEWER = "fact-check"
PROVENANCE_REVIEWER = "provenance"
SKILL_NAMING_REVIEWER = "skill-naming"
NUMERIC_EVIDENCE_REVIEWER = "numeric-evidence"
LAYOUT_FIT_REVIEWER = "layout-fit"
DETERMINISTIC_GATES = frozenset(
    {
        PROVENANCE_REVIEWER,
        SKILL_NAMING_REVIEWER,
        NUMERIC_EVIDENCE_REVIEWER,
        LAYOUT_FIT_REVIEWER,
    }
)
DEFAULT_GATE_REVIEWERS = DETERMINISTIC_GATES | {FACT_CHECK_REVIEWER}


class Severity(str, Enum):
    blocking = "blocking"  # blocks the round when this reviewer is a gate
    major = "major"
    minor = "minor"


class ReviewIssue(ExtensibleModel):
    severity: Severity
    message: str
    suggestion: str | None = None
    location: str | None = None  # which section/bullet the issue refers to


class ReviewCritique(ExtensibleModel):
    """One reviewer agent's structured verdict on a ResumeContent draft."""

    reviewer: str  # the reviewing agent's name
    score: int = Field(ge=0, le=100)
    passed: bool  # blocks the round when this reviewer is a gate
    issues: list[ReviewIssue] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    summary: str | None = None


class AdvisoryMeasurement(ReviewCritique):
    """Runtime-only measurement, distinct from a reviewer with the same name."""


class MergedPanelReview(ExtensibleModel):
    """One combined advisory call's critique for every configured dimension."""

    critiques: list[ReviewCritique] = Field(default_factory=list)


def failing_gate_names(
    critiques: Iterable[ReviewCritique | Mapping[str, object]],
    gate_names: Iterable[str] | None = None,
) -> list[str]:
    """Which gates blocked this round, in the order they were recorded.

    `fact_check_passed` on a stored version is the AND of every gate, so on its
    own it cannot say WHICH one failed - and it labelled a deterministic gate
    failure as a fact-check failure on rounds where fact-check never ran.

    `gate_names` should be the configured gate reviewers for the round these
    critiques came from (`{r.name for r in config.reviewers if r.gate}`); it
    defaults to `DEFAULT_GATE_REVIEWERS` only when the caller has no config to
    consult. Deterministic gates are always gates, not configured reviewers.
    """
    # Explicit round rosters are authoritative, including an empty roster.
    # Unknown legacy rosters retain the shipped fact-check gate fallback.
    gates = DETERMINISTIC_GATES | (
        frozenset(gate_names) if gate_names is not None else DEFAULT_GATE_REVIEWERS
    )
    failures: list[str] = []
    for critique in critiques:
        if isinstance(critique, AdvisoryMeasurement):
            continue
        if isinstance(critique, ReviewCritique):
            name, passed = critique.reviewer, critique.passed
        else:
            # Historical rows can predate fields required by ReviewCritique.
            name, passed = critique.get("reviewer"), critique.get("passed")
        if isinstance(name, str) and name in gates and passed is not True:
            failures.append(name)
    return failures


def stored_fact_lock_passed(
    fact_check_passed: bool,
    critiques: Iterable[Mapping[str, object]] | None,
    gate_reviewers: Iterable[str] | None,
) -> bool:
    """A stored pass cannot override a recorded gate failure, or vice versa."""
    return fact_check_passed and not failing_gate_names(critiques or (), gate_reviewers)
