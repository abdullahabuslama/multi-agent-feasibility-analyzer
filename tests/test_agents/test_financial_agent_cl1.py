"""Unit tests for FinancialAgentCl1.

Tests use the `fake_llm` fixture from `tests/conftest.py`, so no API key
and no network are required.
"""

from src.agents.financial_agent_cl1 import FinancialAgentCl1, FinancialFindingCl1
from config.models import AgentConfig
from src.orchestrator.state import BusinessIdea, FindingStatus
from src.tools.base import resolve_tools


def test_financial_agent_cl1_returns_typed_finding(fake_llm) -> None:
    """`analyze()` must return a `FinancialFindingCl1` signed with the agent name and DONE status."""
    config = AgentConfig(
        class_path="src.agents.financial_agent_cl1.FinancialAgentCl1",
        role="Financial Analyst CL1",
        goal="Test financial analysis",
        backstory="Test backstory",
        prompt_file="system_messages/financial_agent_cl1.md",
        tools=["search_company_docs"],
    )

    agent = FinancialAgentCl1(
        name="financial_agent_cl1",
        config=config,
        system_prompt="You are a financial analyst.",
        task=None,
        tools=resolve_tools(["search_company_docs"]),
    )

    state = {
        "idea": BusinessIdea(
            idea="Add an AI chat assistant for order tracking.",
            context="Pilot budget around EGP 1.5 million.",
        )
    }

    result = agent.analyze(state)

    assert isinstance(result, FinancialFindingCl1)
    assert result.agent == "financial_agent_cl1"
    assert result.status == FindingStatus.DONE
    assert isinstance(result.assumptions, list)
    assert isinstance(result.evidence, list)


def test_financial_agent_cl1_has_expected_output_type() -> None:
    """The class must declare `FinancialFindingCl1` as its `output_type`."""
    assert FinancialAgentCl1.output_type is FinancialFindingCl1