# Financial Calculation Methodology

## Purpose

This document describes the deterministic financial calculations performed by the `FinancialAgent` in the Multi-Agent Feasibility Analyzer. All calculations are performed in Python code, avoiding LLM math hallucinations and ensuring reproducible results.

**Every financial number comes from one function: `compute_financials` in `src/tools/financial_calculator.py`.** It is used in two places:

1. **The `calculate_financials` tool.** The financial agent calls it while it researches (it is in the agent's `tools:` list in `config/agents.yaml`). So the LLM sees the real numbers before it writes its summary.
2. **`FinancialAgent._finalize`.** After the LLM answers, `with_computed_metrics()` sums the cost items and calls `compute_financials` again. Any payback, ROI, or TCO the LLM wrote is replaced.

Both paths use the same function, so the numbers the agent saw and the numbers in the report cannot disagree. `_finalize` also removes evidence whose source no tool returned (`verify_evidence`).

The FinancialAgent estimates economic feasibility by computing cost breakdowns, payback periods, return on investment, and total cost of ownership from business ideas. These metrics are machine-readable outputs that the reporter and dashboard consume to generate transparent, evidence-based recommendations.

**Key design principles:**
- **Deterministic**: Same inputs always produce same outputs
- **No LLM randomness**: All arithmetic done in Python, not by the language model
- **Transparent**: Formulas and inputs are documented and visible
- **Consistent**: Follows the same patterns as Technical, Competitor, and Risk agents
- **Business-focused**: Metrics align with e-commerce feasibility use cases (Egyptian pounds, typical retail/tech costs)

---

## Financial Metrics

For each metric we document: Name, Formula, Inputs, Outputs, Units, Assumptions, and Business Meaning.

### 1. Payback Period

| Field | payback_months |
|-------|---------------|
| **Formula** | `payback_months = one_time_investment / (monthly_benefit - recurring_monthly_cost)` |
| **Inputs** | - `one_time_investment`: sum of all `CostItem.one_time_egp`<br>- `monthly_benefit`: `FinancialFinding.monthly_benefit_egp` (or 0 if None)<br>- `recurring_monthly_cost`: sum of all `CostItem.monthly_egp` |
| **Outputs** | `float \| None` in months. `None` if `net_monthly <= 0` |
| **Units** | Months (eg: 12.0 means 12 months to recover investment) |
| **Assumptions** | - All costs are paid upfront or recognized in month 0<br>- Benefits are realized monthly starting after implementation<br>- Costs and benefits are in the same currency (EGP)<br>- No discounting of future cash flows (simple payback)<br>- Pydantic `ge=0` constraints on `CostItem.one_time_egp` and `CostItem.monthly_egp` enforce non-negative values |
| **Business Meaning** | The number of months required to recover the total initial investment from net monthly savings. Below this period, the project is financially attractive. A shorter payback period is preferred. |

### 2. Return on Investment (ROI)

| Field | roi_percentage |
|-------|----------------|
| **Formula** | `roi_percentage = (annual_net / total_investment) × 100`<br>where `annual_net = (monthly_benefit - recurring_monthly_cost) × 12` and `total_investment = one_time_investment` |
| **Inputs** | - `one_time_investment`: sum of all `CostItem.one_time_egp`<br>- `monthly_benefit`: `FinancialFinding.monthly_benefit_egp` (or 0 if None)<br>- `recurring_monthly_cost`: sum of all `CostItem.monthly_egp` |
| **Outputs** | `float \| None` in percentage. `None` if `total_investment == 0`. **Can be negative**: when the monthly cost is higher than the monthly benefit, the idea loses money and ROI is below 0 (for example -360.0). |
| **Units** | Percentage % (eg: 25.0 means 25% return on investment) |
| **Assumptions** | - Annual benefit = monthly_benefit × 12 (constant monthly benefit)<br>- No taxes, inflation, or currency adjustments<br>- All costs are one-time (recurring costs reduce net benefit, not amortized)<br>- Investment is fully spent in period 0<br>- Pydantic `ge=0` constraints on `CostItem.one_time_egp` and `CostItem.monthly_egp` enforce non-negative values |
| **Business Meaning** | The percentage return on the total investment over one year. A project with roi > 100% earns back its total cost in year 1 + profit. Higher ROI indicates more efficient use of capital. |

### 3. Total Cost of Ownership (TCO)

| Field | tco_egp |
|-------|---------|
| **Formula** | `tco_egp = one_time_investment + recurring_monthly_cost × horizon_months` |
| **Inputs** | - `one_time_investment`: sum of all `CostItem.one_time_egp`<br>- `recurring_monthly_cost`: sum of all `CostItem.monthly_egp`<br>- `horizon_months`: `FinancialFinding.horizon_months` (default 36) |
| **Outputs** | `float` in EGP. Always set (0 when there are no costs). |
| **Units** | Egyptian pounds (EGP) |
| **Assumptions** | - Monthly costs stay the same for the whole horizon<br>- No discounting, inflation, or currency changes<br>- Benefits are not subtracted: TCO is cost only |
| **Business Meaning** | What the idea costs in total over the horizon. It shows the real price when the monthly costs are large compared to the one-time cost. |

### 4. Cost Breakdown (Structured)

| Field | costs |
|-------|-------|
| **Formula** | List of `CostItem` objects, each with `one_time_egp` and `monthly_egp` |
| **Inputs** | Agent-provided cost estimates via LLM tool calls or direct specification |
| **Outputs** | `list[CostItem]` where each item has:<br>- `item: str` - name/description of cost<br>- `one_time_egp: float` - one-time cost in Egyptian pounds<br>- `monthly_egp: float` - recurring monthly cost in Egyptian pounds |
| **Units** | Egyptian pounds (EGP) |
| **Assumptions** | - Costs are estimated in EGP (currency conversion handled elsewhere)<br>- One-time costs may include integration, hardware, setup<br>- Recurring costs may include API fees, training, maintenance |
| **Business Meaning** | Itemized cost list that stakeholders can review, verify, and adjust. Enables cost-benefit analysis and identifies the largest cost drivers. |

---

## Scoring Logic

**These classes are a reading guide for people. The code does not compute them.** The financial score (0-10) is given by the LLM. The overall score is built by `src/orchestrator/scoring.py` (see [architecture.md](architecture.md)).

### Payback Period Classification

| Range (months) | Classification | Business Interpretation |
|----------------|----------------|------------------------|
| `payback_months <= 6` | **Excellent** | Investment recovered in half a year; very attractive |
| `6 < payback_months <= 12` | **Good** | Investment recovered within one year; attractive |
| `12 < payback_months <= 24` | **Acceptable** | Investment recovered within 2 years; marginal |
| `payback_months > 24` | **Long** | Investment takes more than 2 years; risky |
| `payback_months is None` | **Undefined** | Calculation not possible (net monthly benefit <= 0) |

### ROI Classification

| Range (%) | Classification | Business Interpretation |
|-----------|----------------|------------------------|
| `roi_percentage >= 100` | **Highly Profitable** | Earns back total investment in year 1 + profit |
| `50 <= roi_percentage < 100` | **Profitable** | Earns back half to full investment in year 1 |
| `0 <= roi_percentage < 50` | **Marginal** | Returns some value but < 50% of investment |
| `roi_percentage < 0` | **Loss-making** | Monthly cost is higher than monthly benefit; the project loses money every month |
| `roi_percentage is None` | **Undefined** | Calculation not possible (no one-time investment) |

### Confidence Indicators (Derived, Not Scored)

| Indicator | Value | Meaning |
|-----------|-------|---------|
| **Cost completeness** | `len(costs)` | Fewer than 3 cost items may indicate under-estimation |
| **Benefit certainty** | `monthly_benefit_egp is not None` | Absence of benefit estimate reduces confidence |
| **Cost-recurrence balance** | `recurring_monthly_cost / one_time_investment` | High recurring costs relative to investment affect long-term viability |
| **Payback clarity** | `net_monthly > 0` clearly defined | Ambiguous when benefit ≈ cost |

**No weighting factors** are applied; the metrics are presented as-is for stakeholder interpretation.

**Rounding precision**: All calculations round to 1 decimal place (`round(value, 1)`). This ensures consistency while avoiding floating-point precision issues.

---

## Worked Example

One cost item: integration, 120,000 EGP one-time and 5,000 EGP per month. Monthly benefit: 15,000 EGP. Horizon: 36 months.

| Metric | Calculation | Result |
|--------|-------------|--------|
| Payback | 120,000 / (15,000 − 5,000) | 12.0 months |
| First-year ROI | (15,000 − 5,000) × 12 / 120,000 × 100 | 100.0 % |
| TCO | 120,000 + 5,000 × 36 | 300,000 EGP |

The same numbers are pinned in `tests/test_agents/test_financial_agent.py`.

---

## Data Model

`FinancialFinding` (in `src/agents/financial.py`) is a subclass of `AgentFinding`. **It keeps the shared fields and adds only the financial ones.** So the blackboard, the state, the API, and structured output all work with it without changes.

| Field | Type | Who fills it |
|-------|------|--------------|
| `costs` | `list[CostItem]` (`item`, `one_time_egp`, `monthly_egp`, all ≥ 0) | LLM |
| `monthly_benefit_egp` | `float \| None` (≥ 0) | LLM |
| `horizon_months` | `int` (> 0, default 36) | LLM, or the default |
| `payback_months` | `float \| None` | Code (`compute_financials`) |
| `roi_percentage` | `float \| None` (may be negative) | Code (`compute_financials`) |
| `tco_egp` | `float \| None` | Code (`compute_financials`) |

`key_figures()` turns these fields into short text (one-time cost, monthly cost, benefit, payback, ROI, TCO). The reporter puts them in the "## Key numbers" section of the report, so these numbers never pass through the LLM.
