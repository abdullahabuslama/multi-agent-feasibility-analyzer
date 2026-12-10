"""The overall feasibility score: a weighted average of the analysts' scores.

The weights live in `config/tasks.yaml` (`scoring.weights`). Only analysts
that finished and gave a score count. Their weights are scaled to add up to
1, so a missing or failed analyst does not drag the score down to zero; the
report lists which ones are missing instead.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from config.settings import load_tasks_config
from src.orchestrator.state import AgentFinding, FindingStatus


@dataclass(frozen=True)
class FeasibilityScore:
    overall: float | None
    components: dict[str, float] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)


def score_findings(
    findings: Mapping[str, AgentFinding],
    weights: Mapping[str, float] | None = None,
) -> FeasibilityScore:
    """Weighted overall score (0-10) over the findings that have a usable score."""
    if weights is None:
        weights = load_tasks_config().scoring.weights
    components = {
        name: findings[name].score
        for name, weight in weights.items()
        if weight > 0 and _has_usable_score(findings.get(name))
    }
    missing = [name for name, weight in weights.items() if weight > 0 and name not in components]
    total_weight = sum(weights[name] for name in components)
    if not total_weight:
        return FeasibilityScore(overall=None, missing=missing)
    overall = sum(score * weights[name] for name, score in components.items()) / total_weight
    return FeasibilityScore(overall=round(overall, 1), components=components, missing=missing)


def _has_usable_score(finding: AgentFinding | None) -> bool:
    return finding is not None and finding.status == FindingStatus.DONE and finding.score is not None
