"""Validation / Critic agent.

Goal: check the findings before the report is written.

Responsibilities (proposal §5 and §12):
- Check evidence behind each important claim.
- Find contradictions between agents.
- Re-check calculations.
- Surface missing or hidden assumptions and check completeness.
- Name the agents that must redo their work in `revision_requests`.
  The workflow sends work back to them (up to `max_revisions` times,
  set in `config/tasks.yaml`).

Output: a `ValidationResult`.
"""

# [CHANGE] Implemented `ValidatorAgent` using `structured_output(self.llm, ValidationResult)`
# with compact full-finding serialization and deterministic completeness/evidence checks.

import json

from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.agents.request import format_request, idea_sections
from src.memory import blackboard
from src.orchestrator.events import EventKind, emit
from src.orchestrator.state import AgentFinding, FeasibilityState, FindingStatus, ValidationResult
from src.utils.llm import structured_output
from src.utils.post_processing import ANALYST_ORDER, dedupe_strings, serialize_finding


class ValidatorAgent(BaseAgent):
    output_type = ValidationResult

    def analyze(self, state: FeasibilityState) -> ValidationResult:
        findings = blackboard.read_findings(state)
        emit(EventKind.LLM_CALLED, self.name, purpose="validation")
        result = structured_output(self.llm, self.output_type).invoke(
            [SystemMessage(self.system_prompt), HumanMessage(self._request(state, findings))]
        )
        return _finalize_validation(result, findings=findings)

    def _request(self, state: FeasibilityState, findings: dict[str, AgentFinding]) -> str:
        sections = idea_sections(state["idea"])
        brief = blackboard.read_brief(state, self.name)
        if brief:
            sections["Your brief from the supervisor"] = brief
        sections["Findings to validate"] = "\n\n".join(
            f"### {name}\n{serialize_finding(findings[name])}"
            for name in ANALYST_ORDER
            if name in findings
        ) or "None."
        missing = [name for name in ANALYST_ORDER if name not in findings]
        if missing:
            sections["Missing analysts"] = ", ".join(missing)
        sections["Revision round"] = str(blackboard.read_revision_count(state))
        return format_request(sections)


def _finalize_validation(
    result: ValidationResult,
    *,
    findings: dict[str, AgentFinding],
) -> ValidationResult:
    """Enforce valid revision targets and deterministic completeness/evidence checks."""
    issues = dedupe_strings(result.issues)
    valid_targets = set(ANALYST_ORDER)
    revision_requests = [
        name for name in dedupe_strings(result.revision_requests) if name in valid_targets
    ]

    # [CHANGE] Deterministic strict checks: missing analyst, non-DONE status, or empty evidence.
    for name in ANALYST_ORDER:
        finding = findings.get(name)
        if finding is None:
            issues = dedupe_strings([*issues, f"[{name}] Missing finding from '{name}'."])
            if name not in revision_requests:
                revision_requests.append(name)
        elif finding.status != FindingStatus.DONE:
            issues = dedupe_strings([*issues, f"[{name}] Agent '{name}' did not complete (status: {finding.status})."])
            if name not in revision_requests:
                revision_requests.append(name)
        elif not finding.evidence:
            issues = dedupe_strings([*issues, f"[{name}] Agent '{name}' provided no supporting evidence."])
            if name not in revision_requests:
                revision_requests.append(name)

    approved = result.approved and not revision_requests and not issues
    if approved:
        revision_requests = []

    summary = result.summary.strip() or (
        "All findings validated." if approved else "Validation found issues requiring revision."
    )
    return result.model_copy(
        update={
            "approved": approved,
            "summary": summary,
            "issues": issues,
            "revision_requests": revision_requests,
        }
    )
