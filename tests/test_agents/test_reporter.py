"""Unit and integration tests for `ReporterAgent`."""

from src.agents import build_agent
from src.agents.reporter import ReportDraft, ReporterAgent
from src.agents.technical import FeasibilityVerdict, ImplementationComplexity, TechnicalFinding
from src.orchestrator.state import (
    AgentFinding,
    Evidence,
    FinalReport,
    FindingStatus,
    ValidationResult,
)
from tests.conftest import SAMPLE_IDEA, FakeChatModel


def test_reporter_agent_builds_with_final_report_schema() -> None:
    agent = build_agent("reporter")

    assert isinstance(agent, ReporterAgent)
    assert agent.output_type is FinalReport
    assert agent.tools == []


def test_reporter_passes_four_analysts_and_subclass_fields_to_llm(fake_llm: FakeChatModel) -> None:
    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "risk": AgentFinding(agent="risk", status=FindingStatus.DONE, summary="Manageable privacy risk.", score=6.5),
            "technical": TechnicalFinding(
                agent="technical",
                status=FindingStatus.DONE,
                summary="Feasible with PII masking.",
                score=7.5,
                feasibility_verdict=FeasibilityVerdict.FEASIBLE_WITH_CONSTRAINTS,
                complexity=ImplementationComplexity.HIGH,
                security_constraints=["PII masking before LLM call"],
                evidence=[Evidence(source="04_it_architecture.md", snippet="Runs on Kubernetes.")],
            ),
            "financial": AgentFinding(agent="financial", status=FindingStatus.DONE, summary="4.5 month payback.", score=8.0),
            "competitor": AgentFinding(agent="competitor", status=FindingStatus.DONE, summary="Strong differentiation.", score=7.0),
        },
        "validation": ValidationResult(approved=True, summary="All findings verified."),
    }

    report = build_agent("reporter").analyze(state)

    assert report.markdown.startswith("# Feasibility report")
    prompt_sent = str(fake_llm.seen[-1][-1].content)
    assert "feasible_with_constraints" in prompt_sent
    assert "PII masking before LLM call" in prompt_sent
    assert "04_it_architecture.md" in prompt_sent
    assert '"approved": true' in prompt_sent
    # Technical should appear before financial, competitor, and risk in canonical order.
    assert prompt_sent.index("### technical") < prompt_sent.index("### financial") < prompt_sent.index("### competitor") < prompt_sent.index("### risk")


def test_reporter_forwards_unapproved_validation_and_missing_analysts(fake_llm: FakeChatModel) -> None:
    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "technical": AgentFinding(agent="technical", status=FindingStatus.FAILED, summary="Docs lookup failed."),
        },
        "validation": ValidationResult(
            approved=False,
            summary="Max revisions reached with open issues.",
            issues=["Technical evidence missing."],
            revision_requests=["technical"],
        ),
        "revision_count": 2,
    }

    build_agent("reporter").analyze(state)

    prompt_sent = str(fake_llm.seen[-1][-1].content)
    assert "Missing analysts:\nfinancial, competitor, risk" in prompt_sent
    assert '"approved": false' in prompt_sent
    assert '"revision_count": 2' in prompt_sent
    assert "Technical evidence missing." in prompt_sent


def test_reporter_returns_clear_fallback_when_no_findings_exist(fake_llm: FakeChatModel) -> None:
    report = build_agent("reporter").analyze({"idea": SAMPLE_IDEA, "findings": {}})

    assert report.markdown.startswith("# Feasibility report")
    assert "No analyst findings were available" in report.markdown
    assert fake_llm.seen == []


def test_reporter_normalizes_missing_heading_and_empty_markdown(fake_llm: FakeChatModel) -> None:
    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "technical": AgentFinding(agent="technical", status=FindingStatus.DONE, summary="Looks feasible."),
        },
    }

    fake_llm.answers[ReportDraft] = ReportDraft(markdown="## Executive Summary\nProceed with pilot.")
    prefixed = build_agent("reporter").analyze(state)
    assert prefixed.markdown.startswith("# Feasibility report\n\n## Key numbers")
    assert "## Executive Summary\nProceed with pilot." in prefixed.markdown

    fake_llm.answers[ReportDraft] = ReportDraft(markdown="   ")
    empty_fallback = build_agent("reporter").analyze(state)
    assert empty_fallback.markdown.startswith("# Feasibility report")
    assert "No report content was generated." in empty_fallback.markdown


def test_report_keeps_one_title_and_hides_numbers_of_failed_findings(fake_llm: FakeChatModel) -> None:
    from src.agents.financial import CostItem, FinancialFinding

    state = {
        "idea": SAMPLE_IDEA,
        "findings": {
            "technical": AgentFinding(agent="technical", status=FindingStatus.DONE, summary="Ok.", score=6.0),
            "financial": FinancialFinding(
                agent="financial", status=FindingStatus.FAILED, summary="Rate limited.",
                costs=[CostItem(item="x", one_time_egp=1)],
            ),
        },
    }
    fake_llm.answers[ReportDraft] = ReportDraft(markdown="# Feasibility Report: WISMO bot\n\n## Summary\nGo.")

    report = build_agent("reporter").analyze(state)

    assert report.markdown.count("\n# ") == 0 and report.markdown.startswith("# Feasibility Report: WISMO bot")
    assert "One-time cost" not in report.markdown
    assert report.overall_score == 6.0
    assert report.component_scores == {"technical": 6.0}
