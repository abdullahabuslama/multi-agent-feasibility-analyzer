# Building your agent

A guide for each team member who owns one agent. Read it once from top to
bottom, then use the steps for your agent type.

## LangGraph or LangChain? Both, for different jobs

**LangGraph runs the workflow. LangChain is what each agent uses inside.**
Think of a factory: LangGraph is the conveyor belt that moves the work from
station to station. LangChain is the set of tools each worker uses at their
station.

| Job | Library | Where in the code |
|---|---|---|
| The order of the agents, running in parallel, the revision loop | LangGraph `StateGraph` | `src/orchestrator/graph.py` |
| The shared state that moves between agents | LangGraph state | `src/orchestrator/state.py` |
| Deciding where to go after the validator | LangGraph conditional edge | `src/orchestrator/router.py` |
| Saving each run's state while the app runs | LangGraph checkpointer | `src/memory/short_term.py` |
| Creating the chat model (Groq, OpenRouter), one per API key | LangChain `init_chat_model` | `src/utils/llm.py` |
| Messages, tool calls, structured output | LangChain core | `src/agents/analyst.py` |
| Tools the LLM can call | LangChain `@tool` | `src/tools/base.py` |
| Company documents search (RAG) | LangChain + Qdrant | `src/memory/long_term.py` |

**You will almost never touch LangGraph.** The graph is built from
`config/tasks.yaml`, so your agent becomes a step in the workflow just by
being listed there. All agents are already listed.

## Where the main code is

One analysis, from the HTTP request to the report:

```
POST /analyses                          api/app.py
  -> build_graph()                      src/orchestrator/graph.py   (built once)
       -> build_agent(name)             src/agents/base.py          (one per agent)
  -> graph.invoke({"idea": ...})
       supervisor.run(state)            src/agents/supervisor.py    writes a brief per agent
       technical / financial / competitor .run(state)   in parallel
       risk.run(state)
       validator.run(state)             can send work back (router.py)
       reporter.run(state)
```

Every `run(state)` does the same three things (`BaseAgent.run` in
`src/agents/base.py`):

1. Calls your `analyze(state)`.
2. Checks that you returned the right type (`src/utils/guardrails.py`).
3. Posts your result on the blackboard (`src/memory/blackboard.py`). The
   blackboard is the only code that writes the shared state.

Before step 1 it sets your agent's `key_slot`, so your LLM and your web
searches start with your own API key. If `analyze` fails with a known
error (rate limit, bad key, bad request), `run` posts a `FAILED` finding
instead, and the rest of the run goes on.

**You write `analyze`. Everything around it already exists.**

**Your agent shows up in the dashboard by itself.** Its card, status, and
timeline row come from `config/tasks.yaml`. The analyst loop already reports
every LLM call and tool call. To report extra steps of your own, call
`emit(EventKind.TOOL_CALLED, self.name, ...)` from `src/orchestrator/events.py`.
It does nothing in unit tests.

## The files you own

| You own | Your files |
|---|---|
| Technical, Financial, Competitor, Risk | `src/agents/<name>.py`, `src/prompts/system_messages/<name>.md`, your entry in `config/agents.yaml` and `config/tasks.yaml` |
| Validator | `src/agents/validator.py`, `src/prompts/system_messages/validator.md`, its YAML entries |
| Reporter | `src/agents/reporter.py`, `src/prompts/system_messages/reporter.md`, its YAML entries |

## If you own an analyst (Technical, Financial, Competitor, Risk)

**Your agent already runs.** It uses the shared loop in
`src/agents/analyst.py`. On each run it:

1. Reads the idea, the supervisor's brief for you, your task, the other
   agents' findings, and the reviewer's feedback if your work was sent back.
2. Calls your tools (company documents, web search), at most 5 rounds.
3. Returns an `AgentFinding`: summary, score (0 to 10), assumptions, and
   evidence (source + snippet).

Make it yours in this order. Stop when the result is good enough. Most
agents need only steps 1 to 3.

### Step 1. Write your prompt

Edit `src/prompts/system_messages/<name>.md`. This is the biggest lever.
Say what to check, which tool to use for what, and what a good answer looks
like. You don't need to explain the idea or the brief. The loop adds those
to every request.

### Step 2. Sharpen your task

Edit your entry under `tasks:` in `config/tasks.yaml`. Your agent gets its
`description` and `expected_output`, and the supervisor also reads them
when it writes your brief.

### Step 3. Choose your tools

Edit the `tools:` list of your agent in `config/agents.yaml`. Today there
are `search_company_docs` (company documents), `web_search` (Exa), and
`calculate_financials` (payback, ROI, and TCO; used by the Financial agent).

### Step 4. Add your own output fields

Need more than a summary, for example a cost table? Subclass
`AgentFinding` in your agent file and set `output_type`. The LLM is then
asked for your fields too. The blackboard, the API, and the validator
handle the subclass without any change.

```python
# src/agents/financial.py (shortened)
from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent
from src.orchestrator.state import AgentFinding


class CostItem(BaseModel):
    item: str = Field(description="Name/description of the cost item")
    one_time_egp: float = Field(default=0, ge=0, description="One-time cost in Egyptian pounds")
    monthly_egp: float = Field(default=0, ge=0, description="Recurring monthly cost in Egyptian pounds")


class FinancialFinding(AgentFinding):
    costs: list[CostItem] = Field(default_factory=list,
        description="List of cost items (one-time and recurring) in EGP")
    monthly_benefit_egp: float | None = Field(
        default=None, ge=0,
        description="Expected monthly benefit/savings in Egyptian pounds")
    horizon_months: int = Field(default=36, gt=0,
        description="Period in months for the total cost of ownership")
    # Filled by code. Whatever the LLM writes here is replaced.
    payback_months: float | None = None
    roi_percentage: float | None = None   # may be negative
    tco_egp: float | None = None


class FinancialAgent(AnalystAgent):
    output_type = FinancialFinding
```

To show some of your fields in the report's "## Key numbers" section,
override `key_figures()` on your finding. It returns label-to-value text.
The reporter picks it up without any change.

Write a `description=` on each `Field` when its meaning is not obvious. The
LLM reads it.

### Step 5. Check or complete the finding with code: `_finalize`

After the LLM answers, the loop calls `self._finalize(finding, messages)`.
`messages` holds the whole research: every tool call and its result.
**Override `_finalize`, not `analyze`, to change the LLM's finding with
code.** Call `super()._finalize` first: it signs the finding with your
agent name and sets it to `DONE`.

A common case: **the Financial agent must not let the LLM do arithmetic.**
It recomputes the numbers in Python:

```python
class FinancialAgent(AnalystAgent):
    output_type = FinancialFinding

    def _finalize(self, finding: FinancialFinding, messages: list[BaseMessage]) -> FinancialFinding:
        finding = super()._finalize(finding, messages)
        evidence, _ = verify_evidence(finding.evidence, extract_observed_sources(messages))
        return with_computed_metrics(finding).model_copy(update={"evidence": evidence})
```

`with_computed_metrics` calls `compute_financials` in
`src/tools/financial_calculator.py`. The `calculate_financials` tool uses
the same function, so the numbers cannot disagree. The Risk agent uses the
same hook to compute each risk's severity from likelihood and impact.

Override `analyze` only when the shared loop itself is not enough.

## If you own the Validator

Your agent returns a `ValidationResult`: `approved`, `summary`, `issues`,
and `revision_requests`. **The names in `revision_requests` decide which
agents run again.** Use the exact agent names (`technical`, `risk`, ...).
The router re-runs the earliest stage that has a named agent, at most
`max_revisions` times (`config/tasks.yaml`). Each named agent sees your
`issues` in its next request.

`src/agents/validator.py` is built. It asks the LLM for a
`ValidationResult`, then `_finalize_validation` adds checks by code:

- Only real analyst names stay in `revision_requests`.
- A missing finding, a finding that is not `DONE`, or a finding without
  evidence always sends that agent back.
- `approved` is true only when nothing is left to fix.

## If you own the Reporter

`src/agents/reporter.py` is built. It returns a `FinalReport` with
`markdown`, `overall_score`, and `component_scores`.

- The LLM writes only the Markdown (a `ReportDraft`).
- **The numbers are added by code.** `score_findings` in
  `src/orchestrator/scoring.py` computes the weighted overall score
  (weights in `scoring.weights` in `config/tasks.yaml`).
- `_finalize_report` puts a "## Key numbers" section under the title:
  the scores, then each `DONE` finding's `key_figures()`.

## Adding a tool

A tool does one action. The agent decides when to use it.

1. Create a file in `src/tools/`, or add to an existing one:

   ```python
   from src.tools.base import register_tool


   @register_tool
   def currency_to_egp(amount: float, currency: str) -> str:
       """Convert an amount to Egyptian pounds at today's rate.

       Use it before comparing prices quoted in other currencies.
       """
       ...
   ```

   **The docstring is what the LLM reads** to decide when to call the
   tool, so write it for the LLM.
2. If it is a new file, import it in `src/tools/__init__.py` (one line).
3. Add the tool name to `tools:` of the agents that need it in
   `config/agents.yaml`.

## Testing your agent

Tests use a fake LLM (`tests/conftest.py`), so they need no API key and no
internet. Put your tests in `tests/test_agents/`.

```python
from src.agents import build_agent
from src.agents.financial import CostItem, FinancialFinding
from src.orchestrator.state import FindingStatus
from tests.conftest import SAMPLE_IDEA


def test_payback_is_computed_in_python(fake_llm) -> None:
    fake_llm.answers[FinancialFinding] = FinancialFinding(
        agent="financial",
        status=FindingStatus.DONE,
        summary="Pilot pays back.",
        costs=[CostItem(item="Integration", one_time_egp=120_000, monthly_egp=5_000)],
        monthly_benefit_egp=15_000,
    )

    update = build_agent("financial").run({"idea": SAMPLE_IDEA})

    assert update["findings"]["financial"].payback_months == 12.0
```

- `fake_llm.answers[YourModel] = ...` sets what the "LLM" returns.
- `fake_llm.tool_replies = [...]` makes it call tools first. See
  `tests/test_agents/test_analyst.py` for examples.
- Run everything with `pytest`.

To try your agent for real (needs `GROQ_API_KEY` and `EXA_API_KEY` in
`.env`; the Technical, Risk, Validator and Reporter agents also need `OPENROUTER_API_KEY`):

```bash
python -c "
from src.agents import build_agent
from src.orchestrator.state import BusinessIdea
idea = BusinessIdea(idea='Offer buy now, pay later at checkout for orders above EGP 3,000.')
print(build_agent('competitor').analyze({'idea': idea}).model_dump_json(indent=2))
"
```

## Rules that keep the agents working together

- **Return your output model. Never write the state yourself.** The
  blackboard does that.
- **Don't read config files or prompt files in your agent.** `build_agent`
  gives you `self.config`, `self.system_prompt`, `self.task`, and
  `self.tools`.
- **Use `structured_output(self.llm, Model)`** from `src/utils/llm.py`, not
  `with_structured_output` directly. It holds a provider setting that
  stops the model answering in plain text.
- **Keep what you send to the LLM small.** Groq's free tier allows 8,000
  tokens per minute per key. With one key, all agents share it. Long
  prompts or large tool results make runs slow, or make them fail. Extra
  keys (`GROQ_API_KEY_2`, ...) spread the load; see `key_slot` in
  `config/agents.yaml`.
- **Cite sources.** Put each URL or file name in `evidence`. The validator
  checks claims against it.
