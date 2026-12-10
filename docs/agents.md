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
- **Model**: OpenRouter `nvidia/nemotron-3.5-super-vl:free` (needs `OPENROUTER_API_KEY`). Risk, Validator and Reporter use the same OpenRouter model (their requests are too big for Groq's free tier); Supervisor, Financial and Competitor use Groq `openai/gpt-oss-120b`.
- **Configuration**: `config/agents.yaml` - technical entry

### Financial Agent

- **Role**: Financial feasibility analysis
- **Goal**: Estimate costs, savings, ROI, payback period, and total cost of ownership
- **Stage**: Stage 1 (runs in parallel with Technical and Competitor)
- **Output**: `FinancialFinding` (subclass of `AgentFinding` with cost/benefit fields)
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`, `calculate_financials`
- **Configuration**: `config/agents.yaml` - financial entry
- **Numbers**: payback, ROI, and TCO are computed by code (`compute_financials`), never by the LLM. See [financial-calculation-methodology.md](financial-calculation-methodology.md).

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
- **Severity**: computed by code with `severity_of(likelihood, impact)`. Points: low 1, medium 2, high 3, critical 4. The product gives the severity: ≤2 low, ≤4 medium, ≤8 high, else critical.
- **Base Class**: `AnalystAgent`
- **Tools**: `search_company_docs`, `web_search`
- **Configuration**: `config/agents.yaml` - risk entry

### Validator Agent

- **Role**: Review and validation
- **Goal**: Check evidence, contradictions, calculations, and assumptions across all findings
- **Stage**: Stage 3 (runs alone - no other agents in this stage)
- **Output**: `ValidationResult` with approved/summary/issues/revision_requests
- **Base Class**: `BaseAgent`
- **Checks by code**: a missing finding, a finding that is not `DONE`, or a finding without evidence always sends that agent back.
- **Revisions**: the workflow re-runs the earliest stage that has a flagged agent, at most 2 times (`max_revisions`).
- **Configuration**: `config/agents.yaml` - validator entry

### Reporter Agent

- **Role**: Report generation
- **Goal**: Generate final markdown report with evidence-based recommendation
- **Stage**: Stage 4 (final stage)
- **Output**: `FinalReport` with `markdown`, `overall_score`, and `component_scores`
- **Base Class**: `BaseAgent`
- **How**: the LLM writes only the Markdown (`ReportDraft`). Code adds a "## Key numbers" section under the title (scores and each finding's `key_figures()`) and the weighted score from `src/orchestrator/scoring.py`.
- **Configuration**: `config/agents.yaml` - reporter entry

## Agent Workflow

```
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
   - Implement `analyze(state)` returning your output model (a `BaseAgent`), or override `_finalize(finding, messages)` to check or complete the LLM's finding (an `AnalystAgent`)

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
     key_slot: 0   # which API key it tries first
     llm:
       temperature: 0.0
   ```

4. **Add to `config/tasks.yaml`**:
   - Add agent name to the appropriate stage in `workflow.stages`
   - Add `tasks:` entry with `description` and `expected_output`

5. **Add tests** in `tests/test_agents/test_<name>.py` using the `fake_llm` fixture

6. **No code registration needed** — `build_agent()` instantiates from config automatically

## API Keys per Agent

Each agent has a `key_slot` in `config/agents.yaml`. It tries that key first, then the next ones. Agents in the same stage use different slots, so they do not share one key's rate limit.

| Agent | `key_slot` |
|-------|-----------|
| Supervisor | 0 |
| Technical | 0 |
| Financial | 1 |
| Competitor | 2 |
| Risk | 1 |
| Validator | 1 |
| Reporter | 2 |

Slot 0 is `GROQ_API_KEY`, slot 1 is `GROQ_API_KEY_2`, and so on (the same for OpenRouter and Exa). With fewer keys, the slots wrap round. **One key per provider still works.**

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
