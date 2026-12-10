"""Financial Analysis agent.

Goal: decide if the idea makes economic sense under explicit assumptions.

Responsibilities (proposal §7):
- Estimate initial implementation cost.
- Estimate recurring infrastructure, API, maintenance, and training costs.
- Estimate expected savings or revenue.
- Calculate ROI, payback period, and total cost of ownership.
- Show which assumptions change the result the most.

The LLM finds the inputs (costs and benefit, in EGP, with sources). The
numbers built from them (payback, ROI, TCO) always come from
`compute_financials` in `src/tools/financial_calculator.py`, never from the
LLM. The same function backs the `calculate_financials` tool, so what the
agent saw while researching and what the report shows are the same.
"""

from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent
from src.orchestrator.state import AgentFinding
from src.tools.financial_calculator import DEFAULT_HORIZON_MONTHS, compute_financials
from src.utils.post_processing import extract_observed_sources, verify_evidence


class CostItem(BaseModel):
    """A single cost item with one-time and recurring components in EGP."""

    item: str = Field(description="Name/description of the cost item")
    one_time_egp: float = Field(default=0, ge=0, description="One-time cost in Egyptian pounds")
    monthly_egp: float = Field(default=0, ge=0, description="Recurring monthly cost in Egyptian pounds")


class FinancialFinding(AgentFinding):
    """The Financial agent's finding: cost and benefit inputs, and the numbers computed from them."""

    costs: list[CostItem] = Field(
        default_factory=list,
        description="List of cost items (one-time and recurring) in EGP",
    )
    monthly_benefit_egp: float | None = Field(
        default=None,
        ge=0,
        description="Expected monthly benefit/savings in Egyptian pounds",
    )
    horizon_months: int = Field(
        default=DEFAULT_HORIZON_MONTHS,
        gt=0,
        description="Period in months for the total cost of ownership",
    )
    # Filled by code from the fields above. Whatever the LLM writes here is replaced.
    payback_months: float | None = Field(
        default=None,
        ge=0,
        description="Computed by code: months until the one-time cost is paid back",
    )
    roi_percentage: float | None = Field(
        default=None,
        description="Computed by code: first-year ROI in percent; negative when the idea loses money",
    )
    tco_egp: float | None = Field(
        default=None,
        ge=0,
        description="Computed by code: total cost of ownership over horizon_months, in EGP",
    )

    def key_figures(self) -> dict[str, str]:
        one_time, monthly_cost = _cost_totals(self)
        figures = {
            "One-time cost": f"{one_time:,.0f} EGP",
            "Monthly cost": f"{monthly_cost:,.0f} EGP",
        }
        if self.monthly_benefit_egp is not None:
            figures["Monthly benefit"] = f"{self.monthly_benefit_egp:,.0f} EGP"
        figures["Payback period"] = f"{self.payback_months} months" if self.payback_months is not None else "does not pay back"
        if self.roi_percentage is not None:
            figures["First-year ROI"] = f"{self.roi_percentage}%"
        if self.tco_egp is not None:
            figures[f"TCO ({self.horizon_months} months)"] = f"{self.tco_egp:,.0f} EGP"
        return figures


class FinancialAgent(AnalystAgent):
    """Financial analysis agent that evaluates economic feasibility."""

    output_type = FinancialFinding

    def _finalize(self, finding: FinancialFinding, messages: list[BaseMessage]) -> FinancialFinding:
        finding = super()._finalize(finding, messages)
        evidence, _ = verify_evidence(finding.evidence, extract_observed_sources(messages))
        return with_computed_metrics(finding).model_copy(update={"evidence": evidence})


def with_computed_metrics(finding: FinancialFinding) -> FinancialFinding:
    """`finding` with payback, ROI, and TCO recomputed from its costs and benefit."""
    one_time, monthly_cost = _cost_totals(finding)
    metrics = compute_financials(one_time, monthly_cost, finding.monthly_benefit_egp or 0, finding.horizon_months)
    return finding.model_copy(
        update={
            "payback_months": metrics.payback_months,
            "roi_percentage": metrics.roi_percentage,
            "tco_egp": metrics.tco_egp,
        }
    )


def _cost_totals(finding: FinancialFinding) -> tuple[float, float]:
    """Sum of one-time costs and sum of monthly costs."""
    return (
        sum(cost.one_time_egp for cost in finding.costs),
        sum(cost.monthly_egp for cost in finding.costs),
    )
