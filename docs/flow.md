# Execution Flow Document

This document describes the complete execution flow of the Multi-Agent Feasibility Analyzer, from application startup until final result generation.

---

## 1. Startup Sequence

### Step 1: Uvicorn Loads the FastAPI Application

```
┌─────────────────────────────────────────────────────────────┐
│  STARTUP                                                    │
│  ─────────────────                                          │
│  uvicorn api.app:app --reload                               │
│         │                                                   │
│         ▼                                                   │
│  api/app.py: FastAPI() instantiated                         │
│  - Registers routers: analyses, runs, workflow              │
│  - Mounts SPA static files (if frontend/dist exists)        │
│         │                                                   │
│         ▼                                                   │
│  Server listening on http://127.0.0.1:8000                  │
└─────────────────────────────────────────────────────────────┘
```

**Key point:** No graph or agents are built at startup. Construction is **lazy** — deferred to the first request.

---

### Step 2: First HTTP Request Arrives

```
┌─────────────────────────────────────────────────────────────┐
│  REQUEST                                                    │
│  ───────────                                                │
│  POST /analyses                                             │
│  Body: {"idea": "...", "context": "..."}                    │
│         │                                                   │
│         ▼                                                   │
│  FastAPI dependency injection resolves:                     │
│  - get_run_store() → SQLite RunStore                        │
│  - get_graph() → build_graph()                              │
│         │                                                   │
│         ▼                                                   │
│  build_graph() reads config/tasks.yaml                      │
│  - For each agent: build_agent(name)                        │
│    - Loads agent config from agents.yaml                    │
│    - Dynamically imports agent class                        │
│    - Loads system prompt file                               │
│    - Resolves tools from registry                           │
│    - Instantiates agent                                     │
│  - Wires edges from YAML-declared stages                    │
│         │                                                   │
│         ▼                                                   │
│  RunService(graph, store) created                           │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. Initialization Process

### 2.1 Graph Construction

The graph is built once (cached via `lru_cache` in `dependencies.py`):

```
┌─────────────────────────────────────────────────────────────┐
│  GRAPH CONSTRUCTION                                         │
│  ──────────────────                                         │
│  1. Read config/tasks.yaml                                  │
│     - workflow.entry: supervisor                            │
│     - workflow.stages: [[technical, financial, competitor], │
│                        [risk], [validator], [reporter]]     │
│     - workflow.review: {agent: validator, max_revisions: 2} │
│         │                                                   │
│         ▼                                                   │
│  2. For each agent name:                                    │
│     build_agent(name)                                       │
│     ├── config = load_agents_config()[name]                 │
│     ├── import class from class_path                        │
│     ├── load prompt from src/prompts/<prompt_file>          │
│     ├── load task from tasks.yaml                           │
│     ├── resolve tools from TOOL_REGISTRY                    │
│     └── instantiate agent class                             │
│         │                                                   │
│         ▼                                                   │
│  3. Add nodes with wrappers:                                │
│     publish_node_events(name)(trace_node(name)(run))        │
│         │                                                   │
│         ▼                                                   │
│  4. Add edges between stages (fully connected)              │
│  5. Add conditional edge after review agent                 │
│         │                                                   │
│         ▼                                                   │
│  graph.compile(checkpointer=InMemorySaver())                │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 Run Store Initialization

```
┌─────────────────────────────────────────────────────────────┐
│  RUN STORE                                                  │
│  ─────────────                                              │
│  1. Open SQLite at RUNS_DB_PATH (.runs/runs.sqlite)         │

---

## 3. Agent Invocation Sequence

### 3.1 Execution Flow Diagram

```mermaid
sequenceDiagram
    participant User
    participant API as FastAPI API
    participant RS as RunService
    participant LG as LangGraph
    participant SUP as Supervisor
    participant BB as Blackboard
    participant TECH as Technical
    participant FIN as Financial
    participant COMP as Competitor
    participant RISK as Risk
    participant VAL as Validator
    participant Router as Router
    participant REP as Reporter
    participant SQ as SQLite

    User->>API: POST /analyses {idea, context}
    API->>RS: run_and_wait(idea)
    RS->>SQ: create_run(idea) → run_id
    RS->>LG: graph.stream({"idea": idea}, thread_id=run_id)
    
    LG->>SUP: START → supervisor
    SUP->>BB: TaskPlan (briefs per agent)
    BB->>LG: state["plan"] = TaskPlan
    
    LG->>TECH: Stage 1 (parallel)
    LG->>FIN: Stage 1 (parallel)
    LG->>COMP: Stage 1 (parallel)
    
    TECH->>TECH: tool research (≤5 rounds)
    TECH->>BB: TechnicalFinding
    FIN->>BB: AgentFinding
    COMP->>BB: CompetitorFinding
    BB->>LG: state["findings"] merged
    
    LG->>RISK: Stage 2
    RISK->>BB: read all findings
    RISK->>BB: RiskFinding
    BB->>LG: state["findings"] updated
    
    LG->>VAL: Stage 3 (review agent)
    VAL->>BB: read all findings
    VAL->>BB: ValidationResult + revision_count
    BB->>LG: state["validation"]
    
    LG->>Router: route_after_review()
    alt Revision requested & count ≤ max
        Router->>TECH: rerun earliest stage

### 3.2 Detailed Agent Invocation Steps

#### Step 3.2.1: Supervisor Node

```
┌─────────────────────────────────────────────────────────────┐
│  SUPERVISOR (Entry Agent)                                   │
│  ─────────────────────                                      │
│  Node wrapper chain:                                        │
│  publish_node_events("supervisor")                          │
│    └─ trace_node("supervisor")                              │
│        └─ BaseAgent.run(state)                              │
│            └─ SupervisorAgent.analyze(state)                │
│                 │                                           │
│                 ▼                                           │
│  1. Build request from idea + agent list                    │
│  2. structured_output(llm, TaskPlan).invoke(request)       │
│  3. Filter briefs to known agents only                      │
│  4. ensure_output() validates type                          │
│  5. blackboard.post(TaskPlan, state)                        │
│     → {"plan": TaskPlan}                                    │
│         │                                                   │
│         ▼                                                   │
│  LangGraph merges: state["plan"] = TaskPlan                 │
└─────────────────────────────────────────────────────────────┘
```
        Router->>FIN: rerun earliest stage
        Router->>COMP: rerun earliest stage

#### Step 3.2.2: Analyst Nodes (Technical, Financial, Competitor)

```
┌─────────────────────────────────────────────────────────────┐
│  ANALYST NODE (e.g., Technical)                             │
│  ─────────────────────                                      │
│  1. _research() - Tool research loop (≤5 rounds):           │
│     - LLM.bind_tools(tools)                                 │
│     - For each round:                                       │
│       a. LLM decides tool calls                             │
│       b. Execute tools (search_company_docs, web_search)    │
│       c. Feed results back to LLM                           │
│     - Stop when LLM stops asking for tools                  │
│         │                                                   │
│         ▼                                                   │
│  2. structured_output(llm, output_type).invoke()           │
│     - FINAL_ANSWER_REQUEST appended                         │
│     - Returns typed finding                                 │
│         │                                                   │
│         ▼                                                   │
│  3. model_copy(agent=self.name, status=DONE)               │
│  4. blackboard.post(finding, state)                         │
│     → {"findings": {agent_name: finding}}                   │
└─────────────────────────────────────────────────────────────┘
```

#### Step 3.2.3: Risk Node

```
┌─────────────────────────────────────────────────────────────┐
│  RISK NODE (Stage 2)                                        │
│  ───────────────────                                        │
│  1. blackboard.read_findings(state) - gets all Stage 1     │
│     findings (technical, financial, competitor)            │
│  2. Append serialized competitor finding to request         │
│  3. Same analyst loop: _research() → structured_output()   │
│  4. _finalize_finding():                                    │
│     - Deduplicate risk items                                │

#### Step 3.2.4: Validator Node

```
┌─────────────────────────────────────────────────────────────┐
│  VALIDATOR NODE (Stage 3 - Review Agent)                    │
│  ─────────────────────────                                  │
│  1. blackboard.read_findings(state) - all analyst findings │
│  2. blackboard.read_revision_count(state) - current count   │
│  3. structured_output(llm, ValidationResult).invoke()      │
│     - Checks: evidence, contradictions, calculations,      │
│       assumptions, completeness                            │
│     - Output: approved, issues, revision_requests          │
│  4. _finalize_validation():                                 │
│     - Enforce valid revision targets                        │
│     - Deterministic checks: missing findings, non-DONE,    │
│       empty evidence                                        │
│     - Increment revision_count if revision_requested       │
│  5. blackboard.post(ValidationResult, state)               │
│     → {"validation": result, "revision_count": n}           │
└─────────────────────────────────────────────────────────────┘
```

#### Step 3.2.5: Router Decision

```
┌─────────────────────────────────────────────────────────────┐
│  ROUTER (route_after_review)                                │
│  ─────────────────────                                      │
│  Input: state + stages_before_review + next_stage +         │
│         max_revisions                                       │
│                                                             │
│  Logic:                                                     │
│  1. needs_revision(state, max_revisions):                   │
│     - validation.revision_requests non-empty AND           │
│       revision_count ≤ max_revisions                        │
│         │                                                   │
│         ▼                                                   │
│  2. If needs_revision:                                      │
│     - Find earliest stage with requested agent              │

---

## 4. Decision Points

### Decision Point 1: Router After Validator

```
┌─────────────────────────────────────────────────────────────┐
│  DECISION: route_after_review()                             │
│  ─────────────────────────                                  │
│                                                             │
│  Condition: needs_revision(state, max_revisions)            │
│                                                             │
│  TRUE branch:                                               │
│  - validation.revision_requests ≠ ∅ AND                     │
│  - revision_count ≤ max_revisions                           │
│  → Rerun earliest stage containing any requested agent      │
│  → Loop back to validator after rerun                       │
│                                                             │
│  FALSE branch:                                              │

---

## 5. Output Generation

### 4.1 Final Output Structure

The `POST /analyses` endpoint returns `AnalysisResponse`:

```json
{
  "thread_id": "uuid-string",
  "plan": {
    "summary": "...",
    "briefs": [...]
  },
  "findings": {
    "technical": { ... },
    "financial": { ... },
    "competitor": { ... },
    "risk": { ... }
  },
  "validation": {
    "approved": true,
    "summary": "...",
    "issues": [],
    "revision_requests": []
  },
  "revision_count": 0,
  "report": {
    "markdown": "# Feasibility report\n\n..."
  }
}
```

### 4.2 SSE Event Stream (Background Runs)

For `POST /api/runs`, events are streamed via Server-Sent Events:

| Event Kind | Description |
|------------|-------------|
| `run_started` | Run began |
| `agent_started` | Agent node started |
| `llm_called` | LLM invoked (purpose: research/final_answer) |
| `tool_called` | Tool invoked (name, args) |
| `tool_returned` | Tool result (ok, preview, characters) |
| `agent_finished` | Agent node completed (output: state update) |
| `agent_failed` | Agent node failed (error message) |
| `run_finished` | Run completed successfully |
| `run_failed` | Run failed with error |

### 4.3 Dashboard Consumption

The React dashboard consumes SSE events to display:

- **Graph view:** Agent status cards with live activity
- **Timeline view:** Solid bars (running), striped bars (waiting), dots (tool calls)
- **Agent panel:** Live activity, brief, output with evidence links
- **Live log:** Filterable event stream
- **Report view:** Final markdown report
```
│  - No revision requested OR                                 │
│  - revision_count > max_revisions                           │
│  → Proceed to next_stage (reporter)                         │
└─────────────────────────────────────────────────────────────┘
```

**Max revisions:** Default is 2 (configurable in `config/tasks.yaml`)

### Decision Point 2: Tool Research Loop Exit

```
┌─────────────────────────────────────────────────────────────┐
│  DECISION: AnalystAgent._research()                         │
│  ────────────────────────────                               │
│                                                             │
│  Condition: LLM stops requesting tools OR                   │
│  round_number ≥ max_tool_rounds (default: 5)               │
│                                                             │
│  TRUE: Exit loop, proceed to structured output              │
│  FALSE: Continue calling tools                              │
└─────────────────────────────────────────────────────────────┘
```
│     - Return that stage's agents (rerun them)              │
│         │                                                   │
│         ▼                                                   │
│  3. If not needs_revision:                                  │
│     - Return next_stage (reporter or END)                   │
└─────────────────────────────────────────────────────────────┘
```

#### Step 3.2.6: Reporter Node

```
┌─────────────────────────────────────────────────────────────┐
│  REPORTER NODE (Stage 4 - Final)                            │
│  ───────────────────────                                    │
│  1. blackboard.read_findings(state) - ordered findings      │
│  2. blackboard.read_validation(state) - validation status   │
│  3. blackboard.read_revision_count(state)                   │
│  4. structured_output(llm, FinalReport).invoke()           │
│     - Generates markdown report                             │
│  5. _finalize_report():                                     │
│     - Ensure markdown starts with "# Feasibility report"    │
│     - Non-empty check                                       │
│  6. blackboard.post(FinalReport, state)                     │
│     → {"report": FinalReport}                               │
└─────────────────────────────────────────────────────────────┘
```
│     - Verify evidence provenance                            │
│     - Normalize scores                                      │
│  5. blackboard.post(RiskFinding, state)                     │
└─────────────────────────────────────────────────────────────┘
```
        Router->>RISK: rerun earliest stage
        Router->>VAL: re-validate
    else Approved or max reached
        Router->>REP: Stage 4
    end
    
    REP->>BB: read findings + validation
    REP->>BB: FinalReport (markdown)
    BB->>LG: state["report"]
    
    LG->>RS: graph END → final state
    RS->>SQ: finish_run(run_id, DONE, result)
    RS->>API: AnalysisResponse
    API->>User: {plan, findings, validation, report}
```
│  2. Create tables if not exist: runs, events                │
│  3. Mark any unfinished runs as FAILED                      │
│     (server was stopped before completion)                  │
└─────────────────────────────────────────────────────────────┘
```