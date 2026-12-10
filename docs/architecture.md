# Architecture Document

## 1. System Overview

The **Multi-Agent Feasibility Analyzer** is a LangChain/LangGraph-based multi-agent system that evaluates new e-commerce business ideas before the company commits resources. It follows a blackboard pattern where autonomous agents read from and write to a shared state, coordinated by a declarative workflow graph.

**Core mission:** Given a business idea (e.g., "Add an AI chat assistant for order tracking in Egyptian Arabic"), produce an evidence-backed feasibility report with a clear recommendation.

**Target company:** NileCart — a fictional Egyptian online retailer whose internal documents form the knowledge base.

### High-Level Architecture

```mermaid
flowchart TD
    subgraph Ext["External Systems"]
        User[("User<br/>Business Idea")]
        Groq[("Groq LLM<br/>openai/gpt-oss-120b")]
        OpenRouter[("OpenRouter<br/>Technical, Risk, Validator, Reporter")]
        Exa[("Exa API<br/>Public Web Search")]
        Qdrant[("Qdrant<br/>Vector Store")]
        SQLite[("SQLite<br/>.runs/runs.sqlite")]
    end

    subgraph API["API Layer — FastAPI + Uvicorn"]
        App[api/app.py<br/>FastAPI App]
        Routes[api/routes/<br/>analyses, runs, workflow]
    end

    subgraph Core["Core Application — src/"]
        Graph[src/orchestrator/graph.py<br/>LangGraph StateGraph]
        Agents[src/agents/<br/>7 Agent Classes]
        Tools[src/tools/<br/>Tool Registry]
        Memory[src/memory/<br/>Blackboard, RAG, Store]
        Utils[src/utils/<br/>LLM, Guardrails, Errors]
    end

    User -->|POST /analyses| App
    App -->|routes| Routes
    Routes -->|RunService| Graph
    Graph -->|nodes| Agents
    Agents -->|tools| Tools
    Agents -->|blackboard| Memory
    Agents -->|LLM| Groq
    Agents -->|LLM| OpenRouter
    Tools -->|search_company_docs| Qdrant
    Tools -->|web_search| Exa
    Memory -->|runs & events| SQLite

    classDef external fill:#f9f,stroke:#333,stroke-width:2px
    classDef api fill:#bbf,stroke:#333,stroke-width:2px
    classDef core fill:#d4f0fd,stroke:#333,stroke-width:2px
    class User,Groq,OpenRouter,Exa,Qdrant,SQLite external
    class App,Routes api
    class Graph,Agents,Tools,Memory,Utils core
```

---

## 2. Main Components

| Component | File | Responsibility |
|-----------|------|----------------|
| **Application Entry** | `api/app.py` | FastAPI app, router registration, SPA mounting |
| **Analysis Endpoint** | `api/routes/analyses.py` | `POST /analyses` — synchronous run-and-wait |
| **Runs Endpoint** | `api/routes/runs.py` | `POST /api/runs` — background runs with SSE streaming. Answers 429 when `MAX_CONCURRENT_RUNS` runs are already going. |
| **Workflow Endpoint** | `api/routes/workflow.py` | `GET /api/workflow` — config-driven workflow introspection |
| **Graph Builder** | `src/orchestrator/graph.py` | Builds LangGraph `StateGraph` from `config/tasks.yaml` |
| **State Model** | `src/orchestrator/state.py` | `FeasibilityState` TypedDict + all data models |
| **Router** | `src/orchestrator/router.py` | Revise-or-continue logic after validator |
| **Scoring** | `src/orchestrator/scoring.py` | `score_findings()`: weighted overall score (0-10) from `scoring.weights` in `config/tasks.yaml` |
| **Events** | `src/orchestrator/events.py` | `EventKind`, `emit()`, `publish_node_events()` for SSE |
| **Run Service** | `src/runs/service.py` | Executes graph in background or synchronous mode. Raises `RunLimitReachedError` when the run limit is reached. |
| **Run Store** | `src/runs/store.py` | SQLite persistence for runs and events |
| **Blackboard** | `src/memory/blackboard.py` | Single writer of agent outputs into shared state |
| **Long-Term Memory** | `src/memory/long_term.py` | Qdrant vector store (RAG layer) |
| **Short-Term Memory** | `src/memory/short_term.py` | In-memory LangGraph checkpointer |
| **Ingest** | `src/memory/ingest.py` | Load, chunk, store company documents |
| **Base Agent** | `src/agents/base.py` | `BaseAgent` abstract contract + `build_agent()` factory |
| **Analyst Agent** | `src/agents/analyst.py` | Shared tool-research loop for 4 analysts |
| **Agent Tools** | `src/tools/base.py` | `@register_tool` decorator + `TOOL_REGISTRY` |
| **Financial Calculator** | `src/tools/financial_calculator.py` | `compute_financials()` (payback, ROI, TCO) and the `calculate_financials` tool |
| **LLM Utils** | `src/utils/llm.py` | Chat model creation (one model per API key, in a `KeyFailoverChain`) + structured output with retries |
| **Key Pool** | `src/utils/key_pool.py` | Which API key an agent tries first (`key_slot`) and which keys it tries next |
| **Errors** | `src/utils/errors.py` | Sorts errors by HTTP status, then by text, into categories with a retry policy |
| **Config Settings** | `config/settings.py` | `.env` loader + YAML config loaders. `PROVIDER_KEY_ENV` and `api_keys()` list each provider's keys. |
| **Config Models** | `config/models.py` | Typed Pydantic shapes for YAML config |

---

## 3. Folder Structure Explanation

```
multi-agent-feasibility-analyzer/
├── config/                  # Declarative configuration (no code changes needed to modify workflow)
│   ├── agents.yaml          # Per-agent: class_path, role, goal, prompt_file, tools, llm overrides
│   ├── tasks.yaml           # Workflow stages, review config, task descriptions per agent
│   ├── models.py            # Pydantic models validating YAML structure at load time
│   └── settings.py          # .env loading, YAML config loaders with caching
├── data/
│   └── knowledge_base/      # 8 NileCart company documents (Markdown)
├── docs/                    # Architecture, onboarding, design docs
├── frontend/                # React + TypeScript + Vite dashboard (React Flow, Tailwind)
│   └── src/
│       ├── api/             # Generated API client + schema types
│       ├── run/             # Event-to-view derivation logic
│       ├── components/      # Graph, timeline, agent panel, live log, report
│       └── pages/           # Home and run view pages
├── src/                     # Core Python package
│   ├── agents/              # Agent implementations (BaseAgent, AnalystAgent, 7 concrete agents)
│   ├── tools/               # Tool registry + search_company_docs, web_search, calculate_financials
│   │                        #   (code_runner.py is an empty placeholder)
│   ├── orchestrator/        # State, graph, router, events, scoring (LangGraph wiring)
│   ├── runs/                # RunService + RunStore (execution + persistence)
│   ├── memory/              # Blackboard + Qdrant RAG + checkpointer + ingest
│   ├── utils/               # LLM client, key pool, guardrails, errors, logger, post-processing
│   └── prompts/             # System prompt files per agent
├── api/                     # FastAPI application layer
│   ├── app.py               # FastAPI app factory
│   ├── routes/              # analyses, runs, workflow endpoints
│   ├── schemas.py           # API response models (Pydantic)
│   ├── dependencies.py      # FastAPI Depends injection
│   └── static.py            # SPA static file serving
└── tests/                   # pytest suite (fake_llm, in-memory Qdrant, temp SQLite)
```

---

## 4. Architectural Patterns

### 4.1 Blackboard Pattern

The blackboard (`src/memory/blackboard.py`) is the **single writer** of agent outputs into the shared state. Agents never write state keys directly:

1. Agent's `analyze(state)` returns an output model (e.g., `AgentFinding`)
2. `BaseAgent.run()` calls `blackboard.post(output, state)`
3. `post()` matches the output type against `_WRITERS` registry and returns the correct state update dict
4. LangGraph merges the update into `FeasibilityState`

```python
# _WRITERS registry in blackboard.py
_WRITERS: dict[type, Callable] = {
    TaskPlan: _write_plan,        # → {"plan": plan}
    AgentFinding: _write_finding, # → {"findings": {agent: finding}}
    ValidationResult: _write_validation,  # → {"validation": result, "revision_count": n}
    FinalReport: _write_report,   # → {"report": report}
}
```

### 4.2 Configuration-as-Data

The workflow graph is **not hand-coded**. `src/orchestrator/graph.py` reads `config/tasks.yaml` and dynamically:

- Creates nodes for each agent via `build_agent(name)`
- Adds `START → entry_agent` edge
- Connects stages: every agent in stage N → every agent in stage N+1
- Adds conditional edge after the review agent via `route_after_review()`

This means adding/removing agents or changing execution order requires **only YAML edits**, no Python changes.

### 4.3 Dependency Injection via Factory

`build_agent(name)` in `src/agents/base.py` is the single factory:

1. Reads agent entry from `config/agents.yaml`
2. Dynamically imports the agent class via `class_path`
3. Loads system prompt from `src/prompts/<prompt_file>`
4. Loads task from `config/tasks.yaml`
5. Resolves tools from `TOOL_REGISTRY`
6. Instantiates the agent class

Agents receive all dependencies through their constructor — no global state or service locator.

### 4.4 Tool Registry Pattern

Tools are registered via `@register_tool` decorator in `src/tools/base.py`:

```python
TOOL_REGISTRY: dict[str, BaseTool] = {}

def register_tool(func):
    new_tool = tool(func)
    TOOL_REGISTRY[new_tool.name] = new_tool
    return new_tool
```

Tools are imported in `src/tools/__init__.py` to trigger registration, then resolved by name in `agents.yaml`.

### 4.5 Layered Error Handling with Retry

`src/utils/errors.py` + `src/utils/llm.py` provide:

- Error classification into categories. The HTTP status is checked first: 429 is a rate limit, 401/402/403 are auth errors, 413 (request too large) is not retried, 5xx is a server error, and any other 4xx is `BAD_REQUEST`. Only then is the error text read.
- A missing provider package (`ImportError`) is an `AUTH_OR_CONFIG` error.
- Exponential backoff with jitter (`invoke_with_provider_retry`). The analyst research loop and the final answer both use it.
- Structured output retry with corrective messages
- Graceful fallbacks in `BaseAgent._fallback_on_resilience_error()`. **Any classified error makes the agent return a `FAILED` finding instead of crashing the run.**

### 4.6 API Key Pools

Each provider can have several API keys: `GROQ_API_KEY`, `GROQ_API_KEY_2`, `GROQ_API_KEY_3`, and so on. The same works for `OPENROUTER_API_KEY` and `EXA_API_KEY`.

- Each agent has a `key_slot` in `config/agents.yaml`. It tries that key first, then the next ones.
- LLM side: `get_chat_model(llm_params, key_slot)` builds one model per key in a `KeyFailoverChain`. It moves to the next key on 401, 402, 403, or 429. When all keys fail, it raises the rate-limit error, so `invoke_with_provider_retry` waits and tries again.
- Exa side: `BaseAgent.run` sets the `current_key_slot` ContextVar. `web_search` reads it.

**One key per provider still works.** Extra keys only spread the rate limits.

---

## 5. Dependency Structure

### Internal Dependencies (src/ → src/)

```
src/agents/base.py     → config.models, config.settings, src.memory.blackboard,
                          src.orchestrator.state, src.tools, src.utils.*
src/agents/analyst.py  → src.agents.base, src.memory.blackboard,
                          src.orchestrator.events, src.orchestrator.state,
                          src.utils.llm, src.utils.logger
src/orchestrator/graph.py → config.models, config.settings, src.agents,
                            src.orchestrator.events, src.orchestrator.router,
                            src.orchestrator.state, src.utils.logger
src/memory/blackboard.py → src.orchestrator.state
src/runs/service.py    → src.orchestrator.events, src.orchestrator.state,
                          src.runs.store, src.utils.logger
api/routes/*           → api.dependencies, api.schemas, src.orchestrator.state,
                          src.runs.service, src.runs.store
```

### External Dependencies (pyproject.toml)

| Package | Purpose | Used By |
|---------|---------|---------|
| `langchain` | Core LLM framework | src/utils/llm.py, src/agents/base.py |
| `langchain-core` | Base classes (BaseChatModel, BaseTool) | src/agents/base.py, src/tools/base.py |
| `langgraph` | StateGraph workflow engine | src/orchestrator/graph.py, src/runs/service.py |
| `langchain-groq` | Groq LLM provider | src/utils/llm.py (via init_chat_model) |
| `langchain-openrouter` | OpenRouter LLM provider | src/utils/llm.py (via init_chat_model) |
| `langchain-qdrant` | Qdrant vector store integration | src/memory/long_term.py |
| `qdrant-client` | Qdrant client | src/memory/long_term.py |
| `langchain-huggingface` | HuggingFace embeddings | src/memory/long_term.py |
| `sentence-transformers` | Embedding model | src/memory/long_term.py |
| `langchain-text-splitters` | Document chunking | src/memory/ingest.py |
| `pymupdf` | PDF parsing | src/memory/ingest.py |
| `python-docx` | Word document parsing | src/memory/ingest.py |
| `exa-py` | Public web search | src/tools/web_search.py |
| `fastapi` | HTTP API framework | api/app.py, api/routes/*.py |
| `uvicorn` | ASGI server | api/app.py (entry point) |
| `pydantic-settings` | .env configuration | config/settings.py |
| `python-dotenv` | .env file loading | config/settings.py |
| `pyyaml` | YAML config parsing | config/settings.py |

### Dev Dependencies

| Package | Purpose |
|---------|---------|
| `pytest` | Test runner |
| `httpx` | HTTP client for API tests |

---

### Dependency notes

- `langchain-openrouter` is needed because the Technical, Risk, Validator and Reporter agents use an OpenRouter model. Without it, those agents fail with an `AUTH_OR_CONFIG` error.
- `sentence-transformers` runs the embedding model locally. It pulls in `torch`, which is the largest install. The Dockerfile installs the CPU-only build of torch first to keep the image small.

---

## 6. External Integrations

| System | Integration Type | File | Purpose |
|--------|-----------------|------|---------|
| **Groq API** | LLM provider (default) | `src/utils/llm.py` | Chat model for all agents |
| **OpenRouter** | LLM provider for four agents | `src/utils/llm.py` | The model of the Technical, Risk, Validator and Reporter agents (`nvidia/nemotron-3.5-super-vl:free`, set in `config/agents.yaml`) |
| **Exa API** | Public web search | `src/tools/web_search.py` | Current facts, competitor prices, regulations |
| **Qdrant** | Vector database (local or remote) | `src/memory/long_term.py` | RAG over NileCart company documents |
| **SQLite** | Run history persistence | `src/runs/store.py` | Store runs, events, results |
| **React Dashboard** | Frontend UI | `frontend/` | Visualize runs, agent activity, reports |
| **Hugging Face Spaces** | Hosting (Docker) | `Dockerfile`, `.github/workflows/deploy-space.yml` | Runs the API and dashboard in one container on port 7860 |

---

## 7. Agent Orchestration Architecture

### Workflow Graph (from `config/tasks.yaml`)

```
START → Supervisor
Supervisor → [technical, financial, competitor]   (Stage 1 — parallel)
Stage 1 → risk                                      (Stage 2)
risk → validator                                    (Stage 3 — review agent alone)
validator → Router
  ├─ revision requested AND revision_count ≤ max_revisions (2)
  │      → rerun earliest stage containing requested agent
  └─ approved OR max_revisions reached
     → reporter                                     (Stage 4)
reporter → END
```

### Orchestration Responsibilities

| Concern | Implementation | File |
|---------|---------------|------|
| Node wiring | `StateGraph.add_edge()` / `add_conditional_edges()` | `src/orchestrator/graph.py` |
| Stage parallelism | Fully connected between stages | `src/orchestrator/graph.py` |
| Revision loop | Conditional edge via `route_after_review()` | `src/orchestrator/router.py` |
| Max revisions | `workflow.review.max_revisions` (default: 2) | `config/tasks.yaml` |
| Review agent constraint | Alone in its stage (validated by `config/models.py`) | `config/models.py` |
| Event emission | `publish_node_events()` decorator | `src/orchestrator/events.py` |
| Node timing/logging | `trace_node()` decorator | `src/utils/logger.py` |

---

## 8. State Management

### FeasibilityState (TypedDict)

Defined in `src/orchestrator/state.py`:

```python
class FeasibilityState(TypedDict, total=False):
    idea: BusinessIdea                    # Input: user's business idea
    plan: TaskPlan                        # Supervisor's briefs per agent
    findings: Annotated[dict[str, AgentFinding], 
                        lambda old, new: {**old, **new}]  # Merged findings
    validation: ValidationResult          # Validator's verdict
    revision_count: int                   # Revision loop counter
    report: FinalReport                   # Final report markdown
```

### State Characteristics

| Characteristic | Implementation |
|---------------|----------------|
| **Single source of truth** | `FeasibilityState` passed node-to-node by LangGraph |
| **Immutable updates** | Agents return state-update dicts; LangGraph merges via reducers |
| **Findings reducer** | `lambda old, new: {**old, **new}` — parallel agents merge without overwrite |
| **Revision counter** | Incremented in blackboard when validator requests revisions |
| **Checkpointing** | `InMemorySaver` (`src/memory/short_term.py`) for LangGraph persistence |
| **Event sourcing** | All `RunEvent`s saved to SQLite via `src/runs/store.py` |

### Blackboard Writers

| Output Model | State Key | Writer Function |
|-------------|-----------|-----------------|
| `TaskPlan` | `plan` | `_write_plan()` |
| `AgentFinding` | `findings` | `_write_finding()` |
| `ValidationResult` | `validation` + `revision_count` | `_write_validation()` |
| `FinalReport` | `report` | `_write_report()` |

---

## 9. Data Flow

### End-to-End Data Flow

```mermaid
flowchart LR
    User[User Idea] -->|POST /analyses| API[FastAPI API]
    API -->|RunService.run_and_wait| RS[Run Service]
    RS -->|graph.stream()| LG[LangGraph StateGraph]
    
    LG -->|START →| SUP[Supervisor]
    SUP -->|TaskPlan (briefs)| BB[Blackboard]
    BB -->|state["plan"]| LG
    
    LG -->|parallel| T1[Technical]
    LG -->|parallel| T2[Financial]
    LG -->|parallel| T3[Competitor]
    
    T1 -->|Tool Calls| TD[search_company_docs]
    T2 -->|Tool Calls| TD
    T3 -->|Tool Calls| TD
    T1 -->|Tool Calls| WD[web_search]
    T2 -->|Tool Calls| WD
    T3 -->|Tool Calls| WD
    
    TD -->|Qdrant RAG| QD[(Qdrant)]
    WD -->|Exa API| EX[(Exa)]
    
    T1 -->|AgentFinding| BB
    T2 -->|AgentFinding| BB
    T3 -->|AgentFinding| BB
    BB -->|state["findings"]| LG
    
    LG -->|Stage 2| RISK[Risk]
    RISK -->|read findings| BB
    RISK -->|RiskFinding| BB
    BB -->|state["findings"]| LG
    
    LG -->|Stage 3| VAL[Validator]
    VAL -->|read all findings| BB
    VAL -->|ValidationResult| BB
    BB -->|state["validation"]| LG
    
    VAL -->|Revision Requested?| Router{Router}
    Router -->|"Yes: earliest stage with a flagged agent"| T1
    Router -->|"Yes: earliest stage with a flagged agent"| T2
    Router -->|"Yes: earliest stage with a flagged agent"| T3
    Router -->|"Yes: earliest stage with a flagged agent"| RISK
    Router -->|No| REP[Reporter]
    
    REP -->|read findings + validation| BB
    REP -->|FinalReport| BB
    BB -->|state["report"]| LG
    
    LG -->|END| RS
    RS -->|Save to SQLite| SQ[(.runs/runs.sqlite)]
    RS -->|Return| API
    API -->|AnalysisResponse| User
```

### Data Transformations at Each Stage

| Stage | Input | Transformation | Output |
|-------|-------|---------------|--------|
| **Entry** | Raw JSON idea | `BusinessIdea` validation (min 10, max 4000 chars) | `BusinessIdea` |
| **Supervisor** | `BusinessIdea` + task descriptions | LLM generates briefs per agent | `TaskPlan` |
| **Analysts** | `BusinessIdea` + brief + other findings + tool results | LLM tool research (≤5 rounds) → structured output → `_finalize()` | `AgentFinding` (or subclass). Financial numbers come from `compute_financials`. |
| **Risk** | All Stage 1 findings | Risk register. The LLM gives likelihood and impact; code computes severity (`severity_of`). | `RiskFinding` |
| **Validator** | All findings | Evidence/contradiction/assumption checks | `ValidationResult` |
| **Router** | `ValidationResult` + `revision_count` | Decide revise vs. continue | Agent names or `next_stage` |
| **Reporter** | All findings + validation | LLM writes the Markdown (`ReportDraft`). Code adds the overall score and a "## Key numbers" section. | `FinalReport` (`markdown`, `overall_score`, `component_scores`) |
| **Persistence** | Final state | JSON serialization | SQLite row |