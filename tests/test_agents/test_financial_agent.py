"""Tests for FinancialAgent and the numbers it computes.

They use the `fake_llm` fixture from `tests/conftest.py`, so no API key or
internet is needed.
"""

import pytest
from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from config.models import AgentConfig
from src.agents.financial import CostItem, FinancialAgent, FinancialFinding, with_computed_metrics
from src.orchestrator.state import Evidence, FindingStatus
from src.tools.base import resolve_tools
from src.tools.financial_calculator import calculate_financials
from tests.conftest import SAMPLE_IDEA


def _finding(
    *,
    costs: list[CostItem] | None = None,
    monthly_benefit_egp: float | None = None,
    evidence: list[Evidence] | None = None,
    **fields,
) -> FinancialFinding:
    return FinancialFinding(
        agent="financial",
        status=FindingStatus.DONE,
        summary="Test financial analysis",
        score=8.5,
        costs=costs or [],
        monthly_benefit_egp=monthly_benefit_egp,
        evidence=evidence or [],
        **fields,
    )


def _agent(tools: list[str] | None = None) -> FinancialAgent:
    tools = tools or ["search_company_docs"]
    return FinancialAgent(
        name="financial",
        config=AgentConfig(
            class_path="src.agents.financial.FinancialAgent",
            role="Financial Analyst",
            goal="Test financial analysis",
            prompt_file="system_messages/financial.md",
            tools=tools,
        ),
        system_prompt="You are a financial analyst.",
        task=None,
        tools=resolve_tools(tools),
    )


INTEGRATION = CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)


# --- The agent -------------------------------------------------------------


def test_financial_agent_returns_typed_finding(fake_llm) -> None:
    result = _agent().analyze({"idea": SAMPLE_IDEA})

    assert isinstance(result, FinancialFinding)
    assert result.agent == "financial"
    assert result.status == FindingStatus.DONE


def test_financial_agent_replaces_llm_numbers_with_computed_ones(fake_llm, monkeypatch) -> None:
    # The LLM writes wrong numbers; the agent must replace them.
    fake_llm.answers[FinancialFinding] = _finding(
        costs=[INTEGRATION], monthly_benefit_egp=15_000, payback_months=2.0, roi_percentage=999.0, tco_egp=1.0
    )
    monkeypatch.setattr(FinancialAgent, "_research", lambda self, messages: messages)

    result = _agent().analyze({"idea": SAMPLE_IDEA})

    assert result.payback_months == 12.0  # 120,000 / (15,000 - 5,000)
    assert result.roi_percentage == 100.0  # (15,000 - 5,000) * 12 / 120,000
    assert result.tco_egp == 300_000.0  # 120,000 + 5,000 * 36


def test_financial_agent_drops_evidence_it_never_retrieved(fake_llm, monkeypatch) -> None:
    fake_llm.answers[FinancialFinding] = _finding(
        evidence=[
            Evidence(source="financial_assumptions.md", snippet="Support agents cost 12,000 EGP a month."),
            Evidence(source="https://invented.example", snippet="Made up."),
        ]
    )
    research = [ToolMessage("[source: financial_assumptions.md]\nSupport costs...", tool_call_id="1")]
    monkeypatch.setattr(FinancialAgent, "_research", lambda self, messages: [*messages, *research])

    result = _agent().analyze({"idea": SAMPLE_IDEA})

    assert [item.source for item in result.evidence] == ["financial_assumptions.md"]


def test_the_calculator_tool_is_registered_for_the_agent() -> None:
    agent = _agent(["search_company_docs", "calculate_financials"])
    assert "calculate_financials" in {tool.name for tool in agent.tools}


# --- The numbers -----------------------------------------------------------


@pytest.mark.parametrize(
    ("costs", "benefit", "payback", "roi"),
    [
        ([CostItem(item="Integration", one_time_egp=120_000)], 15_000, 8.0, 150.0),
        ([INTEGRATION], 15_000, 12.0, 100.0),
        ([CostItem(item="Integration", one_time_egp=120_000)], 20_000, 6.0, 200.0),
        ([CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)], 20_000, 8.0, 150.0),
    ],
)
def test_payback_and_roi(costs, benefit, payback, roi) -> None:
    result = with_computed_metrics(_finding(costs=costs, monthly_benefit_egp=benefit))
    assert result.payback_months == payback
    assert result.roi_percentage == roi


def test_an_idea_that_loses_money_has_negative_roi_and_no_payback() -> None:
    result = with_computed_metrics(
        _finding(costs=[CostItem(item="Platform", one_time_egp=100, monthly_egp=50)], monthly_benefit_egp=20)
    )
    assert result.payback_months is None
    assert result.roi_percentage == -360.0  # (20 - 50) * 12 / 100


def test_no_one_time_cost_means_no_roi() -> None:
    result = with_computed_metrics(
        _finding(costs=[CostItem(item="Subscription", monthly_egp=0)], monthly_benefit_egp=20_000)
    )
    assert result.roi_percentage is None


def test_no_costs_and_no_benefit() -> None:
    result = with_computed_metrics(_finding())
    assert result.payback_months is None
    assert result.roi_percentage is None
    assert result.tco_egp == 0


def test_tco_uses_the_horizon() -> None:
    result = with_computed_metrics(_finding(costs=[INTEGRATION], horizon_months=12))
    assert result.tco_egp == 180_000.0  # 120,000 + 5,000 * 12


def test_the_tool_and_the_finding_give_the_same_numbers() -> None:
    finding = with_computed_metrics(_finding(costs=[INTEGRATION], monthly_benefit_egp=15_000))
    text = calculate_financials.invoke(
        {"one_time_cost_egp": 120_000, "monthly_cost_egp": 5_000, "monthly_benefit_egp": 15_000}
    )
    assert f"Payback period: {finding.payback_months} months" in text
    assert f"First-year ROI: {finding.roi_percentage}%" in text
    assert f"{finding.tco_egp:,.1f} EGP" in text


def test_key_figures_show_the_computed_numbers() -> None:
    figures = with_computed_metrics(_finding(costs=[INTEGRATION], monthly_benefit_egp=15_000)).key_figures()
    assert figures["Payback period"] == "12.0 months"
    assert figures["First-year ROI"] == "100.0%"
    assert figures["TCO (36 months)"] == "300,000 EGP"


def test_costs_cannot_be_negative() -> None:
    with pytest.raises(ValidationError):
        CostItem(item="Test", one_time_egp=-100)
    with pytest.raises(ValidationError):
        CostItem(item="Test", monthly_egp=-50)
