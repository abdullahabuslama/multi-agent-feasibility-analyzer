# Testing

**The tests need no API key, no internet, and no running service.**
There are 134 Python tests (`pytest`) and the dashboard tests (`npm test`).

```bash
pytest                      # all Python tests
cd frontend && npm test     # dashboard tests (deriveRunView.test.ts)
```

---

## 1. How the tests stay offline

Three fixtures in `tests/conftest.py` run for every test (`autouse=True`).

| Fixture | What it does |
|---|---|
| `fake_llm` | Replaces `get_chat_model` with a `FakeChatModel`. It returns a canned answer for each output model (`TaskPlan`, `AgentFinding`, `ValidationResult`, `ReportDraft`). |
| `run_store` | Gives each test its own temporary SQLite run history. |
| `fake_api_keys` | Removes the real keys and sets one fake key per provider (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `EXA_API_KEY`). So a real key in `.env` is never used by a test. |

One more fixture is used on request: `memory_store` gives an in-memory Qdrant with fake embeddings.

### The fake LLM

- `fake_llm.answers[SomeModel] = ...` sets the answer for one output model.
- An `AgentFinding` subclass (for example `TechnicalFinding`) gets the base `AgentFinding` answer when the test sets nothing more specific.
- `fake_llm.tool_replies` is a list of `AIMessage`s. `bind_tools` replays them in order, then answers without asking for tools.
- `fake_llm.seen` keeps the messages each structured call received. Use it to check what the agent sent to the LLM.

### Skipping the research loop

To test only the final step of an analyst, replace `_research`:

```python
monkeypatch.setattr(FinancialAgent, "_research", lambda self, messages: messages)
```

The agent then goes straight to the structured answer and `_finalize`.

---

## 2. What each test file covers

| File | What it checks |
|---|---|
| `tests/test_workflow.py` | The full graph from supervisor to reporter. The revision loop stops at `max_revisions`. The router re-runs only the earliest stage with a flagged agent. `POST /analyses` works and rejects too-short ideas (422). |
| `tests/test_runs.py` | Run history in SQLite, live events (SSE), reconnect with `Last-Event-ID`, the workflow endpoint, the dashboard fallback, and the run limit (`MAX_CONCURRENT_RUNS`, answer 429). |
| `tests/test_config.py` | The YAML files load into typed models, and bad config fails at start-up. Agents in the same stage must use different `key_slot`s. |
| `tests/test_key_pool.py` | Keys are read as `NAME`, `NAME_2`, `NAME_3`, ...; each `key_slot` starts with its own key; a missing key names the variable to set. |
| `tests/test_llm.py` | One key gives a plain model. Several keys give a `KeyFailoverChain`. A rate-limited or bad key hands over to the next one. Errors are sorted by HTTP status. |
| `tests/test_resilience.py` | Retry with backoff, and a `FAILED` finding instead of a crash. |
| `tests/test_scoring.py` | The weighted overall score, and leaving out failed or unscored analysts. |
| `tests/test_agents/` | One file per agent, plus the shared analyst loop (`test_analyst.py`) and `BaseAgent` (`test_base.py`). |
| `tests/test_tools/` | `search_company_docs` and `web_search` (with a fake Exa client). `web_search` uses the calling agent's key and moves to the next key on a rate limit. |

---

## 3. Financial agent

File: `tests/test_agents/test_financial_agent.py`.

**The tests check that every number comes from code, not from the LLM.**

| Test | What it checks |
|---|---|
| `test_financial_agent_returns_typed_finding` | `analyze()` returns a `FinancialFinding` with `agent="financial"` and status `DONE`. |
| `test_financial_agent_replaces_llm_numbers_with_computed_ones` | The LLM writes wrong numbers. The agent replaces them: payback 12.0, ROI 100.0, TCO 300,000. |
| `test_financial_agent_drops_evidence_it_never_retrieved` | Evidence whose source no tool returned is removed. |
| `test_the_calculator_tool_is_registered_for_the_agent` | `calculate_financials` is available to the agent. |
| `test_payback_and_roi` | Four cost/benefit cases with known payback and ROI. |
| `test_an_idea_that_loses_money_has_negative_roi_and_no_payback` | Cost above benefit: payback `None`, ROI -360.0. |
| `test_no_one_time_cost_means_no_roi` | ROI is `None` without a one-time cost. |
| `test_no_costs_and_no_benefit` | Payback and ROI `None`, TCO 0. |
| `test_tco_uses_the_horizon` | TCO with a 12-month horizon. |
| `test_the_tool_and_the_finding_give_the_same_numbers` | The tool text and the finding show the same numbers. |
| `test_key_figures_show_the_computed_numbers` | The "Key numbers" text the reporter shows. |
| `test_costs_cannot_be_negative` | Pydantic rejects negative costs. |

The formulas are in [financial-calculation-methodology.md](financial-calculation-methodology.md).

```bash
pytest tests/test_agents/test_financial_agent.py -v
```

---

## 4. Writing a new test

1. Put agent tests in `tests/test_agents/test_<agent>.py`.
2. Set the LLM answer with `fake_llm.answers[YourFinding] = ...`.
3. Build the state with a `BusinessIdea` and call `agent.analyze(state)`.
4. Check the typed fields of the result, not only the summary text.

See [building_an_agent.md](building_an_agent.md) for a full example.
