# Testing Document

This document analyzes the testing strategy used in the repository.

---
## 1. Unit Testing

---

## 1. Unit Testing

### 1.1 Framework and Philosophy

- **Framework:** `pytest` (version 9.x)
- **Philosophy:** Tests use no API key, no network, and no external services. All agents receive a `fake_llm` fixture that returns canned responses.
- **Test isolation:** Each test gets its own temporary SQLite database (via `run_store` fixture) and in-memory Qdrant with deterministic embeddings.

### 1.2 Unit Test Pattern

```python
def test_agent_returns_typed_finding(fake_llm) -> None:
    """`analyze()` must return a typed finding signed with the agent name."""

---

## 2. Integration Testing

### 2.1 Integration Test Strategy

- **Full workflow tests** (`tests/test_workflow.py`) run the entire graph with the `fake_llm` fixture and verify that all four findings are collected, the validator approves, and the reporter generates a markdown report starting with `# Feasibility report`.
- **SSE/event stream tests** (`tests/test_runs.py`) verify that the `/api/runs` endpoint correctly streams events and that the SQLite store persists run data across restarts.
- **API tests** (`tests/test_workflow.py::test_api_runs_an_analysis`, `::test_api_rejects_too_short_idea`) test the `POST /analyses` and `POST /api/runs` endpoints end-to-end.

### 2.2 Integration Test Coverage

| Test | What it verifies |
|------|-----------------|
| `test_full_run_collects_every_output` | All four findings (technical, financial, competitor, risk) are collected; validator approves; reporter generates report |
| `test_api_runs_an_analysis` | `POST /analyses` returns 200, all findings present, report markdown exists |

---

## 3. Mocking Approach

### 3.1 `fake_llm` Fixture

All tests use the `fake_llm` fixture from `tests/conftest.py`. This fixture provides:

- A `FakeChatModel` that returns canned `AgentFinding` responses when `with_structured_output(AgentFinding)` is called
- A `bind_tools` implementation that replay `tool_replies` in order, then answers without asking for tools
- The `fake_llm.answers` dict can be populated with custom responses per output type

### 3.2 Monkeypatching `_research`

To test the deterministic calculations, I'll monkeypatch `FinancialAgent._research` to return an empty list (no tool calls), forcing the agent to proceed directly to the final answer path.

```python
# In the test file:
monkeypatch.setattr(FinancialAgent, "_research", lambda self, messages: [])
```

This forces the agent to proceed directly to `structured_output()` and the deterministic post-processing path, allowing me to verify the computed fields without worrying about Qdrant or web search results.

### 3.3 Mocking `search_company_docs`

Since the in-memory knowledge base is empty, `search_company_docs` will return "No matching company documents found." To avoid this interfering with the test, I'll monkeypatch the module-level function:

```python
# In the test file:
from src.tools import search_company_docs

# Override to return a custom response
original = search_company_docs

def mock_search_company_docs(query: str) -> str:
    return "[source: dummy.doc]\nInitial cost: $1000\nRecurring cost: $100/month\nExpected savings: $200/month"

# Apply the patch:
import types
src.tools.search_company_docs = types.FunctionType(
    mock_search_company_docs,
    types.ModuleType("src.tools")
)
```

Or more simply, in the test file I can just patch the function used by the agent.

---
## 3.4 Test Data Strategy

| Test | Data Required | Source |
|------|--------------|--------|
| `test_financial_agent_returns_typed_finding` | `BusinessIdea`, `AgentFinding` | `fake_llm` fixture + `BusinessIdea` constructor |
| `test_financial_agent_deterministic_calculations` | `BusinessIdea`, mocked `_research` | `fake_llm` + `monkeypatch` |

No external test data files are required — all data is constructed inline.

---
## 3.5 Coverage Expectations

| Coverage Area | Current | Target | Gap |
|--------------|---------|--------|-----|
| `analyze()` method branches | 0% | 100% | 100% |
| Evidence provenance checks | 0% (indirect) | 100% | 100% |
| Deterministic calculation correctness | 0% | 100% | 100% |
| `AgentFinding` type assertions | indirect (workflow tests) | direct (new unit tests) | 100% |
```
| `test_api_rejects_too_short_idea` | Short ideas (<10 chars) return 422 validation error |

---
## 3. Agent Testing

### 3.1 Financial Agent Testing Gap

There is **no dedicated unit test** for the `FinancialAgent.analyze()` method in isolation with the new `FinancialFinding` subclass. The agent is only tested indirectly through:

- `test_workflow.py::test_full_run_collects_every_output` — verifies the financial finding appears in the aggregate output
- `test_runs.py` tests — verify the financial agent's start/finish events are recorded in the SSE stream

### 3.2 Required Additional Tests

I need to create the following tests in `tests/test_agents/test_financial_agent.py`:

1. **`test_financial_agent_returns_typed_finding`** — verifies `analyze()` returns `FinancialFinding` with `agent="financial"` and `status=DONE`
2. **`test_financial_agent_has_expected_output_type`** — verifies `FinancialAgent.output_type` is `FinancialFinding` (subclass of `AgentFinding`)
3. **`test_financial_agent_deterministic_calculations`** — given a state with known cost/savings values, verifies the agent's Python code produces the correct payback period and ROI (this requires mocking the LLM output so the agent proceeds to the deterministic post-processing path)

### 3.3 Test Data Strategy

- **`fake_llm` fixture:** All tests use this fixture, which returns canned `FinancialFinding` responses when `with_structured_output(FinancialFinding)` is requested.
- **Mocking the research loop:** To test the deterministic calculations, monkeypatch `FinancialAgent._research` to return an empty list, forcing the agent to proceed directly to the final answer path:

```python
import types
import src.agents.financial

def mock_research(self, messages):
    return []

src.agents.financial.FinancialAgent._research = types.MethodType(
    mock_research, src.agents.financial.FinancialAgent)
```

### 3.4 Financial Finding Model

The `FinancialFinding` model is now a subclass of `AgentFinding` in `src/agents/financial.py`, adding the following fields:

- `costs: list[CostItem]` — cost breakdown with one-time and recurring components in EGP
- `monthly_benefit_egp: float | None` — expected monthly benefit/savings
- `payback_months: float | None` — payback period computed deterministically in Python
- `roi_percentage: float | None` — return on investment computed deterministically in Python

Tests should construct `FinancialFinding` with known values and verify the computed fields match expected results (e.g., payback_months = 12.0 for 120,000 EGP one-time cost / 10,000 EGP net monthly benefit).

### 3.3 Coverage Expectations

- **Current coverage:** The financial agent is exercised end-to-end through the workflow tests, but unit test coverage for the `analyze()` method is 0%.
- **Target coverage:** 100% of the `analyze()` method branches should be covered, including:
  - Normal flow (LLM returns, finding posted)
  - Research loop with tool calls (mocked)
  - Deterministic calculation path
  - Edge case: empty assumptions, empty evidence
```
    from src.agents.financial import FinancialAgent
    from config.models import AgentConfig
    from src.orchestrator.state import BusinessIdea, FindingStatus
    from src.tools.base import resolve_tools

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

    assert isinstance(result, AgentFinding)
    assert result.agent == "financial"
    assert result.status == FindingStatus.DONE
    assert isinstance(result.assumptions, list)
    assert isinstance(result.evidence, list)
```