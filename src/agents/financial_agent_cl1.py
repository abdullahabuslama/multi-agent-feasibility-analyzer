"""Financial Analysis agent CL1.

Goal: decide if the idea makes economic sense under explicit assumptions.
Estimates initial cost, recurring cost, expected savings, ROI, and payback
period. Runs the shared analyst loop inherited from `AnalystAgent`.
"""

from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.analyst import AnalystAgent, FINAL_ANSWER_REQUEST
from src.orchestrator.state import AgentFinding, Evidence, FeasibilityState, FindingStatus
from src.utils.llm import structured_output
from src.utils.logger import get_logger
from pydantic import BaseModel, Field

logger = get_logger(__name__)


class FinancialFindingCl1(AgentFinding):
    """Structured output of the Financial Agent CL1.

    Extends `AgentFinding` with financial-specific fields: costs, savings,
    ROI, payback period, and assumptions.
    """

    initial_cost_usd: float = Field(
        default=0.0,
        ge=0,
        description="Estimated one-time implementation cost in USD.",
    )
    recurring_cost_usd_monthly: float = Field(
        default=0.0,
        ge=0,
        description="Estimated monthly recurring infrastructure, API, and maintenance cost in USD.",
    )
    expected_savings_usd_monthly: float = Field(
        default=0.0,
        ge=0,
        description="Estimated monthly savings or revenue in USD.",
    )
    payback_period_months: float | None = Field(
        default=None,
        ge=0,
        description="Estimated months to recover the initial investment.",
    )
    roi_percentage: float | None = Field(
        default=None,
        description="Estimated return on investment as a percentage.",
    )
    assumptions: list[str] = Field(default_factory=list)
    evidence: list[Evidence]


class FinancialAgentCl1(AnalystAgent):
    """Financial Analysis agent CL1 implementation.

    Inherits the shared tool-research loop from `AnalystAgent` (up to
    `MAX_TOOL_ROUNDS` LLM tool calls, then a structured final answer).
    """

    output_type = FinancialFindingCl1

    def analyze(self, state: FeasibilityState) -> FinancialFindingCl1:
        """Run the financial analysis and return a `FinancialFindingCl1`."""
        logger.info(
            "FinancialAgentCl1 analyzing idea: %s",
            state["idea"].idea[:80],
        )

        messages = self._research(
            [
                SystemMessage(self.system_prompt),
                HumanMessage(self._request(state)),
            ]
        )

        finding = structured_output(self.llm, self.output_type).invoke(
            [*messages, HumanMessage(FINAL_ANSWER_REQUEST)]
        )

        # Agent name and status are facts, not the LLM's choice.
        return finding.model_copy(
            update={"agent": self.name, "status": FindingStatus.DONE}
        )