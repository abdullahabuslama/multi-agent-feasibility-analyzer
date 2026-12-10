"""The financial calculator: payback, ROI, and total cost of ownership.

LLMs are bad at arithmetic, so every financial number in a report comes
from `compute_financials`. The Financial agent calls it as a tool while it
researches, and `FinancialAgent` calls it again on the final finding. Both
use this one function, so the numbers cannot disagree.

Formulas and their assumptions: `docs/financial-calculation-methodology.md`.
"""

from dataclasses import dataclass

from src.tools.base import register_tool

DEFAULT_HORIZON_MONTHS = 36


@dataclass(frozen=True)
class FinancialMetrics:
    payback_months: float | None  # None when the idea never pays back
    roi_percentage: float | None  # first-year ROI; None without a one-time cost
    tco_egp: float  # one-time cost plus monthly cost over the horizon


def compute_financials(
    one_time_egp: float,
    monthly_cost_egp: float,
    monthly_benefit_egp: float,
    horizon_months: int = DEFAULT_HORIZON_MONTHS,
) -> FinancialMetrics:
    """Payback period, first-year ROI, and TCO, rounded to 1 decimal."""
    net_monthly = monthly_benefit_egp - monthly_cost_egp
    payback = round(one_time_egp / net_monthly, 1) if net_monthly > 0 else None
    roi = round(net_monthly * 12 / one_time_egp * 100, 1) if one_time_egp > 0 else None
    tco = round(one_time_egp + monthly_cost_egp * horizon_months, 1)
    return FinancialMetrics(payback_months=payback, roi_percentage=roi, tco_egp=tco)


@register_tool
def calculate_financials(
    one_time_cost_egp: float,
    monthly_cost_egp: float,
    monthly_benefit_egp: float,
    horizon_months: int = DEFAULT_HORIZON_MONTHS,
) -> str:
    """Calculate payback period, first-year ROI, and total cost of ownership.

    Never do this arithmetic yourself: call this tool. Give totals in EGP:
    the sum of all one-time costs, the sum of all monthly recurring costs,
    and the expected monthly savings or extra revenue. `horizon_months` is
    the period for the total cost of ownership (default 36).
    """
    metrics = compute_financials(one_time_cost_egp, monthly_cost_egp, monthly_benefit_egp, horizon_months)
    payback = f"{metrics.payback_months} months" if metrics.payback_months is not None else "never (monthly cost >= benefit)"
    roi = f"{metrics.roi_percentage}%" if metrics.roi_percentage is not None else "undefined (no one-time cost)"
    return (
        f"Net monthly benefit: {monthly_benefit_egp - monthly_cost_egp:,.1f} EGP\n"
        f"Payback period: {payback}\n"
        f"First-year ROI: {roi}\n"
        f"Total cost of ownership over {horizon_months} months: {metrics.tco_egp:,.1f} EGP"
    )
