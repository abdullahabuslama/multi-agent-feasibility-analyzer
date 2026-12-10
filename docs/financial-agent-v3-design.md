# FinancialAgent v3 Design Document

> **Scope:** Clean-slate design for `FinancialAgent` (`src/agents/financial.py`), aligned strictly with the repository's existing architecture, orchestration, configuration, resilience, and testing conventions.

---

## 1. Design Goals & Repository Alignment

The **Multi-Agent Feasibility Analyzer** evaluates e-commerce business ideas for **NileCart** using a LangGraph workflow backed by a shared `FeasibilityState` blackboard. Within this system, `FinancialAgent` serves as one of the Stage 1 parallel specialists alongside `TechnicalAgent` and `CompetitorAgent`.

This design adheres to the repository's core architectural rules:

1. **Configuration is data (`config/agents.yaml`, `config/tasks.yaml`)**: `FinancialAgent` is wired declaratively via `build_agent("financial")` (`src/agents/base.py`) and scheduled by `build_graph()` (`src/orchestrator/graph.py`). It never reads YAML, `.env`, or prompt files directly.
2. **Blackboard single-writer rule (`src/memory/blackboard.py`)**: `analyze(state)` returns a `FinancialFinding` model; `BaseAgent.run(state)` validates it via `ensure_output()` (`src/utils/guardrails.py`) and delegates state updates to `blackboard.post()`.
3. **Shared analyst research loop (`src/agents/analyst.py`)**: `FinancialAgent` subclasses `AnalystAgent`, reusing `_request()`, `_research()`, `_call_tool()`, and `MAX_TOOL_ROUNDS = 5`.
4. **LLMs extract; Python computes (`docs/building_an_agent.md`)**: Financial arithmetic (currency conversion, contingencies, TCO, payback period, ROI, scenario modeling, and governance thresholds) is **never** trusted to the LLM. The LLM gathers sourced cost/benefit inputs via tools; deterministic Python functions compute all financial metrics.
5. **Evidence-grounded & validator-ready**: Every retrieved source is verified against `[source: ...]` tags observed in `ToolMessage` outputs (`src/utils/post_processing.py`), and unverified citations or missing inputs are surfaced in `missing_information` for `RiskAgent`, `ValidatorAgent`, and `ReporterAgent`.
6. **`FakeChatModel` compatibility (`tests/conftest.py`)**: `output_type = FinancialFinding` directly subclasses `AgentFinding`, allowing `structured_output(self.llm, self.output_type)` to work seamlessly with `FakeChatModel`'s MRO fallback and FastAPI's `SerializeAsAny[AgentFinding]`.

---

## 2. Architecture

### 2.1 Component Placement

| Artifact | Path | Responsibility |
|---|---|---|
| Agent & domain models | `src/agents/financial.py` | `FinancialFinding`, supporting Pydantic schemas, `FinancialAgent(AnalystAgent)`, deterministic financial engine, and post-processing helpers |
| System prompt | `src/prompts/system_messages/financial.md` | Research strategy, NileCart financial rules, anti-arithmetic instruction, scoring rubric, and output discipline |
| Agent registration | `config/agents.yaml` (`financial`) | `class_path`, `role`, `goal`, `backstory`, `prompt_file`, `tools: [search_company_docs, web_search]`, `llm: {temperature: 0.0}` |
| Task & stage wiring | `config/tasks.yaml` (`tasks.financial`, `stages[0]`) | Parallel Stage 1 placement and supervisor/agent task contract |
| Unit & integration tests | `tests/test_agents/test_financial_v3.py` | Isolated unit tests (calculator, grounding, error handling, revision loop) using `fake_llm` |

### 2.2 Class & Module Architecture

```mermaid
classDiagram
    class BaseAgent {
        <<abstract>>
        +name: str
        +config: AgentConfig
        +system_prompt: str
        +task: TaskConfig | None
        +tools: list[BaseTool]
        +llm: BaseChatModel
        +analyze(state) BaseModel*
        +run(state) dict
        #_fallback_on_resilience_error(error, state)
    }

    class AnalystAgent {
        +max_tool_rounds: int = 5
        +analyze(state) AgentFinding
        #_request(state) str
        #_reviewer_feedback(state) str | None
        #_research(messages) list[BaseMessage]
        #_call_tool(tools_by_name, call) ToolMessage
    }

    class FinancialAgent {
        +output_type = FinancialFinding
        +analyze(state) FinancialFinding
    }

    class FinancialEngine {
        <<module-level pure functions>>
        +inspect_research_messages(messages) _ResearchSummary
        +normalize_cost_items(items, rate_egp)
        +normalize_benefit_items(items, rate_egp)
        +compute_scenarios(costs, benefits, horizon_months, ...)
        +evaluate_governance(capex_egp, base_case)
        +finalize_finding(finding, agent_name, has_tools, research)
    }

    BaseAgent <|-- AnalystAgent
    AnalystAgent <|-- FinancialAgent
    FinancialAgent ..> FinancialEngine : delegates deterministic math & grounding
```

### 2.3 Integration with Downstream Agents & API

Because `FinancialFinding` subclasses `AgentFinding`:
- **Blackboard (`src/memory/blackboard.py`)**: `_WRITERS` matches `AgentFinding` via MRO (`type(output).__mro__`) and writes `{"findings": {"financial": finding}}`.
- **RiskAgent (`src/agents/risk.py`)**, **ValidatorAgent (`src/agents/validator.py`)**, and **ReporterAgent (`src/agents/reporter.py`)**: Automatically receive the full `FinancialFinding` via `blackboard.read_findings(state)` and `serialize_finding(finding)` (`src/utils/post_processing.py`).
- **FastAPI & Dashboard (`api/schemas.py`)**: `AnalysisResponse.findings` uses `dict[str, SerializeAsAny[AgentFinding]]`, preserving all financial sub-fields in `/analyses` and `/api/runs/{id}` responses and SSE `AGENT_FINISHED` events without modifying API code.

---

## 3. Workflow

### 3.1 Graph Position & Lifecycle

```mermaid
flowchart LR
    START([START]) --> supervisor
    supervisor -->|TaskPlan briefs| S1_tech[technical]
    supervisor -->|TaskPlan briefs| S1_fin[financial]
    supervisor -->|TaskPlan briefs| S1_comp[competitor]

    S1_tech --> risk
    S1_fin --> risk
    S1_comp --> risk

    risk --> validator
    validator -->|"revision_requests includes 'financial'<br/>& revision_count <= max_revisions (2)"| S1_fin
    validator -->|"approved OR max_revisions reached"| reporter
    reporter --> END([END])
```

### 3.2 Internal `analyze(state)` Execution Flow

1. **Build Request (`_request(state)`)**:
   - Inherited from `AnalystAgent._request(state)`.
   - Formats: `Business idea`, `Extra context from the user`, `Your brief from the supervisor`, `Your task`, `Expected output`, `Findings from the other agents` (present on revision rounds or if upstream stages ran), and `The reviewer sent your work back. Fix these issues` (if `"financial"` is in `validation.revision_requests`).
2. **Tool-Assisted Research (`_research(messages)`)**:
   - Runs up to `MAX_TOOL_ROUNDS = 5` rounds with `self.llm.bind_tools(self.tools)`.
   - **Internal first**: Calls `search_company_docs` to retrieve NileCart benchmarks (`07_financial_assumptions.md`: hurdle rate `25%`, payback cap `24 months`, contingency `15%`, inflation `20%/yr`, USD/EGP `50`, loaded salaries, support ticket costs, annual initiative budget `EGP 25M`; `03_departments_and_processes.md`: CFO sign-off threshold `EGP 2M`, 3-month pilot convention).
   - **External when needed**: Calls `web_search` for third-party vendor/API/LLM/SaaS pricing or local Egyptian benchmark rates.
   - Emits `EventKind.LLM_CALLED (purpose="research")`, `EventKind.TOOL_CALLED`, and `EventKind.TOOL_RETURNED`.
3. **Deterministic Research Inspection (`_inspect_research_messages(messages)`)**:
   - Scans `ToolMessage`s to record `tool_calls`, `observed_sources` (via `SOURCE_TAG_RE`), `failed_tools`, and `empty_queries`.
4. **Structured Input Extraction (`structured_output(self.llm, FinancialFinding)`)**:
   - Emits `EventKind.LLM_CALLED (purpose="final_answer")`.
   - Prompts the LLM to populate qualitative fields, `evidence`, `assumptions`, `cost_items`, `benefit_items`, `sensitivity_drivers`, `staffing_plan_documented`, and `evaluation_horizon_months`—explicitly instructing it **not** to manually compute derived totals, payback, or ROI (or treating any LLM-supplied derived numbers as tentative placeholders to be overwritten).
5. **Deterministic Financial Engine & Grounding (`_finalize_finding(...)`)**:
   - Normalizes currencies to EGP (`USD * 50.0` default planning rate unless overridden by sourced input).
   - Applies NileCart rules:
     - Adds `15%` contingency to one-time CapEx if not already marked inclusive.
     - Checks recurring maintenance (`15–20%` of build cost per year); if omitted on a software build, adds an explicit gap note or configurable floor flag.
     - Enforces the **staff-savings rule**: benefits tagged `is_headcount_savings=True` are **excluded (zeroed in realized benefit)** unless `staffing_plan_documented=True` (hiring freeze, attrition, or reassignment plan cited), with an explicit note in `assumptions` and `missing_information`.
     - Models multi-year recurring costs with `20%/yr` inflation across Year 1–3 for TCO.
     - Computes **Three Scenarios** (`pessimistic`, `base`, `optimistic`) deterministically: initial cost, monthly recurring cost, annual TCO, 3-year TCO, monthly benefit, net monthly benefit, payback months, and annualized ROI (%).
     - Evaluates governance checks: `meets_hurdle_rate` (`>= 25%`), `within_payback_limit` (`<= 24 months`), `cfo_signoff_required` (`initial_cost_with_contingency_egp > 2_000_000`), and `share_of_annual_budget_pct` (`initial_cost_with_contingency_egp / 25_000_000 * 100`).
     - Ranks `sensitivity_drivers` (which assumptions move NPV/payback/ROI most).
   - Verifies evidence provenance via `verify_evidence()` (`src/utils/post_processing.py`) and moves unverified sources, failed tool lookups, and missing inputs into `missing_information`.
   - Derives consistent `verdict` and calibrated `score` (`0.0–10.0`, 1 decimal place), ensuring `agent="financial"` and `status=FindingStatus.DONE`.
6. **Guardrails & Blackboard Posting (`BaseAgent.run(state)`)**:
   - `ensure_output()` confirms type `FinancialFinding` and `finding.agent == "financial"`.
   - `blackboard.post()` emits `{"findings": {"financial": finding}}`.

---

## 4. Inputs

### 4.1 Constructor Inputs (via `build_agent("financial")`)

| Parameter | Type | Source | Notes |
|---|---|---|---|
| `name` | `str` | `"financial"` | YAML key in `config/agents.yaml` |
| `config` | `AgentConfig` | `config/agents.yaml` | `role`, `goal`, `backstory`, `llm` (`temperature: 0.0`) |
| `system_prompt` | `str` | `src/prompts/system_messages/financial.md` | Loaded by `build_agent()` |
| `task` | `TaskConfig \| None` | `config/tasks.yaml` | `description` and `expected_output` |
| `tools` | `list[BaseTool]` | `TOOL_REGISTRY` | `[search_company_docs, web_search]` |

### 4.2 Runtime State Inputs (`FeasibilityState`)

`FinancialAgent` reads `state` strictly through `state["idea"]` and `src/memory/blackboard.py`:

| Input | Accessor | Type | Required? | Purpose |
|---|---|---|---|---|
| Business idea & user context | `state["idea"]` | `BusinessIdea` | Yes | Core idea (`10–4000` chars) and user constraints (e.g., `"Pilot budget around EGP 1.5 million."`) |
| Supervisor brief | `blackboard.read_brief(state, self.name)` | `str \| None` | No (fallback `"No brief given."`) | Idea-specific financial questions and focus areas |
| Other agents' findings | `blackboard.read_findings(state)` | `dict[str, AgentFinding]` | No | Empty on first Stage 1 pass; populated on revision rounds (e.g., technical complexity/API constraints, competitor pricing) |
| Validator feedback | `blackboard.read_validation(state)` | `ValidationResult \| None` | No | Injected into prompt when `"financial" in validation.revision_requests` |

### 4.3 External Tool Inputs

- **`search_company_docs(query)`**: Local Qdrant RAG returning top-4 chunks tagged `[source: <filename>]` (or `"No matching company documents found."`).
- **`web_search(query)`**: Exa search returning top-3 results (up to 600 chars each) tagged `[source: <url>]` (or `"No matching web pages found."`).

---

## 5. Outputs

`FinancialAgent.output_type` is `FinancialFinding(AgentFinding)`.

### 5.1 Output Schema

```python
class FinancialVerdict(StrEnum):
    VIABLE = "viable"
    VIABLE_WITH_CONDITIONS = "viable_with_conditions"
    NEEDS_INVESTIGATION = "needs_investigation"
    NOT_VIABLE = "not_viable"


class CostCategory(StrEnum):
    BUILD_ENGINEERING = "build_engineering"
    INFRASTRUCTURE_CLOUD = "infrastructure_cloud"
    LICENSES_API = "licenses_api"
    MAINTENANCE_SUPPORT = "maintenance_support"
    TRAINING_CHANGE = "training_change"
    MARKETING_OPERATIONS = "marketing_operations"
    OTHER = "other"


class CostLineItem(BaseModel):
    name: str
    category: CostCategory = CostCategory.OTHER
    one_time_amount: float = Field(default=0.0, ge=0.0)
    monthly_amount: float = Field(default=0.0, ge=0.0)
    currency: Literal["EGP", "USD"] = "EGP"
    includes_contingency: bool = False
    one_time_egp: float = Field(default=0.0, ge=0.0)   # computed by Python
    monthly_egp: float = Field(default=0.0, ge=0.0)    # computed by Python
    source: str = ""


class BenefitLineItem(BaseModel):
    name: str
    benefit_type: Literal["cost_savings", "incremental_revenue", "margin_improvement"] = "cost_savings"
    monthly_amount: float = Field(default=0.0, ge=0.0)
    currency: Literal["EGP", "USD"] = "EGP"
    is_headcount_savings: bool = False
    monthly_egp: float = Field(default=0.0, ge=0.0)    # computed by Python (0 if gated)
    source: str = ""


class ScenarioName(StrEnum):
    PESSIMISTIC = "pessimistic"
    BASE = "base"
    OPTIMISTIC = "optimistic"


class ScenarioResult(BaseModel):
    scenario: ScenarioName
    initial_cost_egp: float = Field(ge=0.0)
    contingency_egp: float = Field(ge=0.0)
    total_capex_egp: float = Field(ge=0.0)
    monthly_recurring_egp: float = Field(ge=0.0)
    monthly_benefit_egp: float = Field(ge=0.0)
    net_monthly_benefit_egp: float
    year1_tco_egp: float = Field(ge=0.0)
    three_year_tco_egp: float = Field(ge=0.0)
    payback_months: float | None = Field(default=None, ge=0.0)
    annual_roi_pct: float | None = None


class SensitivityDriver(BaseModel):
    parameter: str
    impact_level: Literal["high", "medium", "low"] = "medium"
    rationale: str


class GovernanceAssessment(BaseModel):
    exchange_rate_egp_per_usd: float = 50.0
    hurdle_rate_pct: float = 25.0
    max_payback_months: float = 24.0
    meets_hurdle_rate: bool | None = None
    within_payback_limit: bool | None = None
    cfo_signoff_required: bool = False
    share_of_annual_budget_pct: float | None = None
    pilot_recommended: bool = True


class FinancialFinding(AgentFinding):
    # Inherited from AgentFinding:
    #   agent: str, status: FindingStatus, summary: str,
    #   score: float | None (0..10), assumptions: list[str], evidence: list[Evidence]
    verdict: FinancialVerdict = FinancialVerdict.NEEDS_INVESTIGATION
    evaluation_horizon_months: int = Field(default=12, ge=3, le=60)
    staffing_plan_documented: bool = False
    cost_items: list[CostLineItem] = Field(default_factory=list)
    benefit_items: list[BenefitLineItem] = Field(default_factory=list)
    scenarios: list[ScenarioResult] = Field(default_factory=list)
    sensitivity_drivers: list[SensitivityDriver] = Field(default_factory=list)
    governance: GovernanceAssessment = Field(default_factory=GovernanceAssessment)
    missing_information: list[str] = Field(default_factory=list)
```

### 5.2 Deterministic Financial Formulas

For each scenario $s \in \{\text{pessimistic}, \text{base}, \text{optimistic}\}$ with cost multiplier $m_c$ and benefit multiplier $m_b$ (defaults: pessimistic $m_c=1.25, m_b=0.70$; base $m_c=1.00, m_b=1.00$; optimistic $m_c=0.90, m_b=1.25$):

- **Currency normalization**: $\text{EGP} = \text{amount} \times 50.0$ if `currency == "USD"` else $\text{amount}$.
- **Initial CapEx**:
  $$\text{initial\_cost} = m_c \sum \text{one\_time\_egp}$$
  $$\text{contingency} = 0.15 \times m_c \sum_{\neg\text{includes\_contingency}} \text{one\_time\_egp}$$
  $$\text{total\_capex} = \text{initial\_cost} + \text{contingency}$$
- **Monthly Recurring OpEx**:
  $$\text{monthly\_recurring} = m_c \sum \text{monthly\_egp}$$
- **Realized Monthly Benefit** (with headcount rule):
  $$\text{monthly\_benefit} = m_b \sum_{\neg\text{is\_headcount\_savings} \lor \text{staffing\_plan\_documented}} \text{monthly\_egp}$$
- **Net Monthly Benefit & Payback**:
  $$\text{net\_monthly} = \text{monthly\_benefit} - \text{monthly\_recurring}$$
  $$\text{payback\_months} = \text{round}(\text{total\_capex} / \text{net\_monthly}, 1) \quad \text{if } \text{net\_monthly} > 0 \text{ else } \text{None}$$
- **Year-1 TCO & 3-Year TCO** (with $20\%$ annual cost inflation on OpEx):
  $$\text{year1\_tco} = \text{total\_capex} + 12 \times \text{monthly\_recurring}$$
  $$\text{three\_year\_tco} = \text{total\_capex} + 12 \times \text{monthly\_recurring} \times (1 + 1.20 + 1.20^2)$$
- **Annualized Year-1 ROI (%)**:
  $$\text{annual\_net\_benefit} = 12 \times \text{net\_monthly}$$
  $$\text{annual\_roi\_pct} = \text{round}\left(\frac{\text{annual\_net\_benefit}}{\text{total\_capex}} \times 100, 1\right) \quad \text{if } \text{total\_capex} > 0 \text{ else } \text{None}$$

---

## 6. Internal State

Per repository convention, `build_graph()` instantiates each agent once and may reuse it across concurrent runs or multiple revision passes. Therefore, **`FinancialAgent` stores zero mutable per-run state on `self`** (only `self._llm`, which is lazily initialized via `BaseAgent.llm`).

All per-execution state is scoped locally inside `analyze(state)`:

| Local State Object | Type | Lifetime | Contents |
|---|---|---|---|
| `messages` | `list[BaseMessage]` | Single `analyze()` call | `[SystemMessage, HumanMessage(request), AIMessage(tool_calls), ToolMessage, ...]` |
| `research_summary` | `_ResearchSummary` (dataclass) | Single `analyze()` call | `tool_calls: int`, `observed_sources: set[str]`, `failed_tools: list[str]`, `empty_queries: int` |
| `draft_finding` | `FinancialFinding` | Between LLM call and `_finalize_finding()` | Raw structured output extracted by the LLM before deterministic recalculation |
| `final_finding` | `FinancialFinding` | Returned to `BaseAgent.run()` | Immutable `model_copy` with recalculated EGP totals, scenarios, governance flags, verified evidence, and `missing_information` |

---

## 7. Error Handling

`FinancialAgent` follows the repository's four-layer error-handling architecture (`src/utils/errors.py`, `src/utils/llm.py`, `src/agents/analyst.py`, `src/agents/base.py`):

1. **Tool Execution Failures (`AnalystAgent._call_tool`)**:
   - Exceptions from `search_company_docs` or `web_search` (e.g., missing `EXA_API_KEY`, Qdrant lock/connection issue, timeout) are caught, logged as `WARNING`, emitted as `EventKind.TOOL_RETURNED(ok=False)`, and returned as `ToolMessage("The tool failed: <error>")`.
   - `_inspect_research_messages()` captures tool failures and empty searches (`"No matching company documents found."`, `"No matching web pages found."`), appending explicit notes to `missing_information`.

2. **LLM Provider & Structured Output Retries (`src/utils/llm.py`)**:
   - `structured_output(self.llm, self.output_type)` uses `method="json_schema"` to prevent prose-only answers.
   - `invoke_with_provider_retry()` retries `RATE_LIMIT` (429, honoring `Retry-After`), `TIMEOUT`, `CONNECTION`, and `PROVIDER_SERVER` (5xx) with exponential backoff + jitter before raising `ProviderRetryExhaustedError`.
   - `structured_output()` retries `STRUCTURED_OUTPUT_PARSING` and `SCHEMA_VALIDATION` up to `JSON_RETRY_ATTEMPTS = 2` times with a corrective `HumanMessage` before raising `StructuredOutputError`.

3. **Deterministic Financial & Grounding Edge Cases (`_finalize_finding`)**:
   - **Zero or negative net monthly benefit**: `payback_months` is set to `None` (no division by zero; `within_payback_limit = False`).
   - **Zero CapEx (`total_capex == 0`)**: `annual_roi_pct` is set to `None` (no division by zero; avoids infinite ROI).
   - **Non-finite floats (`nan`, `inf`) or negative line items**: Clamped/rejected at Pydantic validation (`ge=0.0`) or sanitized before arithmetic.
   - **Headcount savings without transition plan**: Zeroed in realized monthly benefit, with an explicit warning added to `assumptions` and `missing_information`.
   - **Missing maintenance cost on build CapEx**: If `total_capex > 0` and no `MAINTENANCE_SUPPORT` recurring cost is provided, records a gap in `missing_information` noting NileCart's `15–20%` annual maintenance rule.
   - **Unverified or missing evidence**: `verify_evidence()` strips citations absent from `observed_sources` and logs them in `missing_information`; if `has_tools` and `evidence` is empty, adds a discovery gap so `ValidatorAgent` can request revision if appropriate.

4. **Agent-Level Fallback & Fail-Loud Guardrails (`BaseAgent.run` & `src/utils/guardrails.py`)**:
   - Unrecovered `ResilienceError`s (`ProviderRetryExhaustedError`, `StructuredOutputError`, `TimeoutError`, `ConnectionError`) are converted by `BaseAgent._fallback_on_resilience_error()` into `FinancialFinding(agent="financial", status=FindingStatus.FAILED, summary="Analysis failed (<category>): <error>", evidence=[])`.
   - `publish_node_events()` detects `status == "failed"` and emits `EventKind.AGENT_FAILED`, while allowing parallel siblings (`technical`, `competitor`) and downstream stages (`risk`, `validator`, `reporter`) to finish gracefully.
   - Programming bugs or name spoofing raise `GuardrailError` / unhandled exceptions immediately.

---

## 8. Unit Test Strategy

All tests live in `tests/test_agents/test_financial_v3.py`, follow `tests/conftest.py` conventions (no network, no API keys, uses `fake_llm`), and achieve complete branch coverage across extraction, math, grounding, resilience, and workflow integration.

### 8.1 Test Matrix

| Test Case | Technique / Fixtures | Assertions |
|---|---|---|
| `test_financial_agent_builds_from_config` | `build_agent("financial")` | Instance is `FinancialAgent`, `output_type is FinancialFinding`, tools are `["search_company_docs", "web_search"]`, non-empty prompt |
| `test_currency_and_contingency_calculations` | Direct pure-function & `analyze()` with `fake_llm` | `USD` converted at `50 EGP`, `15%` contingency added only to items with `includes_contingency=False`, totals match exact Python math |
| `test_payback_and_roi_deterministic_override` | `fake_llm.answers[FinancialFinding]` with bogus LLM numbers | Python overwrites LLM `payback_months`, `annual_roi_pct`, `year1_tco_egp`, `three_year_tco_egp` (with 20%/yr inflation) |
| `test_zero_or_negative_net_benefit_sets_payback_none` | `monthly_recurring >= monthly_benefit` | `payback_months is None`, `within_payback_limit is False`, no `ZeroDivisionError` |
| `test_zero_capex_sets_roi_none` | `one_time_amount = 0` | `annual_roi_pct is None`, no `ZeroDivisionError` |
| `test_three_scenarios_computed_consistently` | Base inputs via `fake_llm` | `scenarios` contains `pessimistic`, `base`, `optimistic` ordered monotonically in cost/benefit |
| `test_headcount_savings_blocked_without_plan` | `is_headcount_savings=True`, `staffing_plan_documented=False` vs `True` | Zeroed when undocumented (+ note in `missing_information`); included when `staffing_plan_documented=True` |
| `test_governance_flags_hurdle_payback_and_cfo_threshold` | CapEx > `2_000_000` vs <= `2_000_000`, ROI vs `25%`, payback vs `24m` | `cfo_signoff_required`, `meets_hurdle_rate`, `within_payback_limit`, `share_of_annual_budget_pct` set accurately |
| `test_evidence_grounding_and_tool_failure_tracking` | `fake_llm.tool_replies` with custom `@tool`s (valid `[source: ...]`, empty search, failing tool) | Observed sources kept; fabricated citations stripped and noted in `missing_information`; failed tools & empty queries recorded |
| `test_revision_loop_injects_validator_issues` | `build_graph(get_checkpointer())` + monkeypatched `ValidatorAgent.analyze` | Second call to `FinancialAgent._request` includes validator issues; `revision_count == 1` |
| `test_resilience_fallback_on_provider_failure` | `monkeypatch` `FinancialAgent.analyze` to raise `TimeoutError` / `StructuredOutputError` | `BaseAgent.run()` returns `FindingStatus.FAILED` and `publish_node_events` emits `EventKind.AGENT_FAILED` |
| `test_api_serializes_financial_finding_subfields` | `TestClient(app).post("/analyses")` + `fake_llm` | HTTP 200; `response.json()["findings"]["financial"]` preserves `scenarios`, `cost_items`, `governance`, `verdict`, `agent="financial"`, `status="done"` |
