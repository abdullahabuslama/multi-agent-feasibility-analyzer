"""Unit and integration tests for `TechnicalAgent` and `TechnicalFinding`."""

# [CHANGE] Added dedicated test suite for TechnicalAgent covering structured fields,
# source grounding, tool failure / empty search handling, deduplication, revision loops,
# and API serialization.

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool, tool
import pytest

from api.app import app
from config.settings import load_agents_config, load_tasks_config
from src.agents import build_agent
from src.agents.technical import (
    FeasibilityVerdict,
    ImplementationComplexity,
    SystemDependency,
    TechnicalAgent,
    TechnicalFinding,
)
from src.agents.validator import ValidatorAgent
from src.memory.short_term import get_checkpointer
from src.orchestrator.graph import build_graph
from src.orchestrator.state import Evidence, FindingStatus, ValidationResult
from tests.conftest import SAMPLE_IDEA, FakeChatModel


@tool
def fake_company_docs(query: str) -> str:
    """Mock company docs tool returning a source-tagged passage."""
    return "[source: architecture.md]\nCore platform runs on a web backend and relational database."


@tool
def fake_empty_search(query: str) -> str:
    """Mock search tool returning no results."""
    return "No matching web pages found."


@tool
def fake_failing_tool(query: str) -> str:
    """Mock tool simulating a down service or missing API key."""
    raise RuntimeError("EXA_API_KEY is not set.")


def _make_technical_agent(tools: list[BaseTool]) -> TechnicalAgent:
    return TechnicalAgent(
        name="technical",
        config=load_agents_config()["technical"],
        system_prompt="You are the test Technical Feasibility Analyst.",
        task=load_tasks_config().tasks.get("technical"),
        tools=tools,
    )


def _ask_tool(name: str, query: str = "architecture") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": {"query": query}, "id": f"call-{name}"}])


def test_technical_agent_builds_with_expected_schema_and_tools() -> None:
    agent = build_agent("technical")

    assert isinstance(agent, TechnicalAgent)
    assert agent.output_type is TechnicalFinding
    assert [t.name for t in agent.tools] == ["search_company_docs", "web_search"]
    assert "security_constraints" in agent.system_prompt
    assert "Risk Agent" in agent.system_prompt  # [CHANGE] Updated to match prompt casing ("Risk Agent" with capital A)


def test_technical_finding_fields_preserve_identity_and_serialize_via_api(fake_llm: FakeChatModel) -> None:
    # [CHANGE] Verify TechnicalFinding extra fields pass through guardrails, blackboard, and FastAPI.
    fake_llm.answers[TechnicalFinding] = TechnicalFinding(
        agent="wrong-name",
        status=FindingStatus.PENDING,
        summary="Feasible with constraints (score 7.0/10, high complexity).",
        score=7.04,
        feasibility_verdict=FeasibilityVerdict.FEASIBLE_WITH_CONSTRAINTS,
        complexity=ImplementationComplexity.HIGH,
        requirements=["Arabic LLM gateway", "PII masking middleware"],
        dependencies=[
            SystemDependency(
                system_or_api="Orders API",
                access_type="read",
                notes="100 req/s default rate limit",
            )
        ],
        data_requirements=["Order status events via Kafka"],
        security_constraints=["DPO approval and DPA required before sending chat data to external AI"],
        missing_information=["Expected peak concurrent chat sessions"],
        assumptions=["Traffic stays within 100 req/s Orders API limit"],
        evidence=[Evidence(source="04_it_architecture.md", snippet="Core platform runs on Django.")],
    )

    response = TestClient(app).post("/analyses", json=SAMPLE_IDEA.model_dump())

    assert response.status_code == 200
    technical = response.json()["findings"]["technical"]
    assert technical["agent"] == "technical"
    assert technical["status"] == "done"
    assert technical["score"] == 7.0
    assert technical["feasibility_verdict"] == "feasible_with_constraints"
    assert technical["complexity"] == "high"
    assert technical["dependencies"][0]["system_or_api"] == "Orders API"
    assert technical["security_constraints"] == [
        "DPO approval and DPA required before sending chat data to external AI"
    ]


def test_grounding_keeps_observed_sources_and_flags_hallucinated_citations(fake_llm: FakeChatModel) -> None:
    # [CHANGE] Verify sources returned by tools stay in evidence while fabricated sources move to missing_information.
    fake_llm.tool_replies = [_ask_tool("fake_company_docs")]
    fake_llm.answers[TechnicalFinding] = TechnicalFinding(
        agent="technical",
        status=FindingStatus.DONE,
        summary="Checked architecture.",
        score=7.5,
        evidence=[
            Evidence(source="architecture.md", snippet="Core platform runs on a web backend and relational database."),
            Evidence(source="invented_spec.md", snippet="Invented claim not from any tool."),
        ],
    )

    finding = _make_technical_agent([fake_company_docs]).analyze({"idea": SAMPLE_IDEA})

    assert [ev.source for ev in finding.evidence] == ["architecture.md"]
    assert any("invented_spec.md" in item for item in finding.missing_information)


def test_tool_failure_and_empty_search_are_recorded_in_missing_information(fake_llm: FakeChatModel) -> None:
    # [CHANGE] Ensure TechnicalAgent handles down tools and empty search results gracefully.
    fake_llm.tool_replies = [_ask_tool("fake_failing_tool"), _ask_tool("fake_empty_search")]
    fake_llm.answers[TechnicalFinding] = TechnicalFinding(
        agent="technical",
        status=FindingStatus.DONE,
        summary="Partial technical check.",
        score=4.5,
        evidence=[],
    )

    finding = _make_technical_agent([fake_failing_tool, fake_empty_search]).analyze({"idea": SAMPLE_IDEA})

    assert finding.status == FindingStatus.DONE
    assert any("failed during research" in item for item in finding.missing_information)
    assert any("No internal documents or external web sources matched" in item for item in finding.missing_information)


def test_missing_evidence_with_tools_adds_discovery_gap(fake_llm: FakeChatModel) -> None:
    fake_llm.answers[TechnicalFinding] = TechnicalFinding(
        agent="technical",
        status=FindingStatus.DONE,
        summary="No evidence cited.",
        score=6.0,
        evidence=[],
    )

    finding = _make_technical_agent([fake_company_docs]).analyze({"idea": SAMPLE_IDEA})

    assert any("No supporting technical evidence was cited" in item for item in finding.missing_information)


def test_cleanup_deduplicates_lists_and_dependencies(fake_llm: FakeChatModel) -> None:
    fake_llm.answers[TechnicalFinding] = TechnicalFinding(
        agent="technical",
        status=FindingStatus.DONE,
        summary="  Cleaned summary.  ",
        score=8.24,
        requirements=[" Redis cache ", "redis cache", ""],
        dependencies=[
            SystemDependency(system_or_api=" Orders API ", access_type="read", notes=" rate limit 100 req/s "),
            SystemDependency(system_or_api="orders api", access_type="read", notes="duplicate"),
        ],
        data_requirements=["Order events", "order events"],
        security_constraints=["PII masking", "pii masking"],
        assumptions=["Normal traffic", "  "],
        evidence=[
            Evidence(source="05_api_and_integrations.md", snippet="Default rate limit: 100 requests per second."),
            Evidence(source="05_api_and_integrations.md", snippet="Default rate limit: 100 requests per second."),
        ],
    )

    finding = _make_technical_agent([]).analyze({"idea": SAMPLE_IDEA})

    assert finding.summary == "Cleaned summary."
    assert finding.score == 8.2
    assert finding.requirements == ["Redis cache"]
    assert len(finding.dependencies) == 1
    assert finding.dependencies[0].system_or_api == "Orders API"
    assert finding.data_requirements == ["Order events"]
    assert finding.security_constraints == ["PII masking"]
    assert finding.assumptions == ["Normal traffic"]
    assert len(finding.evidence) == 1


def test_revision_round_passes_validator_issues_to_technical_agent(
    fake_llm: FakeChatModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    # [CHANGE] Verify Validator -> Technical revision loop delivers reviewer issues on rerun.
    verdicts = iter(
        [
            ValidationResult(
                approved=False,
                summary="Missing API rate limit check.",
                issues=["Verify Orders API 100 req/s limit and checkout latency."],
                revision_requests=["technical"],
            ),
            ValidationResult(approved=True, summary="All good."),
        ]
    )
    monkeypatch.setattr(ValidatorAgent, "analyze", lambda self, state: next(verdicts))

    seen_requests: list[str] = []
    original_analyze = TechnicalAgent.analyze

    def spy_analyze(self, state):
        seen_requests.append(self._request(state))
        return original_analyze(self, state)

    monkeypatch.setattr(TechnicalAgent, "analyze", spy_analyze)

    result = build_graph(get_checkpointer()).invoke({"idea": SAMPLE_IDEA}, {"configurable": {"thread_id": "tech-rev"}})

    assert len(seen_requests) == 2
    assert "Verify Orders API 100 req/s limit" in seen_requests[1]
    assert result["validation"].approved is True
    assert isinstance(result["findings"]["technical"], TechnicalFinding)
