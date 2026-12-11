"""Risk Analysis agent.

Goal: find the material risks and estimate their severity before
implementation. Runs after the technical, financial, and competitor
agents, so it can use their findings (`blackboard.read_findings`).

Responsibilities (proposal §9):
- Analyse technical, financial, operational, security, privacy,
  legal/compliance, AI, and market risks.
- Use the other agents' findings as risk inputs.
- Score probability and impact.
- Suggest mitigation strategies.
- Identify risks that depend on unresolved assumptions.

Output: a `RiskFinding` (subclass of `AgentFinding`) with `risk_register`,
`overall_risk_level`, `assumption_driven_risks`, `assumptions`, `evidence`,
and `score` (0–10, where higher = lower / more manageable risk).
"""

from enum import StrEnum

from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent
from src.agents.request import format_request
from src.memory import blackboard
from src.orchestrator.state import AgentFinding, FeasibilityState, FindingStatus
from src.utils.post_processing import dedupe_strings, extract_observed_sources, serialize_finding, verify_evidence


class RiskCategory(StrEnum):
    """Supported risk domains for the risk register."""

    TECHNICAL = "technical"
    FINANCIAL = "financial"
    OPERATIONAL = "operational"
    SECURITY = "security"
    PRIVACY = "privacy"
    LEGAL_COMPLIANCE = "legal_compliance"
    AI = "ai"
    MARKET = "market"


class RiskLevel(StrEnum):
    """Qualitative likelihood, impact, and severity scale."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Severity = likelihood x impact (proposal: "probability x impact with set
# thresholds"). Each level counts 1-4; the product (1-16) is read against
# these upper bounds, lowest first. Example: high (3) x high (3) = 9 -> critical.
_LEVEL_POINTS = {RiskLevel.LOW: 1, RiskLevel.MEDIUM: 2, RiskLevel.HIGH: 3, RiskLevel.CRITICAL: 4}
SEVERITY_THRESHOLDS = (
    (2, RiskLevel.LOW),
    (4, RiskLevel.MEDIUM),
    (8, RiskLevel.HIGH),
    (16, RiskLevel.CRITICAL),
)


def severity_of(likelihood: RiskLevel, impact: RiskLevel) -> RiskLevel:
    """The severity for a likelihood and an impact, from SEVERITY_THRESHOLDS."""
    points = _LEVEL_POINTS[likelihood] * _LEVEL_POINTS[impact]
    return next(level for upper_bound, level in SEVERITY_THRESHOLDS if points <= upper_bound)


class RiskItem(BaseModel):
    """One entry in the risk register."""

    category: RiskCategory = Field(description="Risk domain.")
    description: str = Field(description="Concise description of the risk and its trigger.")
    likelihood: RiskLevel = Field(description="Probability of occurrence.")
    impact: RiskLevel = Field(description="Business or technical impact if it occurs.")
    severity: RiskLevel = Field(
        default=RiskLevel.LOW,
        description="Computed by code from likelihood and impact; any value given here is replaced.",
    )
    mitigation: str = Field(description="Concrete mitigation action.")
    related_assumption: str = Field(
        default="",
        description="Unconfirmed assumption this risk depends on, if any.",
    )


class RiskFinding(AgentFinding):
    """Structured output of the Risk Analysis agent."""

    overall_risk_level: RiskLevel = Field(
        default=RiskLevel.MEDIUM,
        description="Overall risk level across all categories.",
    )
    risk_register: list[RiskItem] = Field(
        default_factory=list,
        description="Material risks scored by likelihood, impact, and severity with mitigations.",
    )


class RiskAgent(AnalystAgent):
    output_type = RiskFinding

    def _request(self, state: FeasibilityState) -> str:
        request = super()._request(state)
        competitor = blackboard.read_findings(state).get("competitor")
        if competitor is None:
            return request
        details = format_request({
            "Structured competitor finding": serialize_finding(competitor),
        })
        return f"{request}\n\n{details}"

    def _finalize(self, finding: RiskFinding, messages: list[BaseMessage]) -> RiskFinding:
        return _finalize_finding(finding, agent_name=self.name, observed_sources=extract_observed_sources(messages))


def _finalize_finding(
    finding: RiskFinding,
    *,
    agent_name: str,
    observed_sources: set[str],
) -> RiskFinding:
    """Normalize risk items, deduplicate lists, and verify evidence provenance."""
    deduped_risks: list[RiskItem] = []
    seen_risks: set[tuple[str, str]] = set()
    for item in finding.risk_register:
        desc = item.description.strip()
        if not desc:
            continue
        key = (item.category.value, desc.lower())
        if key in seen_risks:
            continue
        seen_risks.add(key)
        deduped_risks.append(
            item.model_copy(
                update={
                    "description": desc,
                    "severity": severity_of(item.likelihood, item.impact),
                    "mitigation": item.mitigation.strip(),
                    "related_assumption": item.related_assumption.strip(),
                }
            )
        )

    # Most severe first: other agents read only the first few risks.
    deduped_risks.sort(key=lambda item: _LEVEL_POINTS[item.severity], reverse=True)

    evidence, _ = verify_evidence(finding.evidence, observed_sources)
    score = round(finding.score, 1) if finding.score is not None else None
    summary = finding.summary.strip() or "Risk analysis completed."

    return finding.model_copy(
        update={
            "agent": agent_name,
            "status": FindingStatus.DONE,
            "summary": summary,
            "score": score,
            "risk_register": deduped_risks,
            "assumptions": dedupe_strings(finding.assumptions),
            "evidence": evidence,
        }
    )
