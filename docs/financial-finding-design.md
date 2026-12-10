# FinancialFinding Design Document

## Decision: Inherit from `AgentFinding`

`FinancialFinding` should inherit from `AgentFinding` (not create a new base class).

**Rationale:**
1. Blackboard compatibility - `_write_finding()` registry supports subclasses
2. State model compatibility - `FeasibilityState.findings` typed as `AgentFinding`
3. Structured output utility works with subclasses
4. Minimal footprint - avoids duplicating existing fields (agent, status, summary, score, assumptions, evidence)
5. Existing pattern - all other agents (TechnicalFinding, CompetitorFinding, RiskFinding) follow subclass pattern

## Recommended Implementation

### 1. Create `FinancialFinding` in `src/agents/financial.py`

```python
from pydantic import BaseModel, Field
from src.agents.analyst import AnalystAgent
from src.orchestrator.state import AgentFinding, Evidence, FindingStatus

class CostItem(BaseModel):
    item: str = Field(description="Name/description of cost item")
    one_time_egp: float = Field(default=0, ge=0, description="One-time cost in EGP")
    monthly_egp: float = Field(default=0, ge=0, description="Recurring monthly cost in EGP")

class FinancialFinding(AgentFinding):
    """Extended finding for financial agent."""
    costs: list[CostItem] = Field(default_factory=list,
        description="List of cost items in EGP")
    monthly_benefit_egp: float | None = Field(
        default=None, ge=0,
        description="Expected monthly benefit/savings in EGP")
    payback_months: float | None = Field(
        default=None, ge=0,
        description="Payback period in months")
    roi_percentage: float | None = Field(
        default=None, ge=0,
        description="ROI as a percentage")
```

### 2. Update `FinancialAgent`

```python
class FinancialAgent(AnalystAgent):
    output_type = FinancialFinding

    def analyze(self, state: FeasibilityState) -> FinancialFinding:
        finding = super().analyze(state)
        finding = finding.model_copy(
            update={
                "payback_months": payback_months(finding),
                "roi_percentage": roi_percentage(finding),
            }
        )
        return finding
```