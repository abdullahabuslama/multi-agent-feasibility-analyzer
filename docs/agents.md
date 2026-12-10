# Agents Documentation

## Overview

The Multi-Agent Feasibility Analyzer uses a multi-disciplinary AI agent system to evaluate e-commerce business ideas. Each agent specializes in a different domain and operates within a LangGraph StateGraph workflow.

## Agent Roles

The following agents are currently defined in the system:

### Supervisor Agent

- **Role**: Orchestrator
- **Goal**: Understand the business idea and give every analyst a clear, focused brief
- **Stage**: Entry point - starts the workflow
- **Output**: `TaskPlan` with briefs for each agent
- **Base Class**: `BaseAgent`
- **Configuration**: `config/agents.yaml` - supervisor entry

### Technical Agent

- **Role**: Technical feasibility analysis
- **Goal**: Assess if the idea can be built with existing systems, data, and APIs
- **Stage**: Stage 1 (runs in parallel with Financial and Competitor)
- **Output**: `TechnicalFinding` with technical assessment, score, assumptions, evidence
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`
- **Configuration**: `config/agents.yaml` - technical entry

### Financial Agent

- **Role**: Financial feasibility analysis
- **Goal**: Estimate costs, savings, ROI, and payback period
- **Stage**: Stage 1 (runs in parallel with Technical and Competitor)
- **Output**: `FinancialFinding` (subclass of `AgentFinding` with cost/benefit fields)
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`
- **Configuration**: `config/agents.yaml` - financial entry
- **Design**: See `docs/financial-finding-design.md` for detailed output model

### Competitor Agent

- **Role**: Competitive landscape analysis
- **Goal**: Research existing solutions, pricing, and market positioning
- **Stage**: Stage 1 (runs in parallel with Technical and Financial)
- **Output**: `CompetitorFinding` with competitor analysis, score, assumptions, evidence
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`
- **Configuration**: `config/agents.yaml` - competitor entry

### Risk Agent

- **Role**: Risk assessment
- **Goal**: Identify and score risks with probability × impact, with mitigations
- **Stage**: Stage 2 (runs after Stage 1 findings are collected)
- **Output**: `RiskFinding` with risk register, score, assumptions, evidence
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`
- **Configuration**: `config/agents.yaml` - risk entry

### Validator Agent

- **Role**: Review and validation
- **Goal**: Check evidence, contradictions, calculations, and assumptions across all findings
- **Stage**: Stage 3 (runs alone - no other agents in this stage)
- **Output**: `ValidationResult` with approved/summary/issues/revision_requests
- **Base Class**: `BaseAgent`
- **Configuration**: `config/agents.yaml` - validator entry

### Reporter Agent

- **Role**: Report generation
- **Goal**: Generate final markdown report with evidence-based recommendation
- **Stage**: Stage 4 (final stage)
- **Output**: `FinalReport` with markdown report
- **Base Class**: `BaseAgent`
- **Configuration**: `config/agents.yaml` - reporter entry

## Agent Workflow

```mermaid
flowchart TD
    START --> Supervisor
    Supervisor --> [technical, financial, competitor] (Stage 1 — parallel)
    Stage 1 → risk (Stage 2)
    risk → validator (Stage 3 — review agent alone)
    validator → Router
        ├─ revision requested AND revision_count ≤ max_revisions (2)
        │   → rerun earliest stage containing requested agent
        │   → after rerun: loop back to validator
        └─ approved OR max_revisions reached
            → reporter (Stage 4)
    reporter → END
```

## Adding a New Agent

To add a new agent to the system:

1. **Create the agent class** in `src/agents/<name>.py`:
   - Extend `BaseAgent` or `AnalystAgent`
   - Set `output_type` to your Pydantic model (subclass of `AgentFinding` for analysts)
   - Implement `analyze(state)` returning your output model

2. **Create the system prompt** in `src/prompts/system_messages/<name>.md`

3. **Declare in `config/agents.yaml`**:
   ```yaml
   my_agent:
     class_path: src.agents.my_agent.MyAgent
     role: My Role
     goal: >
       What this agent decides.
     backstory: >
       Persona description.
     prompt_file: system_messages/my_agent.md
     tools: [search_company_docs, web_search]
     llm:
       temperature: 0.0
   ```

4. **Add to `config/tasks.yaml`**:
   - Add agent name to the appropriate stage in `workflow.stages`
   - Add `tasks:` entry with `description` and `expected_output`

5. **Add tests** in `tests/test_agents/test_<name>.py` using the `fake_llm` fixture

6. **No code registration needed** — `build_agent()` instantiates from config automatically

## Agent Output Models

| Agent | Output Model | Inherits From |
|-------|-------------|---------------|
| Technical | `TechnicalFinding` | `AgentFinding` |
| Financial | `FinancialFinding` | `AgentFinding` |
| Competitor | `CompetitorFinding` | `AgentFinding` |
| Risk | `RiskFinding` | `AgentFinding` |
| Supervisor | `TaskPlan` | `BaseModel` |
| Validator | `ValidationResult` | `BaseModel` |
| Reporter | `FinalReport` | `BaseModel` |

## Blackboard Pattern

Agents **never write state keys directly**. They return an output model, and `src/memory/blackboard.py` pins it in the correct state location. This is the single writer of agent results. The blackboard uses a reducer `lambda old, new: {**old, **new}` to merge findings from parallel agents without overwriting.
