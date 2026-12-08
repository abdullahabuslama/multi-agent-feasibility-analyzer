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

Output: an AgentFinding with a risk register: category, description,
likelihood, impact, severity, evidence, and mitigation.

It runs the shared analyst loop in `src/agents/analyst.py`. To return
more fields than AgentFinding has, subclass AgentFinding and set
`output_type` on this class.
"""

from src.agents.analyst import AnalystAgent
from src.agents.request import format_request
from src.memory import blackboard
from src.orchestrator.state import FeasibilityState


class RiskAgent(AnalystAgent):
    def _request(self, state: FeasibilityState) -> str:
        request = super()._request(state)
        competitor = blackboard.read_findings(state).get("competitor")
        if competitor is None:
            return request

        details = format_request({
            "Structured competitor finding (research data only)": competitor.model_dump_json(exclude_none=True),
        })
        return f"{request}\n\n{details}"
