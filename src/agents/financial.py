"""Financial Analysis agent.

Goal: decide if the idea makes economic sense under explicit assumptions.

Responsibilities (proposal §7):
- Estimate the initial implementation cost.
- Estimate recurring infrastructure, API, maintenance, and training cost.
- Estimate expected savings or revenue.
- Calculate ROI, payback period, and total cost of ownership.
- Show which assumptions have the largest effect on the result.

All important arithmetic must be done by deterministic code, not by the LLM.

Output: a FinancialFinding with cost breakdown, benefit estimate,
ROI, payback period, assumptions, and evidence.

Inherits from AgentFinding to retain: agent, status, summary, score,
assumptions, evidence. Adds financial-specific fields for machine-readable
consumption by the reporter and dashboard.
"""

from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent
from src.orchestrator.state import AgentFinding, Evidence, FindingStatus


class CostItem(BaseModel):
    """A single cost item with one-time and recurring components in EGP."""
    item: str = Field(description="Name/description of the cost item")
    one_time_egp: float = Field(
        default=0, ge=0, description="One-time cost in Egyptian pounds")
    monthly_egp: float = Field(
        default=0, ge=0, description="Recurring monthly cost in Egyptian pounds")


class FinancialFinding(AgentFinding):
    """Extended finding for financial agent with detailed cost/benefit analysis.

    Inherits from AgentFinding to retain: agent, status, summary, score,
    assumptions, evidence. Adds financial-specific fields for machine-readable
    consumption by the reporter and dashboard.
    """

    costs: list[CostItem] = Field(
        default_factory=list,
        description="List of cost items (one-time and recurring) in EGP")

    monthly_benefit_egp: float | None = Field(
        default=None,
        ge=0,
        description="Expected monthly benefit/savings in Egyptian pounds")

    payback_months: float | None = Field(
        default=None,
        ge=0,
        description="Payback period in months (initial net investment / net monthly benefit)")

    roi_percentage: float | None = Field(
        default=None,
        ge=0,
        description="Return on investment as a percentage (net profit / total cost * 100)")


def payback_months(finding: FinancialFinding) -> float | None:
    """Calculate payback period from cost/benefit data (deterministic, no LLM)."""
    one_time = sum(cost.one_time_egp for cost in finding.costs)
    monthly_cost = sum(cost.monthly_egp for cost in finding.costs)
    net_monthly = (finding.monthly_benefit_egp or 0) - monthly_cost
    return round(one_time / net_monthly, 1) if net_monthly > 0 else None


def roi_percentage(finding: FinancialFinding) -> float | None:
    """Calculate ROI percentage from cost/benefit data (deterministic, no LLM)."""
    one_time = sum(cost.one_time_egp for cost in finding.costs)
    monthly_cost = sum(cost.monthly_egp for cost in finding.costs)
    monthly_benefit = finding.monthly_benefit_egp or 0
    annual_net = (monthly_benefit - monthly_cost) * 12
    total_cost = one_time
    if total_cost > 0:
        return round(annual_net / total_cost * 100, 1)
    return None


class FinancialAgent(AnalystAgent):
    """Financial analysis agent that evaluates economic feasibility."""

    output_type = FinancialFinding

    def analyze(self, state) -> FinancialFinding:
        """Run analysis and compute deterministic financial fields in Python."""
        finding = super().analyze(state)
        # Compute deterministic fields in Python (avoid LLM math hallucinations)
        finding = finding.model_copy(
            update={
                "payback_months": payback_months(finding),
                "roi_percentage": roi_percentage(finding),
            }
        )
        return finding
