"""Unit tests for `ValidatorAgent`."""

# [CHANGE] Added tests for ValidatorAgent covering schema, compact subclass
# serialization, deterministic missing-evidence/missing-agent checks, and
# revision_requests filtering.

from src.agents import build_agent
from src.agents.risk import RiskFinding, RiskLevel
from src.agents.technical import FeasibilityVerdict, TechnicalFinding
from src.agents.validator import ValidatorAgent
from src.orchestrator.state import AgentFinding, Evidence, FindingStatus, ValidationResult
from tests.conftest import SAMPLE_IDEA, FakeChatModel


def _ev() -> list[Evidence]:
    return [Evidence(source="doc.md", snippet="Verified fact.")]


def test_validator_builds_with_validation_result_schema() -> None:
    agent = build_agent("validator")

    assert isinstance(agent, ValidatorAgent)
    assert agent.output_type is ValidationResult
    assert agent.tools == []


def test_validator_sends_compact_subclass_fields_and_approves_complete_findings(fake_llm: FakeChatModel) -> None:
    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "technical": TechnicalFinding(
                agent="technical",
                status=FindingStatus.DONE,
                summary="Feasible.",
                feasibility_verdict=FeasibilityVerdict.FEASIBLE,
                evidence=_ev(),
            ),
            "financial": AgentFinding(agent="financial", status=FindingStatus.DONE, summary="ROI 150%.", evidence=_ev()),
            "competitor": AgentFinding(agent="competitor", status=FindingStatus.DONE, summary="Clear gap.", evidence=_ev()),
            "risk": RiskFinding(
                agent="risk",
                status=FindingStatus.DONE,
                summary="Low risk.",
                overall_risk_level=RiskLevel.LOW,
                evidence=_ev(),
            ),
        },
    }

    result = build_agent("validator").analyze(state)

    assert result.approved is True
    assert result.revision_requests == []
    prompt_sent = str(fake_llm.seen[-1][-1].content)
    assert "feasible" in prompt_sent
    assert "overall_risk_level" in prompt_sent


def test_validator_deterministic_checks_catch_missing_evidence_and_filter_unknown_targets(
    fake_llm: FakeChatModel,
) -> None:
    fake_llm.answers[ValidationResult] = ValidationResult(
        approved=True,
        summary="Looks okay.",
        issues=[],
        revision_requests=["unknown_agent"],
    )
    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "technical": TechnicalFinding(agent="technical", status=FindingStatus.DONE, summary="No proof.", evidence=[]),
            "financial": AgentFinding(agent="financial", status=FindingStatus.DONE, summary="ROI.", evidence=_ev()),
            "competitor": AgentFinding(agent="competitor", status=FindingStatus.DONE, summary="Gap.", evidence=_ev()),
            "risk": RiskFinding(agent="risk", status=FindingStatus.DONE, summary="Low.", evidence=_ev()),
        },
    }

    result = build_agent("validator").analyze(state)

    assert result.approved is False
    assert "technical" in result.revision_requests
    assert "unknown_agent" not in result.revision_requests
    assert any("no supporting evidence" in issue for issue in result.issues)
