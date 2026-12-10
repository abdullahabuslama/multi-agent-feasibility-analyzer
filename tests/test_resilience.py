"""Tests for centralized error classification, provider retry, structured-output retry, and partial execution."""

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, ValidationError
import pytest

from src.agents import build_agent
from src.agents.technical import TechnicalAgent
from src.memory.short_term import get_checkpointer
from src.orchestrator.events import EventKind, publish_node_events
from src.orchestrator.graph import build_graph
from src.orchestrator.state import AgentFinding, FindingStatus
from src.utils.errors import ProviderRetryExhaustedError, StructuredOutputError
from src.utils.llm import invoke_with_provider_retry, structured_output
from tests.conftest import SAMPLE_IDEA


class _SampleSchema(BaseModel):
    value: int


class _FlakyStructuredLLM:
    def __init__(self, errors: list[Exception]) -> None:
        self.calls = 0
        self.errors = errors
        self.seen_messages: list[list] = []

    def with_structured_output(self, schema, **_kwargs):
        def invoke(messages):
            self.calls += 1
            self.seen_messages.append(messages)
            if self.calls <= len(self.errors):
                raise self.errors[self.calls - 1]
            return schema(agent="technical", status=FindingStatus.DONE, summary="Recovered.")

        return RunnableLambda(invoke)


def test_provider_429_retries_and_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.utils.llm.time.sleep", lambda _s: None)
    calls = 0

    def flaky():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("Error code: 429 - rate_limit_exceeded. Please try again in 1.5s.")
        return "ok"

    assert invoke_with_provider_retry(flaky) == "ok"
    assert calls == 3


def test_provider_429_exhausts_retries_and_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.utils.llm.time.sleep", lambda _s: None)

    def always_429():
        raise RuntimeError("429 rate_limit_exceeded")

    with pytest.raises(ProviderRetryExhaustedError):
        invoke_with_provider_retry(always_429)


def test_provider_timeout_retries_and_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.utils.llm.time.sleep", lambda _s: None)
    calls = 0

    def flaky_timeout():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("Request timed out")
        return "ok"

    assert invoke_with_provider_retry(flaky_timeout) == "ok"
    assert calls == 2


def test_structured_output_retries_invalid_json_with_corrective_prompt() -> None:
    llm = _FlakyStructuredLLM([OutputParserException("Invalid JSON")])
    result = structured_output(llm, AgentFinding).invoke([HumanMessage("go")])

    assert llm.calls == 2
    assert result.summary == "Recovered."
    assert any("validation" in str(m.content).lower() for m in llm.seen_messages[1][1:])


def test_structured_output_retries_pydantic_validation_error() -> None:
    try:
        _SampleSchema.model_validate({"value": "not-an-int"})
    except ValidationError as exc:
        val_err = exc

    llm = _FlakyStructuredLLM([val_err])
    result = structured_output(llm, AgentFinding).invoke([HumanMessage("go")])

    assert llm.calls == 2
    assert result.summary == "Recovered."


def test_structured_output_raises_after_all_attempts_fail() -> None:
    llm = _FlakyStructuredLLM([OutputParserException("bad")] * 5)

    with pytest.raises(StructuredOutputError):
        structured_output(llm, AgentFinding).invoke([HumanMessage("go")])
    assert llm.calls == 3


def test_partial_workflow_continues_when_one_parallel_analyst_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_technical(self, _state):
        raise TimeoutError("Technical provider timed out")

    monkeypatch.setattr(TechnicalAgent, "analyze", fail_technical)
    from src.agents.competitor import CompetitorAgent, CompetitorFinding
    from src.orchestrator.state import Evidence
    monkeypatch.setattr(
        CompetitorAgent,
        "analyze",
        lambda self, _state: CompetitorFinding(
            agent="competitor",
            status=FindingStatus.DONE,
            summary="Canned competitor finding.",
            evidence=[Evidence(source="https://example.com/canned", snippet="Canned.")],
        ),
    )

    emitted: list[tuple[EventKind, str | None]] = []
    monkeypatch.setattr(
        "src.orchestrator.events.emit",
        lambda kind, agent=None, **_detail: emitted.append((kind, agent)),
    )

    result = build_graph(get_checkpointer()).invoke(
        {"idea": SAMPLE_IDEA},
        {"configurable": {"thread_id": "partial-run"}},
    )

    assert result["findings"]["technical"].status == FindingStatus.FAILED
    assert result["findings"]["financial"].status == FindingStatus.DONE
    assert result["findings"]["competitor"].status == FindingStatus.DONE
    assert result["report"].markdown.startswith("# Feasibility report")
    assert (EventKind.AGENT_FAILED, "technical") in emitted


def test_publish_node_events_emits_agent_failed_on_failed_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    financial = build_agent("financial")
    monkeypatch.setattr(financial, "analyze", lambda _s: (_ for _ in ()).throw(TimeoutError("timeout")))

    emitted: list[EventKind] = []
    monkeypatch.setattr("src.orchestrator.events.emit", lambda kind, _a=None, **_d: emitted.append(kind))

    update = publish_node_events("financial")(financial.run)({"idea": SAMPLE_IDEA})

    assert update["findings"]["financial"].status == FindingStatus.FAILED
    assert EventKind.AGENT_FAILED in emitted
    assert EventKind.AGENT_FINISHED not in emitted


def test_a_daily_limit_wait_fails_at_once_instead_of_freezing(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("src.utils.llm.time.sleep", sleeps.append)

    def daily_limit() -> str:
        raise RuntimeError("Error code: 429 - rate limit. Please try again in 2117.13s.")

    with pytest.raises(ProviderRetryExhaustedError, match="asked to wait"):
        invoke_with_provider_retry(daily_limit)
    assert sleeps == []
