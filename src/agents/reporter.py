"""Report Writer agent.

Goal: turn the validated analyst findings (`technical`, `financial`, `competitor`,
and `risk`) into the final feasibility report.

Responsibilities (proposal §12 and §18):
- Executive summary and transparent recommendation (e.g. "Proceed with pilot").
- Detailed findings from the four feasibility analysts.
- Key assumptions, evidence, and any unresolved validation/missing-agent gaps.

Output: a `FinalReport` with the `markdown` report and the weighted overall
score. The "Key numbers" section at the top of the report (scores, costs,
ROI) is written by code from the findings, so those numbers never pass
through the LLM.
"""

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from src.agents.base import BaseAgent
from src.agents.request import format_request, idea_sections
from src.memory import blackboard
from src.orchestrator.events import EventKind, emit
from src.orchestrator.scoring import FeasibilityScore, score_findings
from src.orchestrator.state import AgentFinding, FeasibilityState, FinalReport, FindingStatus
from src.utils.llm import structured_output
from src.utils.post_processing import ANALYST_ORDER, serialize_finding

_REPORT_HEADING = "# Feasibility report"


class ReportDraft(BaseModel):
    """What the LLM writes: only the Markdown. The scores are added by code."""

    markdown: str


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

        score = score_findings(findings)
        emit(EventKind.LLM_CALLED, self.name, purpose="final_report")
        draft = structured_output(self.llm, ReportDraft).invoke(
            [SystemMessage(self.system_prompt), HumanMessage(self._request(state, findings, score))]
        )
        return _finalize_report(draft, findings, score)

    def _request(
        self, state: FeasibilityState, findings: dict[str, AgentFinding], score: FeasibilityScore
    ) -> str:
        """Build a compact, token-efficient request from the idea, analysts, and validation."""
        sections = idea_sections(state["idea"])
        brief = blackboard.read_brief(state, self.name)
        if brief:
            sections["Your brief from the supervisor"] = brief

        missing = [name for name in ANALYST_ORDER if name not in findings]
        if missing:
            sections["Missing analysts"] = ", ".join(missing)

        # Each finding compactly (no None or empty fields), with its subclass fields.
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

        if score.overall is not None:
            # Computed by code. The report shows it in its own section, so the
            # LLM only has to keep its recommendation consistent with it.
            sections["Overall feasibility score (computed, 0-10)"] = str(score.overall)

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


def _finalize_report(
    draft: ReportDraft, findings: dict[str, AgentFinding], score: FeasibilityScore
) -> FinalReport:
    """Start the report with one heading and the code-written "Key numbers", and attach the score."""
    markdown = draft.markdown.strip() or "No report content was generated."
    if not markdown.startswith("# "):  # the LLM's own title, whatever its wording, is kept
        markdown = f"{_REPORT_HEADING}\n\n{markdown}"
    heading, _, body = markdown.partition("\n")
    markdown = f"{heading}\n\n{_key_numbers(findings, score)}\n{body.strip()}\n"
    return FinalReport(markdown=markdown, overall_score=score.overall, component_scores=score.components)


def _key_numbers(findings: dict[str, AgentFinding], score: FeasibilityScore) -> str:
    """The "Key numbers" section: the weighted score, then each analyst's headline figures."""
    overall = f"**{score.overall} / 10**" if score.overall is not None else "not available"
    rows = [f"| Overall feasibility score | {overall} |"]
    rows += [f"| {name.capitalize()} score | {value} / 10 |" for name, value in score.components.items()]
    for finding in findings.values():
        if finding.status != FindingStatus.DONE:
            continue  # a failed finding has no numbers worth showing
        rows += [f"| {label} | {value} |" for label, value in finding.key_figures().items()]
    lines = ["## Key numbers", "", "| Measure | Value |", "|---|---|", *rows, ""]
    if score.missing:
        lines += [f"_Not in the overall score (failed or no score): {', '.join(score.missing)}._", ""]
    return "\n".join(lines)
