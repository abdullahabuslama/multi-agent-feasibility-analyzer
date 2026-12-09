"""Report Writer agent.

Goal: turn the validated analyst findings (`technical`, `financial`, `competitor`,
and `risk`) into the final feasibility report.

Responsibilities (proposal §12 and §18):
- Executive summary and transparent recommendation (e.g. "Proceed with pilot").
- Detailed findings from the four feasibility analysts.
- Key assumptions, evidence, and any unresolved validation/missing-agent gaps.

Output: a `FinalReport` containing `markdown`.
"""

# [CHANGE] Implemented `ReporterAgent` using `structured_output(self.llm, FinalReport)`
# over the four analyst findings and validation state, without modifying `BaseAgent`.

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.agents.request import format_request, idea_sections
from src.memory import blackboard
from src.orchestrator.events import EventKind, emit
from src.orchestrator.state import AgentFinding, FeasibilityState, FinalReport
from src.utils.llm import structured_output
from src.utils.post_processing import ANALYST_ORDER, serialize_finding

_REPORT_HEADING = "# Feasibility report"


class ReporterAgent(BaseAgent):
    output_type = FinalReport

    def analyze(self, state: FeasibilityState) -> FinalReport:
        findings = _ordered_analyst_findings(blackboard.read_findings(state))
        if not findings:
            return FinalReport(
                markdown=(
                    f"{_REPORT_HEADING}\n\n"
                    f"**Idea:** {state['idea'].idea}\n\n"
                    "No analyst findings were available to generate a feasibility report.\n"
                )
            )

        emit(EventKind.LLM_CALLED, self.name, purpose="final_report")
        report = structured_output(self.llm, self.output_type).invoke(
            [SystemMessage(self.system_prompt), HumanMessage(self._request(state, findings))]
        )
        return _finalize_report(report)

    def _request(self, state: FeasibilityState, findings: dict[str, AgentFinding]) -> str:
        """Build a compact, token-efficient request from the idea, analysts, and validation."""
        sections = idea_sections(state["idea"])
        brief = blackboard.read_brief(state, self.name)
        if brief:
            sections["Your brief from the supervisor"] = brief

        missing = [name for name in ANALYST_ORDER if name not in findings]
        if missing:
            sections["Missing analysts"] = ", ".join(missing)

        # [CHANGE] Serialize each analyst finding compactly (skipping None and empty lists/strings)
        # while preserving subclass fields (e.g., TechnicalFinding fields).
        sections["Analyst findings"] = "\n\n".join(
            f"### {name}\n{serialize_finding(finding)}" for name, finding in findings.items()
        )

        validation = blackboard.read_validation(state)
        if validation is not None:
            val_payload: dict[str, Any] = {
                "approved": validation.approved,
                "revision_count": blackboard.read_revision_count(state),
                "summary": validation.summary,
            }
            if validation.issues:
                val_payload["issues"] = validation.issues
            if validation.revision_requests:
                val_payload["revision_requests"] = validation.revision_requests
            sections["Validation status"] = json.dumps(val_payload, ensure_ascii=False)

        if self.task:
            sections["Expected output"] = self.task.expected_output

        return format_request(sections)


def _ordered_analyst_findings(findings: dict[str, AgentFinding]) -> dict[str, AgentFinding]:
    """Return findings for the four feasibility analysts in a deterministic order."""
    ordered: dict[str, AgentFinding] = {}
    for name in ANALYST_ORDER:
        if name in findings:
            ordered[name] = findings[name]
    return ordered


def _finalize_report(report: FinalReport) -> FinalReport:
    """Ensure the returned markdown is non-empty and starts with the expected report heading."""
    markdown = report.markdown.strip()
    if not markdown:
        return FinalReport(markdown=f"{_REPORT_HEADING}\n\nNo report content was generated.")
    if not markdown.startswith(_REPORT_HEADING):
        markdown = f"{_REPORT_HEADING}\n\n{markdown}"
    return report.model_copy(update={"markdown": markdown})
