"""Offline competitor contract, evidence filtering and downstream handoff."""

from langchain_core.messages import ToolMessage

from src.agents import build_agent
from src.agents.competitor import CompetitorFinding, CompetitorProfile
from src.memory import blackboard
from src.orchestrator.state import Evidence, FindingStatus
from tests.conftest import SAMPLE_IDEA
from src.orchestrator.scoring import score_findings

SOURCE = "https://example.com/product"
FAKE_SOURCE = "https://example.org/unsupported"


def test_sourced_finding_and_handoff(fake_llm, monkeypatch):
    fake_llm.answers[CompetitorFinding] = CompetitorFinding(
        agent="wrong-name", status=FindingStatus.PENDING, summary="Synthetic benchmark",
        score=6, confidence="high",
        competitors=[
            CompetitorProfile(name="Supported", competitor_type="direct", sources=[SOURCE]),
            CompetitorProfile(name="Unsupported", competitor_type="indirect", sources=[FAKE_SOURCE]),
        ],
        evidence=[Evidence(source=SOURCE, snippet="Synthetic feature"),
                  Evidence(source=FAKE_SOURCE, snippet="Unsupported")],
        competitive_threats=["Synthetic threat"],
    )
    agent = build_agent("competitor")
    monkeypatch.setattr(agent, "_research", lambda messages: [*messages, ToolMessage(
        content=f"[source: {SOURCE}]\nSynthetic feature", tool_call_id="test")])
    state = {"idea": SAMPLE_IDEA}
    update = agent.run(state)
    shared = {**state, **update}
    findings = blackboard.read_findings(shared)
    result = findings["competitor"]
    assert isinstance(result, CompetitorFinding)
    assert result.agent == "competitor"
    assert result.status == FindingStatus.DONE
    assert [p.name for p in result.competitors] == ["Supported"]
    assert result.competitors[0].pricing is None
    assert [e.source for e in result.evidence] == [SOURCE]
    assert result.confidence == "medium"
    assert result.score is None
    assert CompetitorFinding.model_validate_json(result.model_dump_json()) == result
    assert "Synthetic threat" in build_agent("risk")._request(shared)
    assert "competitive_threats" in build_agent("reporter")._request(shared, findings, score_findings(findings))


def test_no_evidence_fails_closed(fake_llm, monkeypatch):
    agent = build_agent("competitor")
    monkeypatch.setattr(agent, "_research", lambda messages: messages)
    result = agent.run({"idea": SAMPLE_IDEA})["findings"]["competitor"]
    assert isinstance(result, CompetitorFinding)
    assert result.status == FindingStatus.FAILED
    assert result.score is None
    assert result.confidence == "low"
    assert not result.competitors
    assert result.missing_information


def test_profile_requires_matching_public_evidence(fake_llm, monkeypatch):
    fake_llm.answers[CompetitorFinding] = CompetitorFinding(
        agent="competitor",
        status=FindingStatus.DONE,
        summary="Unsupported market conclusion",
        score=7,
        market_overview="Unsupported market overview",
        competitors=[CompetitorProfile(name="Example", competitor_type="direct", sources=[SOURCE])],
        evidence=[
            Evidence(source="internal.md", snippet="Company context"),
            Evidence(source=SOURCE, snippet="  "),
            Evidence(source=FAKE_SOURCE, snippet="Was mentioned in a passage"),
        ],
        recommendations=["Unsupported recommendation"],
    )
    agent = build_agent("competitor")
    monkeypatch.setattr(agent, "_research", lambda messages: [
        *messages,
        ToolMessage(content=f"[source: {SOURCE}]\nPublic result", tool_call_id="public"),
        ToolMessage(
            content=f"[source: internal.md]\nText mentioning [source: {FAKE_SOURCE}]",
            tool_call_id="internal",
        ),
    ])

    finding = agent.run({"idea": SAMPLE_IDEA})["findings"]["competitor"]

    assert finding.status == FindingStatus.FAILED
    assert finding.score is None
    assert not finding.competitors
    assert not finding.market_overview
    assert not finding.recommendations
    assert [item.source for item in finding.evidence] == ["internal.md"]
