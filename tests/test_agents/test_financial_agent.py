"""Unit tests for FinancialAgent.

Tests use the `fake_llm` fixture from `tests/conftest.py`, so no API key or
internet is required. All tests are fully deterministic.
"""
from pydantic import BaseModel, Field
import pytest

from src.agents.financial import CostItem, FinancialAgent, FinancialFinding, payback_months, roi_percentage
from config.models import AgentConfig
from src.orchestrator.state import BusinessIdea, FindingStatus
from src.tools.base import resolve_tools
from tests.conftest import SAMPLE_IDEA


# Helper: construct a FinancialFinding with known values for assertion
def _finding(
    *,
    agent: str = "financial",
    status: FindingStatus = FindingStatus.DONE,
    summary: str = "Test financial analysis",
    score: float | None = 8.5,
    assumptions: list[str] | None = None,
    evidence: list | None = None,
    costs: list[CostItem] | None = None,
    monthly_benefit_egp: float | None = None,
    payback_months: float | None = None,
    roi_percentage: float | None = None,
) -> FinancialFinding:
    """Return a FinancialFinding pre-populated with the given values."""
    if assumptions is None:
        assumptions = []
    if evidence is None:
        evidence = []
    if costs is None:
        costs = []

    finding = FinancialFinding(
        agent=agent,
        status=status,
        summary=summary,
        score=score,
        assumptions=assumptions,
        evidence=evidence,
        costs=costs,
        monthly_benefit_egp=monthly_benefit_egp,
        payback_months=payback_months,
        roi_percentage=roi_percentage,
    )
    return finding


# ---------------------------------------------------------------------------
# 1. Typed finding test
# ---------------------------------------------------------------------------


def test_financial_agent_returns_typed_finding(fake_llm) -> None:
    """`analyze()` returns `FinancialFinding` with agent name and DONE status."""
    agent = FinancialAgent(
        name="financial",
        config=AgentConfig(
            class_path="src.agents.financial.FinancialAgent",
            role="Financial Analyst",
            goal="Test financial analysis",
            backstory="Test backstory",
            prompt_file="system_messages/financial.md",
            tools=["search_company_docs"],
        ),
        system_prompt="You are a financial analyst.",
        task=None,
        tools=resolve_tools(["search_company_docs"]),
    )

    state = {"idea": SAMPLE_IDEA}

    result = agent.analyze(state)

    assert isinstance(result, FinancialFinding)
    assert result.agent == "financial"
    assert result.status == FindingStatus.DONE
    assert isinstance(result.assumptions, list)
    assert isinstance(result.evidence, list)


# ---------------------------------------------------------------------------
# 2. Output type test
# ---------------------------------------------------------------------------


def test_financial_agent_has_expected_output_type(fake_llm) -> None:
    """`FinancialAgent.output_type` is `FinancialFinding` (subclass of `AgentFinding`)."""
    assert FinancialAgent.output_type is FinancialFinding


# ---------------------------------------------------------------------------
# 3. Deterministic payback calculation
# ---------------------------------------------------------------------------


def test_payback_months_basic() -> None:
    """payback_months computes correctly for simple one-time cost / monthly benefit."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=0)],
        monthly_benefit_egp=15_000,
    )
    # payback = 120_000 / (15_000 - 0) = 8.0
    assert payback_months(finding) == 8.0


def test_payback_months_with_recurring_cost() -> None:
    """payback_months subtracts recurring monthly cost from net monthly benefit."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)],
        monthly_benefit_egp=15_000,
    )
    # net_monthly = 15_000 - 5_000 = 10_000; payback = 120_000 / 10_000 = 12.0
    assert payback_months(finding) == 12.0


def test_payback_months_positive_net_monthly() -> None:
    """payback_months returns None when net_monthly <= 0."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=100, monthly_egp=50)],
        monthly_benefit_egp=20,
    )
    # net_monthly = 20 - 50 = -30 <= 0, should return None
    assert payback_months(finding) is None


def test_payback_months_full_example() -> None:
    """payback_months = 12.0 for the example in the docstring."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)],
        monthly_benefit_egp=15_000,
    )
    assert payback_months(finding) == 12.0


# ---------------------------------------------------------------------------
# 4. Deterministic ROI calculation
# ---------------------------------------------------------------------------


def test_roi_percentage_basic() -> None:
    """roi_percentage computes correctly for simple cost/benefit."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=0)],
        monthly_benefit_egp=20_000,
    )
    # annual_net = (20000 - 0) * 12 = 240000
    # roi = 240000 / 120000 * 100 = 200.0
    assert roi_percentage(finding) == 200.0


def test_roi_percentage_with_recurring_cost() -> None:
    """roi_percentage subtracts recurring monthly cost from monthly benefit."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)],
        monthly_benefit_egp=20_000,
    )
    # annual_net = (20000 - 5000) * 12 = 180000
    # roi = 180000 / 120000 * 100 = 150.0
    assert roi_percentage(finding) == 150.0


def test_roi_percentage_zero_one_time_cost() -> None:
    """roi_percentage returns None when one_time cost is 0."""
    finding = _finding(
        costs=[CostItem(item="Integration", one_time_egp=0, monthly_egp=0)],
        monthly_benefit_egp=20_000,
    )
    assert roi_percentage(finding) is None


# ---------------------------------------------------------------------------
# 5. Full agent flow with fake_llm
# ---------------------------------------------------------------------------


def test_financial_agent_deterministic_calculations(fake_llm) -> None:
    """Verify payback_months and roi_percentage are computed correctly.

    Mocks the research loop so the agent proceeds directly to structured output
    and Python deterministic post-processing.
    """
    # Mock LLM to return a basic FinancialFinding (no tool calls needed)
    fake_llm.answers[FinancialFinding] = _finding(
        agent="financial",
        status=FindingStatus.DONE,
        summary="Pilot pays back.",
        costs=[
            CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000),
        ],
        monthly_benefit_egp=15_000,
    )

    # Mock research loop to return empty (no tool calls)
    import types
    import src.agents.financial

    original_research = src.agents.financial.FinancialAgent._research

    def mock_research(self, messages):
        return []

    src.agents.financial.FinancialAgent._research = types.MethodType(
        mock_research, src.agents.financial.FinancialAgent
    )

    try:
        agent = FinancialAgent(
            name="financial",
            config=AgentConfig(
                class_path="src.agents.financial.FinancialAgent",
                role="Financial Analyst",
                goal="Test financial analysis",
                backstory="Test backstory",
                prompt_file="system_messages/financial.md",
                tools=["search_company_docs"],
            ),
            system_prompt="You are a financial analyst.",
            task=None,
            tools=resolve_tools(["search_company_docs"]),
        )

        state = {"idea": BusinessIdea(
            idea="Add an AI chat assistant for order tracking.",
            context="Pilot budget around EGP 1.5 million.",
        )}

        result = agent.analyze(state)

        assert isinstance(result, FinancialFinding)
        assert result.agent == "financial"
        assert result.status == FindingStatus.DONE
        assert result.costs[0].item == "Integration"
        assert result.costs[0].one_time_egp == 120_000
        assert result.costs[0].monthly_egp == 5_000
        assert result.monthly_benefit_egp == 15_000
        assert result.payback_months == 12.0  # 120000 / (15000 - 5000) = 12.0
        assert result.roi_percentage == 100.0  # (15000-5000)*12 / 120000 * 100 = 100%
    finally:
        # Restore original _research
        src.agents.financial.FinancialAgent._research = original_research


# ---------------------------------------------------------------------------
# 6. Edge cases
# ---------------------------------------------------------------------------


def test_financial_finding_empty_costs() -> None:
    """FinancialFinding with no costs still validates."""
    finding = _finding(costs=[])
    assert finding.costs == []
    assert payback_months(finding) is None  # no cost => infinity payback
    assert roi_percentage(finding) is None  # no total cost => undefined ROI


def test_financial_finding_with_evidence() -> None:
    """FinancialFinding with evidence list works correctly."""
    from src.orchestrator.state import Evidence

    finding = _finding(
        evidence=[
            Evidence(source="doc1.md", snippet="Cost is 100 EGP"),
            Evidence(source="doc2.md", snippet="Savings is 200 EGP"),
        ]
    )
    assert len(finding.evidence) == 2
    assert finding.evidence[0].source == "doc1.md"
    assert finding.evidence[1].source == "doc2.md"


def test_financial_finding_pydantic_validation() -> None:
    """Pydantic validation rejects invalid values (negative one_time_egp)."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CostItem(item="Test", one_time_egp=-100, monthly_egp=0)  # ge=0 rejects negative

    with pytest.raises(ValidationError):
        CostItem(item="Test", one_time_egp=100, monthly_egp=-50)  # ge=0 rejects negative


def test_financial_agent_with_no_costs_no_benefit() -> None:
    """Agent with no costs and no benefit produces payback=None, roi=None."""
    finding = _finding(costs=[], monthly_benefit_egp=None)
    assert payback_months(finding) is None
    assert roi_percentage(finding) is None