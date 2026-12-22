from pydantic import Field

from resume_tailor_harness.models.base import ExtensibleModel
from resume_tailor_harness.models.review import (
    DEFAULT_GATE_REVIEWERS,
    DETERMINISTIC_GATES,
    AdvisoryMeasurement,
    ReviewCritique,
    failing_gate_names,
)
from resume_tailor_harness.tailor.review_config import ReviewConfig

__all__ = [
    "DEFAULT_GATE_REVIEWERS",
    "DETERMINISTIC_GATES",
    "PanelVerdict",
    "aggregate",
    "failing_gate_names",
]


class PanelVerdict(ExtensibleModel):
    passed: bool
    gate_passed: bool
    aggregate_score: int | None
    critiques: list[ReviewCritique] = Field(default_factory=list)


def aggregate(critiques: list[ReviewCritique], config: ReviewConfig) -> PanelVerdict:
    """Combine critiques into one verdict: any failed gate blocks the round.

    Gates are the configured reviewer gates plus the deterministic gates
    (provenance, skill-naming, numeric-evidence, and rendered layout-fit). Each rides in `critiques`,
    so there is a single verdict shape whether or not the panel ran.
    """
    # Coverage is retained in the verdict's critique list for health reporting
    # and persistence, but its runtime marker keeps it out of configured gate
    # and weighted-review selection. A real configured reviewer with the same
    # name therefore remains authoritative.
    decision_critiques = [
        critique
        for critique in critiques
        if not isinstance(critique, AdvisoryMeasurement)
    ]
    by_name = {c.reviewer: c for c in decision_critiques}

    config_gates = {r.name for r in config.reviewers if r.gate}
    gate_passed = not failing_gate_names(decision_critiques, config_gates)

    weighted = [
        (r.weight, by_name[r.name].score)
        for r in config.reviewers
        if not r.gate and r.weight > 0 and r.name in by_name
    ]
    total_weight = sum(weight for weight, _ in weighted)
    # No weighted critique means the advisory panel never produced a score. That
    # is unknown, not zero: reporting 0 reads as "terrible resume" when it means
    # "never measured", and a config with only gate reviewers has no quality bar
    # to clear at all.
    aggregate_score = (
        round(sum(weight * score for weight, score in weighted) / total_weight)
        if total_weight
        else None
    )

    passed = gate_passed and (
        aggregate_score is None or aggregate_score >= config.score_threshold
    )
    return PanelVerdict(
        passed=passed,
        gate_passed=gate_passed,
        aggregate_score=aggregate_score,
        critiques=critiques,
    )
