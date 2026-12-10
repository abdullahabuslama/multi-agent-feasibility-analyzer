"""Tests for the weighted overall feasibility score."""

from config.settings import load_tasks_config
from src.orchestrator.scoring import score_findings
from src.orchestrator.state import AgentFinding, FindingStatus

WEIGHTS = {"technical": 0.30, "financial": 0.25, "risk": 0.15, "competitor": 0.10}


def _finding(name: str, score: float | None, status: FindingStatus = FindingStatus.DONE) -> AgentFinding:
    return AgentFinding(agent=name, status=status, summary="-", score=score)


def test_weighted_average_of_all_analysts() -> None:
    findings = {name: _finding(name, 8.0) for name in WEIGHTS}
    findings["risk"] = _finding("risk", 4.0)

    result = score_findings(findings, WEIGHTS)

    # (8*0.30 + 8*0.25 + 4*0.15 + 8*0.10) / 0.80 = 5.8 / 0.8 = 7.25
    assert result.overall == 7.2
    assert result.components == {"technical": 8.0, "financial": 8.0, "risk": 4.0, "competitor": 8.0}
    assert result.missing == []


def test_failed_and_unscored_analysts_are_left_out_and_reported() -> None:
    findings = {
        "technical": _finding("technical", 6.0),
        "financial": _finding("financial", 9.0, FindingStatus.FAILED),
        "competitor": _finding("competitor", None),
    }

    result = score_findings(findings, WEIGHTS)

    assert result.overall == 6.0  # only technical counts, its weight scaled to 1
    assert result.components == {"technical": 6.0}
    assert result.missing == ["financial", "risk", "competitor"]


def test_no_scores_means_no_overall_score() -> None:
    assert score_findings({}, WEIGHTS).overall is None


def test_weights_come_from_tasks_yaml() -> None:
    assert load_tasks_config().scoring.weights == WEIGHTS
