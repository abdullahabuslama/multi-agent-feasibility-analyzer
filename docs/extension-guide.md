# Extension Guide

This document explains how to add a new agent to the Multi-Agent Feasibility Analyzer repository.

---

## 1. Required Files

---

---

## 1. Required Files

The following files must be created or modified to add a new agent:

| File | Purpose |
|------|---------|
| `src/agents/<name>.py` | Agent class implementation |

---

## 2. Registration Process

### 2.1 Agent Class

Create the agent class in `src/agents/<name>.py`, following the established patterns:

- **Analyst agents** extend `AnalystAgent` (which provides the shared research loop)
- **Supervisor/Validator/Reporter** extend `BaseAgent`
- Set `output_type` to your Pydantic model (subclass of `AgentFinding` for analysts)
- Implement `analyze(state)` returning your output model

```python

---

## 3. State Model Integration

The agent's output model must be compatible with the blackboard and workflow:

- **For analyst agents:** Subclass `AgentFinding` and set `output_type` on the agent class
- **For supervisor/validator/reporter:** Use any Pydantic model as `output_type`
- The output model's fields are automatically written to `FeasibilityState.findings[agent_name]` via the blackboard's `_write_finding()` function
- The `findings` dict uses a reducer: `lambda old, new: {**old, **new}` — so parallel agents can each add their key without overwriting

**Example:** If your agent outputs `MyFinding` with fields `my_field` and `my_score`, these will appear in `state["findings"]["my_agent"]` as:

```json

---

## 4. Prompt Integration

1. Create `src/prompts/system_messages/<name>.md`
2. The prompt is loaded at agent construction time via:
   ```python
   prompt_file: system_messages/<name>.md  # in agents.yaml
   ```
3. The prompt text is read using:
   ```python
   PROMPTS_DIR / config.prompt_file  # where PROMPTS_DIR = src/prompts
   ```
4. Follow the style of existing prompts (supervisor.md, financial.md, etc.)

---

## 5. Test Integration

Create `tests/test_agents/test_<name>.py` using the `fake_llm` fixture:

```python
import pytest
from src.agents.my_agent import MyAgent, MyFinding
from config.models import AgentConfig
from src.orchestrator.state import BusinessIdea, FindingStatus
from src.tools.base import resolve_tools


@pytest.fixture
def my_agent_config(fake_llm) -> AgentConfig:
    return AgentConfig(
        class_path="src.agents.my_agent.MyAgent",
        role="My Agent",
        goal="What the agent decides",
        backstory="Persona description",
        prompt_file="system_messages/my_agent.md",
        tools=["search_company_docs"],
    )

---

## 6. Dependency Injection Pattern

The agent is automatically registered via the `build_agent()` factory — **no code changes needed** beyond the files above:

1. `config/agents.yaml` declares the agent with `class_path: src.agents.<name>.MyAgent`
2. `build_agent("my_agent")` dynamically imports `src.agents.my_agent.MyAgent`
3. The agent is loaded with its `config`, `system_prompt`, `task`, and `tools` from the YAML config

---

## 5. Configuration Requirements

### 5.1 `config/agents.yaml`

Required fields for each agent:

| Field | Required? | Description |
|-------|-----------|-------------|
| `class_path` | ✅ | `module.ClassName` — used by `build_agent()` to import the agent |
| `role` | ✅ | Display name/role of the agent |
| `goal` | ✅ | What the agent decides |
| `backstory` | ✅ | Persona description (included in the prompt context) |
| `prompt_file` | ✅ | Relative to `src/prompts/` — the system prompt |
| `tools` | ✅ | List of tool names from the registry (`search_company_docs`, `web_search`) |
| `llm` | ✐ (optional) | Nested dict with `temperature`, `model`, `provider`, `max_tokens` |

### 5.2 `config/tasks.yaml`

Required changes:

1. **Add agent to a stage** in `workflow.stages` (list of lists)
2. **Add `tasks:` entry** with:
   - `description`: What the agent should do (read by the supervisor)
   - `expected_output`: What the agent should return (read by the supervisor)

**Stage constraint:** The validator must be alone in its stage (enforced by `config/models.py`).

---
## 8. Code Examples from Existing Agents

### 5.1 Supervisor Agent (simplified)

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
  llm:
    temperature: 0.0
```
```
4. The agent is added to the workflow graph via `graph.add_node("my_agent", ...)`
5. The `config/tasks.yaml` stages list determines where the agent runs

**No manual registration in Python code is required.** The YAML-driven approach is the primary extension mechanism.

---
## 7. Logging Pattern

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


def test_my_agent_returns_typed_finding(fake_llm, my_agent_config) -> None:
    """`analyze()` must return a `MyFinding` signed with the agent name and DONE status."""
    agent = MyAgent(
        name="my_agent",
        config=my_agent_config,
        system_prompt="You are my agent.",
        task=None,
        tools=resolve_tools(["search_company_docs"]),
    )

    state = {"idea": BusinessIdea(idea="Test idea", context=None)}
    result = agent.analyze(state)

    assert isinstance(result, MyFinding)
    assert result.agent == "my_agent"
    assert result.status == FindingStatus.DONE
    assert isinstance(result.my_field, str)
    assert isinstance(result.my_score, float)
```
5. Include instructions about:
   - What the agent decides
   - Evidence requirements (cite sources)
   - Output format matching your schema
   - Any constraints or constraints

---
## 5. Test Integration

---
{
  "my_field": "my value",
  "my_score": 7.5
}
```
# src/agents/my_agent.py
from src.agents.analyst import AnalystAgent, FINAL_ANSWER_REQUEST
from src.orchestrator.state import AgentFinding, Evidence, FeasibilityState, FindingStatus
from pydantic import BaseModel, Field


class MyFinding(AgentFinding):
    """Extended finding with my-specific fields."""
    my_field: str = Field(default="", description="My specific field")
    my_score: float = Field(default=0.0, ge=0, le=10)


class MyAgent(AnalystAgent):
    output_type = MyFinding

    def analyze(self, state: FeasibilityState) -> MyFinding:
        # Your implementation here
        ...
        return finding.model_copy(update={"agent": self.name, "status": FindingStatus.DONE})
```

### 2.2 System Prompt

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

### 2.3 Agent Declaration in `config/agents.yaml`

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
  llm:
    temperature: 0.0
    max_tokens: 2500
```

### 2.3 Workflow Stages in `config/tasks.yaml`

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
| `src/prompts/system_messages/<name>.md` | System prompt for the LLM |
| `config/agents.yaml` | Agent declaration (added or updated) |
| `config/tasks.yaml` | Workflow stages and task descriptions (added or updated) |
| `tests/test_agents/test_<name>.py` | Unit tests using the `fake_llm` fixture |

---
## 2. Registration Process