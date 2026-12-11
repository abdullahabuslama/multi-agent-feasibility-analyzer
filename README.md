# Business Feasibility & Impact Analysis — Multi-Agent System

A team of AI agents that checks whether a new **e-commerce business idea** is
worth doing, before the company spends time and money on it.

You give it an idea, for example:

> "Add an AI chat assistant that answers *Where is my order?* questions in Egyptian Arabic."

The agents split the work. One looks at the technology, one at the money,
one at the competitors, one at the risks. A critic checks their work, and a
writer turns it into a report with a clear recommendation.

**The system supports human decisions. It does not replace them.** Every
conclusion must show its evidence and its assumptions, so people can check it.

This is a training project. The full proposal is in
[docs/Business_Feasibility_Impact_Analysis_Proposal_v2.pdf](docs/Business_Feasibility_Impact_Analysis_Proposal_v2.pdf).

---

## Project status

**All seven agents are built, and the whole workflow runs from start to end.**

| Part | Status |
|---|---|
| Configuration, shared state, blackboard | ✅ Ready |
| Supervisor agent (writes a brief for each agent) | ✅ Ready |
| Workflow graph with a revision loop | ✅ Ready |
| RAG layer: company knowledge base in Qdrant + search tool | ✅ Ready |
| HTTP API | ✅ Ready |
| Live dashboard (`frontend/`) | ✅ Ready: start runs, watch every agent live, reopen past runs |
| Technical, Financial, Competitor, Risk agents | ✅ Run the shared analyst loop (tools + finding) |
| Validator agent (checks findings, sends work back) | ✅ Ready |
| Reporter agent (report + weighted overall score) | ✅ Ready |
| Web search tool (Exa) | ✅ Ready |
| Financial calculator tool (payback, ROI, TCO) | ✅ Ready |
| API key pools (several keys per provider) | ✅ Ready |
| Deploy to Render (Docker, free plan) | ✅ Ready |

The four analysts share one work loop (`src/agents/analyst.py`): read the
idea, the supervisor's brief, the other agents' findings and the reviewer's
feedback, call tools in up to 5 rounds, then return a finding with evidence.

---

## How it works

```mermaid
flowchart LR
    idea([Business idea]) --> supervisor
    supervisor --> technical & financial & competitor
    technical & financial & competitor --> risk
    risk --> validator
    validator -. "needs revision (earliest stage with a flagged agent)" .-> technical & financial & competitor & risk
    validator -- approved --> reporter
    reporter --> report([Feasibility report])
```

1. **Supervisor** reads the idea and writes a short brief for each agent.
2. **Technical**, **Financial**, and **Competitor** agents work at the same time.
3. **Risk** agent uses their findings to build a risk register.
4. **Validator** checks the evidence, numbers, and assumptions. It can send
   work back to specific agents. The workflow then re-runs the **earliest
   stage that has a flagged agent**, and the later stages follow. This
   happens at most `max_revisions` times (1).
5. **Reporter** writes the final report. Code adds the weighted overall
   score (0-10) and a "Key numbers" section, so these numbers never pass
   through the LLM.

### The agents

| Agent | Job | File |
|---|---|---|
| Supervisor | Understands the idea and briefs every agent | `src/agents/supervisor.py` |
| Technical | Can we build it with our systems, data, and APIs? | `src/agents/technical.py` |
| Financial | Cost, savings, ROI, payback period, total cost of ownership | `src/agents/financial.py` |
| Competitor | Who already offers this, at what price, how we can stand out | `src/agents/competitor.py` |
| Risk | Risks scored by probability × impact, with mitigations | `src/agents/risk.py` |
| Validator | Checks evidence, contradictions, calculations, assumptions | `src/agents/validator.py` |
| Reporter | Final report with a transparent recommendation | `src/agents/reporter.py` |

Each agent's full list of responsibilities is in the docstring at the top of
its file.

### Four ideas that shape the code

1. **Agents decide, tools act.** A tool does one action (for example, search
   company documents). An agent decides when to use which tool.
2. **RAG is a tool, not an agent.** Company knowledge is reached through the
   `search_company_docs` tool. Any agent can use it. Public web facts come
   from the `web_search` tool. Why it uses Exa is explained in
   [docs/research/web_search_selection.md](docs/research/web_search_selection.md).
3. **The blackboard.** Think of a whiteboard in a meeting room. Each agent
   pins its result on it, and the others can read it. Agents never write
   the shared state directly. They return a result, and
   `src/memory/blackboard.py` pins it in the right place.
4. **Configuration is data.** Agents are declared in `config/agents.yaml`. The
   order of the work is declared in `config/tasks.yaml`. The graph is built
   from these files, so changing the flow does not mean changing code.

---

## Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.11+ |
| Agents and workflow | LangChain + LangGraph |
| LLM | Groq (default model `openai/gpt-oss-120b`). The Technical, Risk, Validator and Reporter agents use OpenRouter (`nvidia/nemotron-3.5-super-vl:free`), because their requests are too big for Groq's free tier. You can switch them in `.env` and `config/agents.yaml`. |
| Vector store | Qdrant in local mode: a folder on disk, no Docker needed |
| Embeddings | `all-MiniLM-L6-v2` run locally with FastEmbed (ONNX, no PyTorch) |
| Document parsing | Markdown/text, PDF (PyMuPDF), Word (python-docx) |
| API | FastAPI + Uvicorn; live events as Server-Sent Events |
| Run history | SQLite file (`.runs/runs.sqlite`), no server needed |
| Dashboard | React + TypeScript + Vite, React Flow for the graph, Tailwind |
| Tests | pytest, Vitest (dashboard) |
| Deploy | Docker image on Render (`render.yaml`) |

---

## Project structure

```
.
├── .env.example              # Template for your local settings and API keys
├── pyproject.toml            # Dependencies and tool settings
├── Dockerfile                # One image: API + built dashboard
├── render.yaml               # Render Blueprint: the free web service
├── config/
│   ├── agents.yaml           # Every agent: role, goal, prompt, tools, LLM settings
│   ├── tasks.yaml            # Workflow stages, revision limit, scoring weights, tasks
│   ├── models.py             # Typed shape of the two YAML files, checked at load
│   └── settings.py           # Reads .env and the YAML files; API key names per provider
├── data/
│   └── knowledge_base/       # Synthetic company documents used by RAG
├── docs/                     # Developer docs and the project proposal (PDF)
│   └── project/              # Presentation, full documentation, infographic
├── src/
│   ├── agents/
│   │   ├── base.py           # BaseAgent contract + build_agent factory
│   │   ├── analyst.py        # Shared work loop of the four analysts
│   │   ├── request.py        # How agents write their request to the LLM
│   │   ├── supervisor.py     # Orchestrator: briefs the other agents
│   │   └── technical.py, financial.py, competitor.py,
│   │       risk.py, validator.py, reporter.py
│   ├── tools/
│   │   ├── base.py           # Tool registry and @register_tool
│   │   ├── db_tool.py        # search_company_docs (RAG search)
│   │   ├── web_search.py     # web_search (Exa web search)
│   │   ├── financial_calculator.py  # calculate_financials: payback, ROI, TCO
│   │   └── code_runner.py    # Empty placeholder: not decided yet
│   ├── orchestrator/
│   │   ├── state.py          # Shared state and data models
│   │   ├── graph.py          # Builds the LangGraph workflow from tasks.yaml
│   │   ├── router.py         # Revise or move on after the validator
│   │   ├── scoring.py        # Weighted overall score (0-10)
│   │   └── events.py         # Live events agents emit for the dashboard
│   ├── runs/
│   │   ├── service.py        # The one place that runs the graph
│   │   └── store.py          # Saves runs and their events in SQLite
│   ├── memory/
│   │   ├── blackboard.py     # The only writer of agent results into the state
│   │   ├── long_term.py      # Qdrant vector store
│   │   ├── ingest.py         # Load, chunk, and store company documents
│   │   └── short_term.py     # Saves run state while the app runs
│   ├── prompts/
│   │   ├── supervisor.md
│   │   └── system_messages/  # One system prompt per agent
│   └── utils/
│       ├── logger.py         # Logs and per-agent timing
│       ├── guardrails.py     # Checks what agents return
│       ├── errors.py         # Sorts errors (rate limit, auth, ...) and retry rules
│       ├── key_pool.py       # Which API key each agent tries first, and next
│       └── llm.py            # Creates chat models; structured output
├── api/
│   ├── app.py                # Puts the routers together; serves the dashboard
│   ├── routes/               # analyses.py, runs.py (incl. live SSE), workflow.py
│   ├── schemas.py            # Response models (the dashboard's types come from them)
│   ├── static.py             # Serves frontend/dist as a single-page app
│   └── dependencies.py       # Graph, run store, and run service for the endpoints
├── frontend/                 # The live dashboard (see "6. Open the dashboard")
│   └── src/
│       ├── api/              # client.ts + schema.d.ts (generated from the API)
│       ├── run/              # deriveRunView.ts: events -> what each view shows
│       ├── components/       # Graph, timeline, agent panel, live log, report
│       └── pages/            # Home (new run + history) and the run view
└── tests/
    ├── conftest.py           # Fake LLM, in-memory Qdrant, fake API keys
    ├── test_agents/
    ├── test_tools/
    └── test_workflow.py      # Full workflow and API tests
```

---

## Getting started

### 1. Install

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -e ".[dev]"
```

### 2. Configure

```bash
cp .env.example .env
```

Open `.env` and set `GROQ_API_KEY`. You can create a free key at
<https://console.groq.com/keys>.

Set `OPENROUTER_API_KEY` for the Technical, Risk, Validator and Reporter agents. You can create a free key
at <https://openrouter.ai/keys>. Without it, those agents return a
failed finding and the rest of the run goes on.

Then set `EXA_API_KEY` for the `web_search` tool. You can create a free key
at <https://dashboard.exa.ai>. Without it, everything else works, but a web
search fails with a message that asks for the key.

**One key per provider is enough.** To spread the rate limits, see
[Key pools](#key-pools).

### 3. Load the company knowledge base

```bash
python -m src.memory.ingest --rebuild
```

The first run downloads the embedding model (about 90 MB). The documents
are saved in the `.qdrant/` folder.

> **Local mode allows only one program at a time to open `.qdrant/`.**
> Stop the API before you run the ingest command again.

### 4. Run the API

```bash
uvicorn api.app:app --reload
```

Open <http://127.0.0.1:8000/docs> to try it in the browser, or:

```bash
curl -X POST http://127.0.0.1:8000/analyses \
  -H "Content-Type: application/json" \
  -d '{"idea": "Add an AI chat assistant that answers Where is my order questions.", "context": "Pilot budget around EGP 1.5 million."}'
```

The answer contains the supervisor's `plan`, every agent's `findings`, the
`validation` result, and the `report`.

Every analysis, from here or from the dashboard, is saved in
`.runs/runs.sqlite` with all its live events, so you can reopen it later.

### 5. Run the tests

```bash
pytest
cd frontend && npm test
```

The 134 Python tests use a fake LLM, an in-memory Qdrant, a temporary run
history, and one fake key per provider, so they need no API key and no
internet. See [docs/testing.md](docs/testing.md).

### 6. Open the dashboard

The dashboard starts analyses and shows them live: which agent is working,
what it is searching for, who is waiting for whom, and the final report.

**Every day** (two terminals):

```bash
uvicorn api.app:app --reload          # terminal 1, port 8000
cd frontend && npm install && npm run dev   # terminal 2, opens on port 5173
```

Open <http://127.0.0.1:5173>. Vite sends `/api` calls to port 8000.

**One server only:** run `npm run build` in `frontend/` once. Then
`uvicorn api.app:app` also serves the dashboard at <http://127.0.0.1:8000/>.

**After changing an API response model**, keep the API running and run
`npm run gen:api` in `frontend/`. It regenerates `src/api/schema.d.ts`, so
the TypeScript types match the Python models.

| Screen | What you see |
|---|---|
| Home | New analysis form, and every past run with its status |
| Run → Graph | The workflow from `tasks.yaml`. Each card shows the status, what the agent is doing now, time, and tool calls. Amber edges point at who an agent waits for. |
| Run → Timeline | One row per agent. Solid bars are running, striped bars are waiting, dots are tool calls. |
| Run → Report | The final report |
| Agent panel | Click an agent: its live activity (each LLM call, search, and result), its brief, and its output with evidence links |
| Live log | Every event, filterable by agent |

> **Groq's free tier allows 8,000 tokens per minute per key.** Three analysts
> work in parallel, so one key often hits "429 rate limit". The agents then
> wait and retry. Extra keys ([Key pools](#key-pools)) fix it; so do a paid
> Groq tier or another provider in `.env`.

---

## Configuration

### `.env`

| Variable | What it does |
|---|---|
| `LLM_PROVIDER`, `LLM_MODEL` | Which chat model all agents use. Any provider supported by LangChain `init_chat_model` works; install its package too. |
| `GROQ_API_KEY` | Key 1 for Groq. Other providers use their own key variable. |
| `OPENROUTER_API_KEY` | Key 1 for OpenRouter, used by the Technical, Risk, Validator and Reporter agents. |
| `EXA_API_KEY` | Key 1 for Exa, used by the `web_search` tool. |
| `GROQ_API_KEY_2`, `_3`, ... | Optional extra keys. The same `_2`, `_3` names work for `OPENROUTER_API_KEY` and `EXA_API_KEY`. See [Key pools](#key-pools). |
| `EMBEDDING_MODEL` | Embedding model for the knowledge base (any model FastEmbed supports). |
| `QDRANT_URL` | Empty = local mode. Set it to use a Qdrant server. |
| `QDRANT_PATH` | Folder for local mode. |
| `QDRANT_COLLECTION` | Collection name for the company documents. |
| `KNOWLEDGE_BASE_DIR` | Folder that the ingest command reads. |
| `RUNS_DB_PATH` | SQLite file for the run history. A file, not a server. |
| `MAX_CONCURRENT_RUNS` | How many analyses may run at once (default `1`). A new run above the limit gets HTTP 429. |
| `LOG_LEVEL` | `INFO` shows when each agent starts and how long it took. |

Both YAML files are loaded into typed models (`config/models.py`). A
misspelled key, an unknown agent name, or a broken workflow stops the app at
start-up with a clear message, not in the middle of a run.

### `config/agents.yaml`

One entry per agent: `class_path`, `role`, `goal`, `backstory`,
`prompt_file`, `tools`, `key_slot` (which API key it tries first), and
optional `llm` settings (`temperature`, or a different `model` / `provider`
for this agent only).

### `config/tasks.yaml`

- `workflow.stages`: the order of the work. Agents in the same stage run in
  parallel.
- `workflow.review`: which agent can send work back, and `max_revisions`.
- `scoring.weights`: how much each analyst's score counts in the overall
  score (technical 0.30, financial 0.25, risk 0.15, competitor 0.10). Only
  finished analysts with a score count, and their weights are scaled to add
  up to 1.
- `tasks`: what each agent is asked to do and what it should return. The
  supervisor reads these when it writes the briefs.

---

## Key pools

Each provider can have several API keys. Key 1 is the plain name
(`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `EXA_API_KEY`). Extra keys add `_2`,
`_3`, and so on (`GROQ_API_KEY_2`, `GROQ_API_KEY_3`).

Think of checkout lanes in a shop. Every agent has its own lane. When its
lane is blocked, it moves to the next free one.

- Each agent has a `key_slot` in `config/agents.yaml`: supervisor 0,
  technical 0, financial 1, competitor 2, risk 0, validator 1, reporter 2.
  Slot 0 is key 1, slot 1 is key 2, and so on.
- An agent tries its own key first, then the next ones. With fewer keys
  than slots, the slots wrap round.
- The LLM moves to the next key on 401, 402, 403, or 429. When every key
  fails, the agent waits and tries all keys again.
- `web_search` uses the same slot as the agent that calls it.
- The scan stops at the first missing number. With `_2` and `_4` but no
  `_3`, the `_4` key is not used.

**One key per provider still works.** Extra keys only spread the rate
limits, so the three parallel analysts do not share one key.

**Fallback models.** Providers count daily limits per model, so after all
keys of the main model, an agent tries other models:

- Groq agents (supervisor, financial, competitor) fall back to
  `LLM_FALLBACK_MODELS` (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`).
- Risk, validator and reporter start on OpenRouter and fall back to Groq's
  three models (`fallback_models` in `config/agents.yaml`). Groq's free tier
  allows 8,000 tokens per request, answer budget included, so those fallbacks
  get a smaller `max_tokens` (`fallback_overrides`), and the findings these
  agents read are shortened (`serialize_finding` in `src/utils/post_processing.py`).
- When every option fails, the error says how many were tried and gives the
  shortest wait among them.

Code: `src/utils/key_pool.py`, `PROVIDER_KEY_ENV` and `api_keys()` in
`config/settings.py`, `get_chat_model` in `src/utils/llm.py`.

---

## Deploy (Render, free)

The `Dockerfile` builds one image with the API and the built dashboard. It
builds the knowledge base into the image and runs one Uvicorn worker on the
port the host gives in `PORT`. **The app needs about 150 to 300 MB of
memory**, so it fits Render's free plan (512 MB). Embeddings use FastEmbed
(ONNX), not PyTorch, which keeps it small.

`render.yaml` is a Render Blueprint: it describes the service, so you only
connect the repository and type in the keys.

1. **Sign up** at <https://render.com> with your GitHub account.
2. **New → Blueprint**, then pick this repository. Render reads `render.yaml`.
3. **Type in the keys** it asks for: `GROQ_API_KEY`, `OPENROUTER_API_KEY`,
   `EXA_API_KEY`, and the `_2`, `_3` extras (leave an extra empty if you do
   not have it).
4. **Apply.** Render builds the image and gives you a URL like
   `https://feasibility-analyzer.onrender.com`. Every push to `main`
   redeploys.

Test the image on your own machine first:

```bash
docker build -t feasibility . && docker run -p 7860:7860 --env-file .env feasibility
```

Then open <http://127.0.0.1:7860>.

**Known limits of the free plan**

- **It sleeps after 15 minutes** without visitors. The next visit wakes it
  up, which takes about a minute.
- **The run history resets** on every restart or redeploy. The SQLite file
  lives inside the container. A paid disk and `RUNS_DB_PATH` on it keep it.
- **A sleeping service stops a running analysis.** Keep the run page open
  until the report appears.
- `MAX_CONCURRENT_RUNS` (default 1) stops visitors from starting many runs
  that share your keys.

---

## Differences from the proposal

The proposal is in
[docs/Business_Feasibility_Impact_Analysis_Proposal_v2.pdf](docs/Business_Feasibility_Impact_Analysis_Proposal_v2.pdf).
**Some parts were left out, and some tools were changed on purpose.**

| Topic | Proposal | This project |
|---|---|---|
| Scenario analysis | Test how budget, adoption, or cost changes affect the result | Not built |
| Human review | Human-in-the-loop review of the report | Not built. People read the report; the validator is the only review step inside the workflow. |
| Browser automation | Playwright for the Competitor agent | Not used. `web_search` (Exa) covers public web facts. |
| Code runner tool | Not in the proposal (from the agreed project structure) | `src/tools/code_runner.py` is an empty placeholder |
| Dashboard | Streamlit | React + TypeScript (`frontend/`) |
| Vector store | Chroma | Qdrant (local mode) |
| LLM | Open-source local model via Ollama | Groq and OpenRouter (hosted, free tiers) |
| Overall score weights | 30% technical, 25% financial, 20% operational/impact, 15% risk, 10% competitive | No operational agent, so its 20% is left out. The other four weights are scaled to add up to 1. |

---

## Documentation

| Doc | What it covers |
|---|---|
| [docs/onboarding.md](docs/onboarding.md) | Setup, everyday commands, troubleshooting |
| [docs/architecture.md](docs/architecture.md) | Components, patterns, state, dependencies |
| [docs/flow.md](docs/flow.md) | Step by step: from the request to the report |
| [docs/sequence-diagrams.md](docs/sequence-diagrams.md) | Sequence diagrams of a run and of key failover |
| [docs/agents.md](docs/agents.md) | Every agent: role, output, tools, key slot |
| [docs/building_an_agent.md](docs/building_an_agent.md) | How to work on one agent |
| [docs/extension-guide.md](docs/extension-guide.md) | Add an agent, a provider key, or a scoring weight |
| [docs/financial-calculation-methodology.md](docs/financial-calculation-methodology.md) | Payback, ROI, and TCO formulas |
| [docs/testing.md](docs/testing.md) | How the tests stay offline, and what they cover |
| [docs/research/web_search_selection.md](docs/research/web_search_selection.md) | Why web search uses Exa |
| [docs/project/project-documentation.pdf](docs/project/project-documentation.pdf) | Full project documentation (PDF) |
| [docs/project/feasibility-presentation.pptx](docs/project/feasibility-presentation.pptx) | Project presentation slides |
| [docs/project/project-infographic.png](docs/project/project-infographic.png) | One-page project overview |

---

## The company knowledge base

The agents analyse ideas for **NileCart**, a **fictional** Egyptian online
retailer. Its documents are in `data/knowledge_base/`:

| File | Content |
|---|---|
| `01_company_profile.md` | Size, business model, strategy |
| `02_products_and_services.md` | Categories, services, payment mix, support channels |
| `03_departments_and_processes.md` | Teams, order and support processes, project approval |
| `04_it_architecture.md` | Systems, data, capacity, technical debt |
| `05_api_and_integrations.md` | Internal APIs, partners, integration rules |
| `06_security_and_data_policy.md` | Data protection rules, AI usage policy, past incidents |
| `07_financial_assumptions.md` | Costs, hurdle rate, payback limit, business metrics |
| `08_past_projects_and_market_research.md` | Lessons from past projects, survey results |

To add documents, drop `.md`, `.txt`, `.pdf`, or `.docx` files in that folder
and run the ingest command again.

---

## How to build your agent

Each team member owns one agent file. **You should only need to change your
own agent file, your prompt file, and your tests.** If you need to change the
base (`base.py`, `graph.py`, `state.py`, `blackboard.py`), agree on it with
the team first, because every agent depends on it.

1. **Write the logic in `analyze()`** in your file in `src/agents/`. It gets
   the shared `state` and must return your output model.
   Analysts return an `AgentFinding`. An analyst that uses the shared loop
   overrides `_finalize(finding, messages)` instead, to check or complete
   the LLM's finding with code.

   ```python
   from src.agents.base import BaseAgent
   from src.memory import blackboard
   from src.orchestrator.state import AgentFinding, FeasibilityState, FindingStatus


   class TechnicalAgent(BaseAgent):
       def analyze(self, state: FeasibilityState) -> AgentFinding:
           idea = state["idea"]                           # the user's idea
           brief = blackboard.read_brief(state, self.name)  # the supervisor's brief
           # self.llm, self.tools, self.system_prompt, self.task are ready to use
           ...
           return AgentFinding(
               agent=self.name,
               status=FindingStatus.DONE,
               summary="...",
               score=7.0,
               assumptions=["..."],
               evidence=[...],
           )
   ```

2. **Read other agents' results** with `blackboard.read_findings(state)`.
   The risk agent needs this. The validator and reporter do too.
3. **Need more fields** (a cost table, a risk register)? Subclass
   `AgentFinding` in your file and add them. The API returns the extra fields.
4. **Improve your prompt** in `src/prompts/system_messages/<agent>.md`.
5. **Choose your tools** in your agent's `tools:` list in `config/agents.yaml`.
6. **Validator only:** put agent names in `revision_requests` to send their
   work back. The workflow re-runs them and checks again.
7. **Add tests** in `tests/test_agents/`. Use the `fake_llm` fixture, so tests
   need no API key.

### How to add a tool

```python
# src/tools/my_tool.py
from src.tools.base import register_tool

@register_tool
def my_tool(query: str) -> str:
    """Explain to the LLM what this tool does and when to use it."""
    ...
```

Then import the module in `src/tools/__init__.py`, and add `my_tool` to the
`tools:` list of the agents that need it.

---

## Open tasks

- **Not built yet:** scenario analysis, human-in-the-loop review, and the
  code runner tool. See [Differences from the proposal](#differences-from-the-proposal).
- **Run history on Render** resets on restart unless a paid disk is added.
  See [Deploy](#deploy-render-free).
- To work on an agent, start with
  [docs/building_an_agent.md](docs/building_an_agent.md).
