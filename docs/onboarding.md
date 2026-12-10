# Developer Onboarding Guide

Welcome to the **Multi-Agent Feasibility Analyzer** project. This guide will help you get up and running quickly, understand the architecture, and start contributing effectively.

---

## 1. Project Purpose

The **Multi-Agent Feasibility Analyzer** is a training project that evaluates whether a new e-commerce business idea is worth pursuing before the company spends time and money on it.

You give the system an idea—for example:

> "Add an AI chat assistant that answers *Where is my order?* questions in Egyptian Arabic."

The agents split the work:
- **Technical**: Can we build it with our systems, data, and APIs?
- **Financial**: Cost, savings, ROI, payback period, total cost of ownership
- **Competitor**: Who already offers this, at what price, how can we stand out
- **Risk**: Risks scored by probability × impact, with mitigations
- **Validator**: Checks evidence, contradictions, calculations, assumptions
- **Reporter**: Final report with a transparent recommendation

**Design principle:** The system supports human decisions; it does not replace them. Every conclusion must show its evidence and assumptions so people can check it.

The target company is **NileCart**, a fictional Egyptian online retailer. Its internal documents live in `data/knowledge_base/`.

---

## 2. Business Problem Solved

E-commerce companies constantly propose new features, products, and services. Without a structured feasibility analysis, teams risk:

- Building features that the technical stack cannot support
- Underestimating costs and overestimating ROI
- Entering markets dominated by entrenched competitors
- Overlooking regulatory, security, or privacy risks

This system automates a multi-disciplinary feasibility review using AI agents, producing an evidence-backed report with a clear recommendation (e.g., "Proceed with pilot," "Reject," or "Needs investigation").

---

## 3. Technology Stack

| Layer | Choice | Version |
|-------|--------|---------|
| Language | Python | 3.11+ |
| Agents & workflow | LangChain + LangGraph | langchain>=1.4, langgraph>=1.2 |
| LLM | Groq (default `openai/gpt-oss-120b`); OpenRouter for the Technical, Risk, Validator and Reporter agents (`nvidia/nemotron-3.5-super-vl:free`) | langchain-groq, langchain-openrouter |
| Vector store | Qdrant (local mode) | qdrant-client>=1.20 |
| Embeddings | Sentence Transformers `all-MiniLM-L6-v2` | langchain-huggingface |
| Document parsing | Markdown/text, PDF (PyMuPDF), Word (python-docx) | pymupdf, python-docx |
| Web search | Exa API | exa-py>=2.27 |
| API | FastAPI + Uvicorn | fastapi>=0.162, uvicorn>=0.54 |
| Configuration | Pydantic Settings + YAML | pydantic-settings, pyyaml |
| Run history | SQLite file | Python built-in sqlite3 |
| Dashboard | React + TypeScript + Vite, React Flow, Tailwind | npm |
| Tests | pytest | pytest>=9.1 |
| Deploy | Docker image on Hugging Face Spaces | `Dockerfile`, `.github/workflows/deploy-space.yml` |

---

## 4. Repository Structure

```
multi-agent-feasibility-analyzer/
├── .env.example                  # Template for local settings and API keys
├── pyproject.toml                # Dependencies and tool settings
├── Dockerfile                    # One image: API + built dashboard, port 7860
├── .github/workflows/
│   └── deploy-space.yml          # Pushes main to the Hugging Face Space
├── README.md                     # Project overview and getting started
├── config/
│   ├── agents.yaml               # Per-agent declaration (role, goal, prompt, tools, LLM overrides)
│   ├── tasks.yaml                # Workflow stages, revision limit, task per agent
│   ├── models.py                 # Typed Pydantic shapes for YAML config
│   └── settings.py               # Reads .env and YAML files
├── data/
│   └── knowledge_base/           # NileCart company documents (Markdown)
├── docs/
│   ├── architecture.md           # Detailed architecture
│   ├── onboarding.md             # This document
│   └── Business_Feasibility_Impact_Analysis_Proposal_v2.pdf  # The project proposal
├── frontend/                     # React + TypeScript + Vite dashboard
│   └── src/
│       ├── api/                  # API client + generated schema types
│       ├── run/                  # Event-to-view derivation
│       ├── components/           # Graph, timeline, agent panel, live log, report
│       └── pages/                # Home (new run + history) and run view
├── src/
│   ├── agents/
│   │   ├── base.py               # BaseAgent contract + build_agent factory
│   │   ├── analyst.py            # Shared work loop for four analysts
│   │   ├── request.py            # LLM request message builder
│   │   ├── supervisor.py         # Supervisor agent (TaskPlan)
│   │   ├── technical.py          # Technical agent (TechnicalFinding)
│   │   ├── financial.py          # Financial agent (FinancialFinding)
│   │   ├── competitor.py         # Competitor agent (CompetitorFinding)
│   │   ├── risk.py               # Risk agent (RiskFinding)
│   │   ├── validator.py          # Validator agent (ValidationResult)
│   │   └── reporter.py           # Reporter agent (FinalReport)
│   ├── tools/
│   │   ├── base.py               # Tool registry + @register_tool
│   │   ├── db_tool.py            # search_company_docs (RAG over Qdrant)
│   │   ├── web_search.py         # web_search (Exa public search)
│   │   ├── financial_calculator.py  # calculate_financials (payback, ROI, TCO)
│   │   └── code_runner.py        # Placeholder (not implemented)
│   ├── orchestrator/
│   │   ├── state.py              # FeasibilityState TypedDict + data models
│   │   ├── graph.py              # Builds LangGraph StateGraph from tasks.yaml
│   │   ├── router.py             # Revise-or-continue after validator
│   │   ├── events.py             # Live run events (EventKind, emit)
│   │   └── scoring.py            # Weighted overall score (0-10)
│   ├── runs/
│   │   ├── service.py            # Runs the graph (background + synchronous)
│   │   └── store.py              # SQLite persistence for runs and events
│   ├── memory/
│   │   ├── blackboard.py         # Single writer of agent results into state
│   │   ├── long_term.py          # Qdrant vector store (RAG layer)
│   │   ├── short_term.py         # In-memory LangGraph checkpointer
│   │   └── ingest.py             # Load, chunk, store company documents
│   ├── prompts/
│   │   ├── supervisor.md         # Supervisor system prompt
│   │   └── system_messages/      # One system prompt per agent
│   └── utils/
│       ├── llm.py                # Chat model creation + structured output with retries
│       ├── key_pool.py           # Which API key each agent tries first, and next
│       ├── guardrails.py         # Output type validation
│       ├── errors.py             # Error classification, retry, backoff
│       ├── logger.py             # Logging + node timing decorator
│       └── post_processing.py    # Evidence verification, deduplication
├── api/
│   ├── app.py                    # FastAPI application (main entry point)
│   ├── routes/
│   │   ├── analyses.py           # POST /analyses (synchronous)
│   │   ├── runs.py               # POST /api/runs, SSE event stream
│   │   └── workflow.py           # GET /api/workflow (config-driven graph view)
│   ├── schemas.py                # API response models
│   ├── dependencies.py           # FastAPI dependency injection
│   └── static.py                 # Serves frontend SPA
├── tests/
│   ├── conftest.py               # fake_llm, memory_store, run_store, fake_api_keys fixtures
│   ├── test_workflow.py          # Full graph + API integration tests
│   ├── test_config.py            # YAML config validation tests
│   ├── test_resilience.py        # Error classification / retry tests
│   ├── test_runs.py              # Run store and event persistence tests
│   ├── test_key_pool.py          # Reading NAME, NAME_2, ... keys; key slots
│   ├── test_llm.py               # Key failover chain; errors by HTTP status
│   ├── test_scoring.py           # Weighted overall score
│   ├── test_agents/              # Per-agent unit tests
│   └── test_tools/               # Per-tool unit tests
```

---

## 5. Installation Steps

### Prerequisites

- Python 3.11 or later
- Node.js and npm (for the frontend dashboard)
- Git

### Clone the Repository

```bash
git clone https://github.com/abdullahabuslama/multi-agent-feasibility-analyzer.git
cd multi-agent-feasibility-analyzer
```

---

## 6. Python Environment Setup

### 1. Create and Activate a Virtual Environment

```bash
# Windows
python -m venv .venv
.venv\Scripts\activate

# macOS / Linux
python -m venv .venv
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
pip install -e ".[dev]"
```

The `dev` extra installs `pytest` and `httpx` for testing.

### 3. Configure Environment Variables

Copy the example environment file and fill in your keys:

```bash
cp .env.example .env
```

Edit `.env` and set the following required variables:

| Variable | Required | Description |
|----------|----------|-------------|
| `GROQ_API_KEY` | Yes | Key 1 for Groq. Get a free key at https://console.groq.com/keys |
| `OPENROUTER_API_KEY` | Yes (for the Technical, Risk, Validator and Reporter agents) | Key 1 for OpenRouter. Get a free key at https://openrouter.ai/keys |
| `EXA_API_KEY` | Yes (for web search) | Key 1 for Exa. Get a free key at https://dashboard.exa.ai |
| `GROQ_API_KEY_2`, `GROQ_API_KEY_3`, ... | No | Extra Groq keys. The same `_2`, `_3` names work for `OPENROUTER_API_KEY` and `EXA_API_KEY`. |
| `LLM_PROVIDER` | No | Default: `groq` |
| `LLM_MODEL` | No | Default: `openai/gpt-oss-120b` |
| `QDRANT_URL` | No | Empty = local mode |
| `QDRANT_PATH` | No | Default: `.qdrant` |
| `RUNS_DB_PATH` | No | Default: `.runs/runs.sqlite` |
| `MAX_CONCURRENT_RUNS` | No | Default: `1`. More runs at once get HTTP 429. |
| `LOG_LEVEL` | No | Default: `INFO` |

> `.env` is git-ignored. Never commit your real API keys.

**One key per provider is enough.** Extra keys spread the rate limits. Each agent starts with the key of its `key_slot` in `config/agents.yaml` and moves to the next key when one is rate limited or refused. The scan stops at the first missing number: with `_2` and `_4` set but no `_3`, the `_4` key is not used.

### 4. Load the Company Knowledge Base

The RAG layer requires company documents to be ingested into Qdrant:

```bash
python -m src.memory.ingest --rebuild
```

The first run downloads the embedding model (~90 MB). Documents are stored in `.qdrant/`.

> **Important:** Local Qdrant mode allows only one process at a time. Stop the API before running ingest again.

---

## 7. Running the Application

### Option A: API + Dashboard (Recommended for Development)

**Terminal 1 — Start the API:**

```bash
uvicorn api.app:app --reload
```

The API runs on `http://127.0.0.1:8000`. Open `http://127.0.0.1:8000/docs` for the interactive Swagger UI.

**Terminal 2 — Start the Dashboard:**

```bash
cd frontend
npm install
npm run dev
```

The dashboard opens on `http://127.0.0.1:5173`. Vite proxies `/api` calls to port 8000.

### Option B: API Serves Dashboard (Production Build)

```bash
cd frontend
npm run build
cd ..
uvicorn api.app:app
```

The dashboard is served at `http://127.0.0.1:8000/`.

### Option C: Synchronous Analysis via `curl`

```bash
curl -X POST http://127.0.0.1:8000/analyses \
  -H "Content-Type: application/json" \
  -d '{"idea": "Add an AI chat assistant that answers Where is my order questions.", "context": "Pilot budget around EGP 1.5 million."}'
```

---

## 8. Running Tests

### Python Tests

```bash
pytest
```

Tests use a fake LLM, in-memory Qdrant, temporary SQLite files, and one fake key per provider—no API key or internet required. There are 134 tests. See [testing.md](testing.md).

### Frontend Tests

```bash
cd frontend
npm test
```

### Run All Tests

```bash
pytest && cd frontend && npm test
```

---

## 9. Agent Architecture Overview

### Orchestration Framework

**LangChain + LangGraph.** The workflow is a `StateGraph` built declaratively from `config/tasks.yaml`. Agents in the same stage run in parallel.

### Shared State (`FeasibilityState`)

Defined in `src/orchestrator/state.py`. The state is a `TypedDict` passed between graph nodes:

```python
class FeasibilityState(TypedDict, total=False):
    idea: BusinessIdea
    plan: TaskPlan
    findings: Annotated[dict[str, AgentFinding], lambda old, new: {**old, **new}]
    validation: ValidationResult
    revision_count: int
    report: FinalReport
```

### Blackboard Pattern

Agents **never write state keys directly**. They return an output model, and `src/memory/blackboard.py` pins it in the correct state location. This is the single writer of agent results.

### Agent Classes

| Agent | Base Class | Output Model | Stage |
|-------|-----------|-------------|-------|
| Supervisor | `BaseAgent` | `TaskPlan` | Entry |
| Technical | `AnalystAgent` | `TechnicalFinding` | Stage 1 (parallel) |
| Financial | `AnalystAgent` | `FinancialFinding` | Stage 1 (parallel) |
| Competitor | `AnalystAgent` | `CompetitorFinding` | Stage 1 (parallel) |
| Risk | `AnalystAgent` | `RiskFinding` | Stage 2 |
| Validator | `BaseAgent` | `ValidationResult` | Stage 3 (review, alone) |
| Reporter | `BaseAgent` | `FinalReport` | Stage 4 |

### Base Classes

- **`BaseAgent`** (`src/agents/base.py`): Abstract contract. Defines `analyze(state)` and `run(state)`. Provides lazy LLM init, guardrails, and blackboard posting. Includes `build_agent(name)` factory.
- **`AnalystAgent`** (`src/agents/analyst.py`): Shared work loop for Technical, Financial, Competitor, Risk. Runs LLM tool-research loop (max 5 rounds), then structured final answer.

### Workflow (from `config/tasks.yaml`)

```
START → Supervisor
Supervisor → [technical, financial, competitor]  (parallel)
Stage 1 → risk                                    (Stage 2)
risk → validator                                   (Stage 3, review agent alone)
validator → router (revise or continue)
  └─ revision requested AND count ≤ max_revisions (2) → rerun earliest requested stage
  └─ approved / max reached → reporter             (Stage 4)
reporter → END
```

---

## 10. Common Developer Workflow

### Adding a New Agent

1. **Create the agent class** in `src/agents/<name>.py`:
   - Extend `BaseAgent` or `AnalystAgent`
   - Set `output_type` to your Pydantic model
   - Implement `analyze(state)` returning your output model, or (for an `AnalystAgent`) override `_finalize(finding, messages)` to check or complete the LLM's finding

2. **Create the system prompt** in `src/prompts/system_messages/<name>.md`

3. **Declare in `config/agents.yaml`:**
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
     key_slot: 0   # which API key it tries first; parallel agents need different slots
     llm:
       temperature: 0.0
   ```

4. **Add to `config/tasks.yaml`:**
   - Add agent name to the appropriate stage in `workflow.stages`
   - Add `tasks:` entry with `description` and `expected_output`

5. **Add tests** in `tests/test_agents/test_<name>.py` using the `fake_llm` fixture

6. **No code registration needed**—`build_agent()` instantiates from config automatically

### Adding a New Tool

1. Create `src/tools/<tool>.py`:
   ```python
   from src.tools.base import register_tool

   @register_tool
   def my_tool(query: str) -> str:
       """Docstring explains to the LLM when to use this tool."""
       ...
   ```

2. Import the module in `src/tools/__init__.py`:
   ```python
   from src.tools import my_tool  # noqa: F401
   ```

3. Add `my_tool` to the `tools:` list of agents that need it in `config/agents.yaml`

### Modifying the Workflow

Edit `config/tasks.yaml` only—do not change graph code. The graph rebuilds automatically from YAML. The dashboard reads `/api/workflow` to draw the graph.

### Changing Shared Base Files

If you need to modify `base.py`, `graph.py`, `state.py`, or `blackboard.py`, agree with the team first—every agent depends on them.

---

## 11. Git Workflow

### Branches

| Branch | Purpose |
|--------|---------|
| `main` | Production-ready code. A push to `main` deploys to the Hugging Face Space. |
| `feature/<name>` or `feat/<name>` | One branch per feature or agent |

### Creating a Feature Branch

```bash
git checkout -b feature/your-feature-name
```

### Committing

```bash
git add .
git commit -m "feat: describe your change"
```

Use conventional commit prefixes: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`.

### Pushing and Pull Requests

```bash
git push origin feature/your-feature-name
```

Open a pull request on GitHub for review before merging into `main`.

---

## 12. Troubleshooting FAQ

| Problem | Cause | Solution |
|---------|-------|----------|
| `429 rate limit` from Groq | Free tier allows 8,000 tokens/minute per key; three analysts run in parallel | Add more keys (`GROQ_API_KEY_2`, `_3`), use a paid Groq tier, or switch provider in `.env` |
| `413` / request too large | One request is bigger than the per-minute limit | Not retried. Use a model or tier with a higher limit. |
| HTTP 429 from `POST /api/runs` | `MAX_CONCURRENT_RUNS` runs are already going | Wait for the run to finish, or raise `MAX_CONCURRENT_RUNS` |
| `The company knowledge base is empty` | Qdrant collection not built | Run `python -m src.memory.ingest --rebuild` |
| `Qdrant folder is locked` | Local mode allows only one process | Stop the API before running ingest again |
| `EXA_API_KEY is not set` | Web search tool missing API key | Add `EXA_API_KEY` to `.env` |
| `GROQ_API_KEY is not set` | LLM provider missing API key | Add `GROQ_API_KEY` to `.env` |
| `OPENROUTER_API_KEY is not set` | The Technical, Risk, Validator and Reporter agents use OpenRouter | Add `OPENROUTER_API_KEY` to `.env` |
| `Unknown tools [...]` | Tool name in `agents.yaml` not registered | Import the tool module in `src/tools/__init__.py` |
| `Agent appears in more than one workflow stage` | Duplicate agent name in `tasks.yaml` stages | Remove the duplicate; each agent belongs to one stage only |
| `The review agent must be alone in its stage` | Validator shares a stage with others | Move validator to its own stage in `tasks.yaml` |
| Frontend API types out of sync | API response models changed | Run `npm run gen:api` in `frontend/` to regenerate `schema.d.ts` |
| `port already in use` | Another process on 8000 or 5173 | Kill the process or use a different port (`--port 8001`) |
| Tests fail with network errors | Tests should not use network | Ensure `fake_llm` fixture is applied; check `conftest.py` |

### Getting Help

- Read `README.md` for project overview and getting started
- Read `docs/architecture.md` for detailed architecture
- Check `config/agents.yaml` and `config/tasks.yaml` for workflow configuration
- Look at existing agent implementations in `src/agents/` for patterns
- All configuration is validated at startup—misspelled keys fail fast with clear messages

---

*Last updated: December 2026*
*Repository: multi-agent-feasibility-analyzer*