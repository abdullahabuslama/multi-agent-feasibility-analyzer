"""Unit and integration tests for `RiskAgent` and `RiskFinding`."""

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool, tool

from config.settings import load_agents_config, load_tasks_config
from src.agents import build_agent
from src.agents.risk import RiskAgent, RiskCategory, RiskFinding, RiskItem, RiskLevel, severity_of
from src.orchestrator.state import AgentFinding, Evidence, FindingStatus
from tests.conftest import SAMPLE_IDEA, FakeChatModel


@tool
def fake_policy_docs(query: str) -> str:
    """Mock company policy docs returning a source-tagged passage."""
    return "[source: 06_security_and_data_policy.md]\nPII must be masked before external AI calls."


def _make_risk_agent(tools: list[BaseTool]) -> RiskAgent:
    return RiskAgent(
        name="risk",
        config=load_agents_config()["risk"],
        system_prompt="You are the test Risk Analyst.",
        task=load_tasks_config().tasks.get("risk"),
        tools=tools,
    )


def test_risk_agent_builds_with_expected_schema_and_tools() -> None:
    agent = build_agent("risk")

    assert isinstance(agent, RiskAgent)
    assert agent.output_type is RiskFinding
    assert [t.name for t in agent.tools] == ["search_company_docs", "web_search"]
    assert "risk_register" in agent.system_prompt


def test_risk_finding_deduplicates_and_verifies_sources(fake_llm: FakeChatModel) -> None:
    fake_llm.tool_replies = [
        AIMessage("", tool_calls=[{"name": "fake_policy_docs", "args": {"query": "PII"}, "id": "c1"}])
    ]
    fake_llm.answers[RiskFinding] = RiskFinding(
        agent="wrong",
        status=FindingStatus.PENDING,
        summary="  Moderate privacy and AI risks.  ",
        score=6.44,
        overall_risk_level=RiskLevel.MEDIUM,
        risk_register=[
            RiskItem(
                category=RiskCategory.PRIVACY,
                description=" PII leaked to external LLM ",
                likelihood=RiskLevel.MEDIUM,
                impact=RiskLevel.HIGH,
                severity=RiskLevel.HIGH,
                mitigation=" Mask PII before sending ",
            ),
            RiskItem(
                category=RiskCategory.PRIVACY,
                description="pii leaked to external llm",
                likelihood=RiskLevel.MEDIUM,
                impact=RiskLevel.HIGH,
                severity=RiskLevel.HIGH,
                mitigation="duplicate",
            ),
        ],
        assumptions=["DPA signed before launch", " "],
        evidence=[
            Evidence(source="06_security_and_data_policy.md", snippet="PII must be masked."),
            Evidence(source="invented_policy.md", snippet="Not returned by tool."),
        ],
    )

    finding = _make_risk_agent([fake_policy_docs]).analyze(
        {
            "idea": SAMPLE_IDEA,
            "findings": {
                "technical": AgentFinding(agent="technical", status=FindingStatus.DONE, summary="Needs PII masking."),
            },
        }
    )

    assert finding.agent == "risk"
    assert finding.status == FindingStatus.DONE
    assert finding.summary == "Moderate privacy and AI risks."
    assert finding.score == 6.4
    assert len(finding.risk_register) == 1
    assert finding.risk_register[0].mitigation == "Mask PII before sending"
    assert finding.assumptions == ["DPA signed before launch"]
    assert [ev.source for ev in finding.evidence] == ["06_security_and_data_policy.md"]


@pytest.mark.parametrize(
    ("likelihood", "impact", "severity"),
    [
        (RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.LOW),
        (RiskLevel.LOW, RiskLevel.CRITICAL, RiskLevel.MEDIUM),
        (RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.HIGH),
        (RiskLevel.HIGH, RiskLevel.HIGH, RiskLevel.CRITICAL),
    ],
)
def test_severity_is_likelihood_times_impact(likelihood, impact, severity) -> None:
    assert severity_of(likelihood, impact) == severity


def test_llm_severity_is_replaced_by_the_computed_one(fake_llm, monkeypatch) -> None:
    fake_llm.answers[RiskFinding] = RiskFinding(
        agent="risk",
        status=FindingStatus.DONE,
        summary="One risk.",
        risk_register=[
            RiskItem(
                category=RiskCategory.SECURITY,
                description="Chat leaks order data.",
                likelihood=RiskLevel.HIGH,
                impact=RiskLevel.HIGH,
                severity=RiskLevel.LOW,  # wrong on purpose
                mitigation="Mask PII.",
            )
        ],
    )
    agent = build_agent("risk")
    monkeypatch.setattr(agent, "_research", lambda messages: messages)

    finding = agent.analyze({"idea": SAMPLE_IDEA})

    assert finding.risk_register[0].severity == RiskLevel.CRITICAL
