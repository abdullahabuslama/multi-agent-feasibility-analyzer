# Financial Agent v1 Design

Based on analysis of `src/agents/financial.py`, `config/agents.yaml`, `src/orchestrator/state.py`, and `src/agents/analyst.py`.
**Financial Agent v1 Design**  
*(Save the following markdown as `docs/financial-agent-v1-design.md` inside the repository root)*  

---  

# Financial Agent v1 Design  

> **Location:** `docs/financial-agent-v1-design.md`  
> **Related files:**  
> - `src/agents/financial.py` – implementation  
> - `config/agents.yaml` – agent registration and LLM settings  
> - `src/orchestrator/state.py` – shared state & models  
> - `src/agents/analyst.py` – base analyst loop  
> - `src/utils/llm.py` – structured output helper  

## 1. Architecture  

The **FinancialAgent** is one of the four specialist analysts (Technical, Financial, Competitor, Risk) that operate under the shared **AnalystAgent** work loop (`src/agents/analyst.py`). Its responsibilities are limited to economic feasibility:

| Concern | Detail |
|---|---|
| **Role** | `Financial Analyst` (defined in `config/agents.yaml`) |
| **LLM provider** | Default from `.env` (Groq) unless overridden per‑agent in `agents.yaml` (currently `temperature: 0.0`, no model override) |
| **Tools** | `search_company_docs`, `web_search` (imported from `src/tools/` and listed in `agents.yaml`) |
| **Output type** | `FinancialFinding` – a Pydantic model that extends `AgentFinding` with financial‑specific fields (`CostItem[]`, `monthly_benefit_egp`, `payback_months`, `roi_percentage`) |
| **Integration point** | LangGraph node `financial` in the workflow graph (`src/orchestrator/graph.py`). The node calls `FinancialAgent.analyze(state)` and stores the returned `FinancialFinding` on the blackboard under the key `financial`. |
| **Dependency flow** | 1. Supervisor writes a brief → blackboard.<br>2. FinancialAgent node runs → deterministic cost/benefit calculations (Python, no LLM math).<br>3. Result merged into `FeasibilityState.findings['financial']`.<br>4. Validator checks evidence & calculations; may request revision.<br>5. Reporter later consumes the finding for the final markdown report. |

The agent **does not** write directly to the shared state; it returns a `FinancialFinding` which the orchestrator’s `blackboard.py` pins into the state.

## 2. Workflow  

```mermaid
flowchart TD
    idea((Business Idea)) --> supervisor((Supervisor))
    supervisor --> financial((FinancialAgent))
    financial --> validator((Validator))
    validator -- approved --> reporter((Reporter))
    reporter --> report((Feasibility Report))
    validator -- needs revision --> financial
```

**Step‑by‑step**:

1. **Supervisor brief** – The supervisor generates an `AgentBrief` for the financial agent and writes it to the blackboard (`blackboard.write_brief`).  
2. **Agent start** – The analyst loop (`AnalystAgent.analyze`) is invoked with the current `FeasibilityState`.  
3. **Research phase** – The LLM may call `search_company_docs` or `web_search` up to `MAX_TOOL_ROUNDS` (default 5). Results are stored as `Evidence` items in the LLM's message history.  
4. **Final answer** – `structured_output` forces the LLM to return a `FinancialFinding` (Pydantic validation). The agent then **overrides** two deterministic fields:  
   - `payback_months` – computed by `payback_months(finding)`.  
   - `roi_percentage` – computed by `roi_percentage(finding)`.  
5. **State update** – The finding is merged into `state['findings']['financial']` via the blackboard.  
6. **Validation** – The validator checks the financial finding for contradictory evidence, invalid assumptions, or calculation errors. If problems are found, it adds the agent to `validation.revision_requests`, causing the graph to re‑run the FinancialAgent.

## 3. Inputs  

| Source | Type | Description |
|---|---|---|
| `state["idea"]` | `BusinessIdea` | The user‑supplied business idea and optional context (budget, timeline). |
| `state["plan"]` | `TaskPlan` | Supervisor's brief containing an `AgentBrief` for the financial agent. |
| `blackboard.read_brief(state, "financial")` | `str` | The supervisor's instructions focused on cost/benefit analysis. |
| `blackboard.read_findings(state)` | `dict[str, AgentFinding]` | Other agents' findings (technical, competitor, risk) that may affect cost assumptions. |
| **Tools** (optional) | – | `search_company_docs` queries the local Qdrant knowledge base; `web_search` queries Exa. |
| **LLM** | – | Chat model (Groq by default) used via `structured_output` to produce a JSON‑shaped `FinancialFinding`. |

## 4. Outputs  

The FinancialAgent returns a **`FinancialFinding`** instance (Pydantic BaseModel). The most important fields:

| Field | Type | Meaning |
|---|---|---|
| `agent` | `str` | Always `"financial"` |
| `status` | `FindingStatus` | `"done"` on success, `"failed"` if tools error out. |
| `summary` | `str` | Human‑readable one‑sentence gist (e.g., “Total projected cost 2.1M EGP, ROI 18 %, payback 9 months”). |
| `score` | `float | None` | Optional quality score (0‑10). |
| `assumptions` | `list[str]` | Assumptions made by the LLM (e.g., “ monthly subscription 10k EGP”). |
| `evidence` | `list[Evidence]` | Sources cited (doc names, URLs). |
| **Financial‑specific** | | |
| `costs` | `list[CostItem]` | Breakdown of one‑time and recurring expenses in EGP. |
| `monthly_benefit_egp` | `float | None` | Expected monthly savings or additional revenue. |
| `payback_months` | `float | None` | Months to recover initial investment; deterministic calculation. |
| `roi_percentage` | `float | None` | ROI as percent; deterministic calculation. |

The finding is then stored in the shared state and later consumed by the Reporter to generate the final feasibility report.

## 5. Internal State  

The agent’s **internal state** is minimal; it relies on the surrounding `FeasibilityState`:

| Key | Type | Description |
|---|---|---|
| `idea` | `BusinessIdea` | Input idea + optional context. |
| `plan` | `TaskPlan` | Supervisor brief (contains the financial agent's instructions). |
| `findings` | `dict[str, AgentFinding]` | Merged findings from all agents; the financial finding is stored under the key `"financial"`. |
| `validation` | `ValidationResult` | Output of the validator (approval, issues, revision requests). |
| `revision_count` | `int` | How many times the workflow has already revision‑looped for this idea. |

The agent **does not** maintain its own persistent cache between runs; any needed data (e.g., previously fetched search results) comes from the blackboard or tool outputs.

## 6. Error Handling  

| Situation | Handling |
|---|---|
| **Tool failure** (e.g., Exa API key missing, Qdrant unavailable) | The `_call_tool` method in `analyst.py` catches the exception, logs a warning, and returns a `ToolMessage` with an error string. The LLM receives the error as part of the conversation and may retry or fallback. If the LLM still cannot produce a valid finding, the agent returns a `FinancialFinding` with `status = FindingStatus.FAILED` and empty `costs`/`benefit` fields. |
| **LLM output validation error** (structured_output fails) | The analyst loop catches the exception and treats it as a research failure; the agent returns a failed finding. The workflow may increment `revision_count` and retry up to a configured maximum (default 3). |
| **Deterministic calculation edge‑cases** (e.g., division by zero in `payback_months`) | The helper functions (`payback_months`, `roi_percentage`) explicitly guard against zero/negative denominators and return `None`. The finding’s fields stay `None` rather than raising. |
| **Missing brief** | If `blackboard.read_brief` returns `None`, the agent’s prompt includes “No brief given.” The LLM still proceeds; the resulting finding may have a weaker summary, but the run continues. |
| **Maximum revision limit exceeded** | The orchestrator stops the graph and marks the overall analysis as `FAILED` with a clear message. |

All errors are logged via `src.utils.logger.get_logger(__name__)` and emitted as `EventKind` messages for the live dashboard.

## 7. Unit Test Strategy  

Tests live in `tests/` and use the provided fixtures (`fake_llm`, in‑memory Qdrant). The test matrix covers:

| Test Category | Example |
|---|---|
| **Model validation** | `test_financial_models.py`: instantiate `CostItem`, `FinancialFinding` with valid/invalid data; verify Pydantic constraints (`ge=0`, `le=10` for score). |
| **Deterministic calculations** | `test_financial_calculations.py`: call `payback_months()` and `roi_percentage()` with known cost/benefit inputs; assert exact float results and `None` for edge cases (zero net monthly benefit, zero total cost). |
| **Agent output with fake LLM** | `test_financial_agent.py`: instantiate `FinancialAgent` with `fake_llm`, feed a minimal `FeasibilityState` (idea + brief), mock the tools so the LLM returns a pre‑crafted `FinancialFinding`; assert that `payback_months` and `roi_percentage` are correctly copied into the finding. |
| **Tool integration** | `test_financial_tools.py`: run the agent with the real `search_company_docs` tool against the synthetic knowledge base; verify that `evidence` entries are populated and that the finding’s `assumptions` reference the searched documents. |
| **Error path** | `test_financial_agent_error.py`: simulate a tool failure (e.g., raise exception in `tool.invoke`); assert that the agent returns a finding with `status = FindingStatus.FAILED` and that a warning log is emitted. |
| **Integration with workflow** | `test_workflow_financial.py`: run the full LangGraph graph (using `fake_llm`) for a sample idea; ensure the `financial` finding appears in `state["findings"]` and that the validator either approves or requests revision as expected. |

**Running tests**

```bash
# from the repo root
cd c:\Users\Amr Ezzat\multi-agent-feasibility-analyzer
pytest tests/test_financial*.py -v
```

All financial‑agent tests must pass without an API key (they use `fake_llm` and a temporary in‑memory vector store).

## 8. Conventions & Style Notes  

- **Docstrings** follow the docstyle already used in `src/agents/financial.py` (module‑level docstring describing goal, responsibilities, output type).  
- **Type hints** use Pydantic `BaseModel` fields with `Field(..., description=...)` and constraints (`ge`, `le`, `default`).  
- **Deterministic math** lives in pure Python functions (`payback_months`, `roi_percentage`) – never delegate arithmetic to the LLM.  
- **LLM‑driven parts** use `structured_output` from `src.utils.llm` to guarantee JSON‑shaped output matching the `output_type`.  
- **Configuration** is declared in `config/agents.yaml`; any change to temperature, model, or tools must be reflected there and will be picked up at runtime without code changes.  
- **Logging** uses `src.utils.logger.get_logger(__name__)`; each log line includes the agent name and a short message.  
- **Events** for the dashboard are emitted via `src.orchestrator.events.emit(EventKind.LLM_CALLED, ...)` and `EventKind.TOOL_RETURNED, ...`.  

---  

*End of document.*  
