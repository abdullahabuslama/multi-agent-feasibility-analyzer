# Financial Agent Testing Strategy

## Overview

This document describes the testing strategy for the `FinancialAgent` in the Multi-Agent Feasibility Analyzer. All tests are fully deterministic, use the `fake_llm` fixture, and require no API key or internet access.

## Test Goals

1. Verify `FinancialAgent.analyze()` returns a properly typed `FinancialFinding`
2. Validate deterministic payback period and ROI calculations
3. Ensure Pydantic model constraints are enforced
4. Test edge cases: empty inputs, missing data, invalid values
5. Confirm full end-to-end agent flow with mocked LLM

## Test Architecture

### Fixtures and Helpers

All tests use the `fake_llm` fixture from `tests/conftest.py`. A key helper function `_finding()` constructs `FinancialFinding` instances with known values for assertion:

```python
def _finding(
    *,
    agent: str = "financial",
    status: FindingStatus = FindingStatus.DONE,
    summary: str = "Test financial analysis",
    score: float | None = 8.5,
    assumptions: list[str] | None = None,
    evidence: list | None = None,
    costs: list[CostItem] | None = None,
    monthly_benefit_egp: float | None = None,
    payback_months: float | None = None,
    roi_percentage: float | None = None,
) -> FinancialFinding:
    ...
```

### Mocking the Research Loop

To test deterministic calculations without Qdrant or web search, the `_research` method is monkeypatched to return an empty list, forcing the agent to proceed directly to structured output and Python post-processing:

```python
import types
import src.agents.financial

original_research = src.agents.financial.FinancialAgent._research

def mock_research(self, messages):
    return []

src.agents.financial.FinancialAgent._research = types.MethodType(
    mock_research, src.agents.financial.FinancialAgent
)
```

## Test Suite

### 1. Typed Finding Test

**`test_financial_agent_returns_typed_finding`**

Verifies that `analyze()` returns a `FinancialFinding` with:
- `agent == "financial"`
- `status == FindingStatus.DONE`
- `isinstance(result.assumptions, list)`
- `isinstance(result.evidence, list)`

### 2. Output Type Test

**`test_financial_agent_has_expected_output_type`**

Simple assertion: `FinancialAgent.output_type is FinancialFinding`

### 3. Deterministic Payback Calculations

Three tests cover the payback function:

- **`test_payback_months_basic`**: One-time cost only, payback = cost / monthly_benefit
- **`test_payback_months_with_recurring_cost`**: Costs with both one-time and recurring components
- **`test_payback_months_positive_net_monthly`**: Returns `None` when net_monthly <= 0
- **`test_payback_months_full_example`**: Verifies the docstring example gives payback = 12.0

### 4. Deterministic ROI Calculations

Three tests cover the ROI function:

- **`test_roi_percentage_basic`**: Simple cost/benefit, ROI = 200.0%
- **`test_roi_percentage_with_recurring_cost`**: Recurring costs reduce ROI to 150.0%
- **`test_roi_percentage_zero_one_time_cost`**: Returns `None` when one_time cost is 0

### 5. Full Agent Flow Test

**`test_financial_agent_deterministic_calculations`**

The comprehensive end-to-end test that:

1. Mocks `fake_llm.answers[FinancialFinding]` with a pre-built finding
2. Monkeypatches `FinancialAgent._research` to return `[]`
3. Constructs a `FinancialAgent` and runs `analyze()` with a `BusinessIdea`
4. Asserts all financial fields are correct:
   - `costs[0].item == "Integration"`
   - `costs[0].one_time_egp == 120_000`
   - `costs[0].monthly_egp == 5_000`
   - `monthly_benefit_egp == 15_000`
   - `payback_months == 12.0` (120000 / (15000 - 5000))
   - `roi_percentage == 25.0` ((15000-5000)*12 / 120000 * 100)

### 6. Edge Case Tests

- **`test_financial_finding_empty_costs`**: No costs → payback=None, roi=None
- **`test_financial_finding_with_evidence`**: Evidence list preserved correctly
- **`test_financial_finding_pydantic_validation`**: Pydantic `ge=0` rejects negative values
- **`test_financial_agent_with_no_costs_no_benefit`**: Empty costs + no benefit → both computations return None

## Important Implementation Details

### Payback Period Formula

```
payback_months = initial_investment / (monthly_benefit - recurring_monthly_cost)

where:
- initial_investment = sum of all one_time_egp costs
- monthly_benefit = the agent's monthly_benefit_egp field
- recurring_monthly_cost = sum of all monthly_egp costs

Returns None if net_monthly <= 0 (benefit <= cost)
```

### ROI Formula

```
roi_percentage = (annual_net / total_cost) * 100

where:
- annual_net = (monthly_benefit - recurring_monthly_cost) * 12
- total_cost = initial_investment (one-time costs)

Returns None if total_cost == 0
```

### Key Design Decision: FinancialFinding Inherits from AgentFinding

All tests operate on `FinancialFinding` which inherits from `AgentFinding`, retaining:
- `agent: str`
- `status: FindingStatus`
- `summary: str`
- `score: float | None`
- `assumptions: list[str]`
- `evidence: list[Evidence]`

Plus the new financial-specific fields:
- `costs: list[CostItem]`
- `monthly_benefit_egp: float | None`
- `payback_months: float | None`
- `roi_percentage: float | None`

This inheritance model ensures blackboard compatibility, state model compatibility, and structured output utility compatibility without any code changes to the blackboard or workflow.

## Running Tests

```bash
pytest tests/test_agents/test_financial_agent.py -v
```

All 13 tests should pass with no API keys or network required.