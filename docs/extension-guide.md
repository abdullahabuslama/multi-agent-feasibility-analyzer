# Extension Guide

This document explains how to extend the Multi-Agent Feasibility Analyzer: add an agent, a tool, a provider key, or a scoring weight.

**Most extensions are a change to data (YAML or one declaration), not to the engine.**

---

## 1. Required Files for a New Agent

The following files must be created or modified to add a new agent:

| File | Purpose |
|------|---------|
| `src/agents/<name>.py` | Agent class implementation |
| `src/prompts/system_messages/<name>.md` | System prompt for the LLM |
| `config/agents.yaml` | Agent declaration (added or updated) |
| `config/tasks.yaml` | Workflow stages, task descriptions, and scoring weight (added or updated) |
| `tests/test_agents/test_<name>.py` | Unit tests using the `fake_llm` fixture |
| `src/utils/post_processing.py` | Only for a new **analyst**: add its name to `ANALYST_ORDER`. The validator and the reporter read only the analysts listed there. |

---

## 2. Registration Process

### 2.1 Agent Class

Create the agent class in `src/agents/<name>.py`, following the established patterns:

- **Analyst agents** extend `AnalystAgent` (which provides the shared research loop)
- **Supervisor/Validator/Reporter** extend `BaseAgent`
- Set `output_type` to your Pydantic model (subclass of `AgentFinding` for analysts)
- An analyst usually does **not** override `analyze`. To check or complete the LLM's finding, override `_finalize(finding, messages)` (see 2.2).
- A `BaseAgent` implements `analyze(state)` returning your output model

```python
# src/agents/my_agent.py
from langchain_core.messages import BaseMessage
from pydantic import Field

from src.agents.analyst import AnalystAgent
from src.orchestrator.state import AgentFinding


class MyFinding(AgentFinding):
    """Extended finding with my-specific fields."""
    my_field: str = Field(default="", description="My specific field")
    my_score: float = Field(default=0.0, ge=0, le=10)


class MyAgent(AnalystAgent):
    output_type = MyFinding

    def _finalize(self, finding: MyFinding, messages: list[BaseMessage]) -> MyFinding:
        finding = super()._finalize(finding, messages)  # sets agent name and DONE
        # Your checks or computed fields here.
        return finding
```

### 2.2 The `_finalize` Hook

`AnalystAgent.analyze` runs the research loop, asks the LLM for the finding, then calls `self._finalize(finding, messages)`. `messages` holds the whole research (every tool call and result).

**Override `_finalize` to change the LLM's finding with code. Call `super()._finalize` first.**

Two agents use it today:

| Agent | What its `_finalize` does |
|-------|---------------------------|
| Financial | Removes evidence no tool returned. Recomputes payback, ROI, and TCO with `compute_financials`. |
| Risk | Removes duplicate risks. Computes each severity with `severity_of(likelihood, impact)`. Removes evidence no tool returned. |

To show numbers in the report's "## Key numbers" section, override `key_figures()` on your finding model. It returns a `dict[str, str]` (label to value). The reporter needs no change.

### 2.3 System Prompt

Create the system prompt in `src/prompts/system_messages/<name>.md`:

```markdown
You are my agent for NileCart.

Your job is to ...

Constraints:
- Base all claims on retrieved evidence.
- Cite sources as [source: filename] or [source: URL].
- Format output matching your output schema.

Output: Return a structured finding matching your output schema.
```

Include instructions about:
- What the agent decides
- Evidence requirements (cite sources)
- Output format matching your schema
- Any constraints

### 2.4 Agent Declaration in `config/agents.yaml`

```yaml
my_agent:
  class_path: src.agents.my_agent.MyAgent
  role: My Agent Role
  goal: >
    What this agent decides.
  backstory: >
    Persona description.
  prompt_file: system_messages/my_agent.md
  tools: [search_company_docs, web_search]
  key_slot: 0
  llm:
    temperature: 0.0
    max_tokens: 2500
```

### 2.5 Workflow Stages in `config/tasks.yaml`

```yaml
workflow:
  stages:
    - [technical, financial, competitor]
    - [my_agent]              # Add to a stage (or create a new one)
    - [risk]
    - [validator]
    - [reporter]

tasks:
  my_agent:
    description: >
      What this agent should do.
    expected_output: >
      What it should return.
```

---

## 3. State Model Integration

The agent's output model must be compatible with the blackboard and workflow:

- **For analyst agents:** Subclass `AgentFinding` and set `output_type` on the agent class
- **For supervisor/validator/reporter:** Use any Pydantic model as `output_type`
- The output model's fields are automatically written to `FeasibilityState.findings[agent_name]` via the blackboard's `_write_finding()` function
- The `findings` dict uses a reducer: `lambda old, new: {**old, **new}` — so parallel agents can each add their key without overwriting

**Example:** If your agent outputs `MyFinding` with fields `my_field` and `my_score`, these will appear in `state["findings"]["my_agent"]` as:

```json
{
  "my_field": "my value",
  "my_score": 7.5
}
```

---

## 4. Prompt Integration

1. Create `src/prompts/system_messages/<name>.md`
2. The prompt is loaded at agent construction time via:
   ```yaml
   prompt_file: system_messages/<name>.md  # in agents.yaml
   ```
3. The prompt text is read using:
   ```python
   PROMPTS_DIR / config.prompt_file  # where PROMPTS_DIR = src/prompts
   ```
4. Follow the style of existing prompts (supervisor.md, financial.md, etc.)

---

## 5. Test Integration

Create `tests/test_agents/test_<name>.py`. The `fake_llm` fixture runs for every test, so no API key is needed.

```python
from config.models import AgentConfig
from src.agents.my_agent import MyAgent, MyFinding
from src.orchestrator.state import BusinessIdea, FindingStatus
from src.tools.base import resolve_tools


def _agent() -> MyAgent:
    return MyAgent(
        name="my_agent",
        config=AgentConfig(
            class_path="src.agents.my_agent.MyAgent",
            role="My Agent",
            goal="What the agent decides",
            prompt_file="system_messages/my_agent.md",
            tools=["search_company_docs"],
        ),
        system_prompt="You are my agent.",
        task=None,
        tools=resolve_tools(["search_company_docs"]),
    )


def test_my_agent_returns_typed_finding(fake_llm) -> None:
    """`analyze()` must return a `MyFinding` signed with the agent name and DONE status."""
    state = {"idea": BusinessIdea(idea="Add an AI chat assistant for order tracking.")}
    result = _agent().analyze(state)

    assert isinstance(result, MyFinding)
    assert result.agent == "my_agent"
    assert result.status == FindingStatus.DONE
```

More on the fixtures: [testing.md](testing.md).

---

## 6. Dependency Injection Pattern

The agent is automatically registered via the `build_agent()` factory — **no code changes needed** beyond the files above:

1. `config/agents.yaml` declares the agent with `class_path: src.agents.<name>.MyAgent`
2. `build_agent("my_agent")` dynamically imports `src.agents.my_agent.MyAgent`
3. The agent is loaded with its `config`, `system_prompt`, `task`, and `tools` from the YAML config
4. The agent is added to the workflow graph via `graph.add_node("my_agent", ...)`
5. The `config/tasks.yaml` stages list determines where the agent runs

**No manual registration in Python code is required.** The YAML-driven approach is the primary extension mechanism. The one exception is `ANALYST_ORDER` (see section 1).

---

## 7. Configuration Requirements

### 7.1 `config/agents.yaml`

Required fields for each agent:

| Field | Required? | Description |
|-------|-----------|-------------|
| `class_path` | ✅ | `module.ClassName` — used by `build_agent()` to import the agent |
| `role` | ✅ | Display name/role of the agent |
| `goal` | ✅ | What the agent decides |
| `backstory` | optional | Persona description (included in the prompt context) |
| `prompt_file` | ✅ | Relative to `src/prompts/` — the system prompt |
| `tools` | optional | List of tool names from the registry (`search_company_docs`, `web_search`, `calculate_financials`) |
| `key_slot` | optional (default 0) | Which API key the agent tries first. Agents in the same stage must use different slots. |
| `llm` | optional | Nested dict with `temperature`, `model`, `provider`, `max_tokens` |

### 7.2 `config/tasks.yaml`

Required changes:

1. **Add agent to a stage** in `workflow.stages` (list of lists)
2. **Add `tasks:` entry** with:
   - `description`: What the agent should do (read by the supervisor)
   - `expected_output`: What the agent should return (read by the supervisor)
3. **Optional:** add a scoring weight (section 10)

**Stage constraint:** The validator must be alone in its stage (enforced by `config/models.py`).

---

## 8. Code Examples from Existing Agents

### 8.1 Supervisor Agent (simplified)

```yaml
# config/agents.yaml (supervisor entry)
supervisor:
  class_path: src.agents.supervisor.SupervisorAgent
  role: Orchestrator
  goal: >
    Understand the business idea and give every analyst a clear, focused brief
  backstory: >
    A senior strategy lead at an e-commerce company who has run many
    feasibility studies and knows which questions matter.
  prompt_file: supervisor.md
  tools: []
  key_slot: 0
  llm:
    temperature: 0.0
```

---

## 9. How to Add a Provider Key

Each provider has a list of keys: `NAME`, `NAME_2`, `NAME_3`, ... The base names live in **one place**: `PROVIDER_KEY_ENV` in `config/settings.py`.

```python
PROVIDER_KEY_ENV = {
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "exa": "EXA_API_KEY",
    "openai": "OPENAI_API_KEY",   # new provider: one line
}
```

**Adding a provider is one line in `PROVIDER_KEY_ENV`.** Then:

1. Install the provider's LangChain package (for example `langchain-openai`).
2. Set `provider:` and `model:` in the agent's `llm:` block, or `LLM_PROVIDER` / `LLM_MODEL` in `.env`.
3. Put `OPENAI_API_KEY` (and optional `OPENAI_API_KEY_2`, ...) in `.env`.
4. Optional: to fail over between keys on that provider's rate-limit errors, add its SDK error class names to `_FAILOVER_ERROR_CLASSES` in `src/utils/key_pool.py`. Without this, a single key still works.

`api_keys(provider)` reads the keys in order. It stops at the first missing number and skips empty values.

---

## 10. How to Add a Scoring Weight

The overall score (0-10) is a weighted average of the analysts' scores. The weights are in `config/tasks.yaml`:

```yaml
scoring:
  weights:
    technical: 0.30
    financial: 0.25
    risk: 0.15
    competitor: 0.10
    my_agent: 0.20     # new: use the agent's name
```

- **The weights do not need to add up to 1.** `score_findings` in `src/orchestrator/scoring.py` uses only `DONE` findings that have a score, and scales their weights to add up to 1.
- Negative weights are rejected at start-up.
- An agent without a weight is not part of the overall score.

---

## 11. Logging Pattern

Use the module-level logger pattern seen in all existing agents:

```python
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Inside analyze():
logger.info("MyAgent analyzing idea: %s", state["idea"].idea[:80])

# The graph automatically wraps every node with:
# - `trace_node("my_agent")` — logs start/duration/errors
# - `publish_node_events("my_agent")` — emits SSE events for the dashboard
```
