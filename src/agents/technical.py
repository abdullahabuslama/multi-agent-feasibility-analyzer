"""Technical Feasibility agent.

Goal: decide if the company can realistically build the idea.

Responsibilities (proposal §6):
- Identify required technologies and infrastructure.
- Check dependencies on existing systems and APIs.
- Identify data requirements and security constraints (engineering/policy
  constraints the build must satisfy; probability/impact risk scoring and
  mitigations belong to the Risk agent).
- Estimate implementation complexity and major technical dependencies.
- Surface missing technical information that needs more investigation.

Output: a `TechnicalFinding` (subclass of `AgentFinding`) with verdict,
complexity, requirements, dependencies, data requirements, security constraints,
missing information, key assumptions, evidence, and feasibility score (0–10).
"""

# [CHANGE] Added structured output models, research-message inspection, source
# grounding checks, and deterministic post-processing for edge cases while
# leaving parent classes (`BaseAgent`, `AnalystAgent`) unmodified.

from dataclasses import dataclass, field
from enum import StrEnum
import re
from typing import Literal

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent, FINAL_ANSWER_REQUEST
from src.orchestrator.events import EventKind, emit
from src.orchestrator.state import AgentFinding, Evidence, FeasibilityState, FindingStatus
from src.utils.llm import structured_output

# [CHANGE] Matches `[source: ...]` prefixes emitted by `search_company_docs` and `web_search`.
_SOURCE_TAG_RE = re.compile(r"^\[source:\s*([^\]]+)\]", re.MULTILINE)
_NO_RESULTS_MARKERS = ("No matching company documents found.", "No matching web pages found.")
_TOOL_FAILURE_PREFIXES = ("The tool failed:", "There is no tool named")
Technical_specific_final_request = """
Now produce the complete finding.
- Evidence: Do not leave evidence empty when retrieved sources support your claims.
Return all required fields in the structured output.
"""

class FeasibilityVerdict(StrEnum):
    """High-level technical feasibility classification."""

    FEASIBLE = "feasible"
    FEASIBLE_WITH_CONSTRAINTS = "feasible_with_constraints"
    NEEDS_INVESTIGATION = "needs_investigation"
    NOT_FEASIBLE = "not_feasible"


class ImplementationComplexity(StrEnum):
    """Relative engineering effort and architectural complexity."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    VERY_HIGH = "very_high"


class SystemDependency(BaseModel):
    """An internal company system, API, or external service impacted by the idea."""

    system_or_api: str = Field(description="Name of the internal system, API, or external service.")
    access_type: Literal["read", "write", "new_integration", "config_only", "unknown"] = Field(
        default="unknown",
        description="Kind of integration or change needed.",
    )
    notes: str = Field(
        default="",
        description="Relevant constraints (rate limits, team reviews, batch vs real-time sync, tech debt).",
    )


# [CHANGE] Added `TechnicalFinding` subclassing `AgentFinding` so all technical-specific
# fields are structured, validated, stored on the blackboard, and exposed by the API/UI.
class TechnicalFinding(AgentFinding):
    """Structured output of the Technical Feasibility agent."""

    feasibility_verdict: FeasibilityVerdict = Field(
        default=FeasibilityVerdict.NEEDS_INVESTIGATION,
        description="Overall technical feasibility verdict based on the company's stack and constraints.",
    )
    complexity: ImplementationComplexity = Field(
        default=ImplementationComplexity.MEDIUM,
        description="Estimated implementation complexity for the company's engineering team.",
    )
    requirements: list[str] = Field(
        default_factory=list,
        description="Required technologies, infrastructure, services, or engineering skills.",
    )
    dependencies: list[SystemDependency] = Field(
        default_factory=list,
        description="Existing company systems, internal APIs, or external integrations involved.",
    )
    data_requirements: list[str] = Field(
        default_factory=list,
        description="Data sources, freshness (real-time vs batch), volume, and retention needs.",
    )
    # [CHANGE] Explicitly scoped to technical/engineering build constraints (not risk scoring).
    security_constraints: list[str] = Field(
        default_factory=list,
        description=(
            "Hard technical security and policy requirements the build must satisfy "
            "(e.g., data residency, PII masking, auth/OAuth, latency budgets, security/vendor reviews). "
            "Do not score risks or propose risk mitigations here; that is the Risk agent's role."
        ),
    )
    missing_information: list[str] = Field(
        default_factory=list,
        description="Open technical questions or missing facts that require engineering discovery.",
    )

    evidence: list[Evidence] 

@dataclass
class _ResearchSummary:
    """Facts observed deterministically from tool messages produced during `_research`."""

    tool_calls: int = 0
    observed_sources: set[str] = field(default_factory=set)
    failed_tools: list[str] = field(default_factory=list)
    empty_queries: int = 0


# [CHANGE] Implemented `TechnicalAgent` with custom `output_type` and deterministic
# verification/post-processing around the inherited `_request` and `_research` helpers.
class TechnicalAgent(AnalystAgent):
    output_type = TechnicalFinding

    def analyze(self, state: FeasibilityState) -> TechnicalFinding:
        messages = self._research([SystemMessage(self.system_prompt), HumanMessage(self._request(state))])
        research_summary = _inspect_research_messages(messages)

        emit(EventKind.LLM_CALLED, self.name, purpose="final_answer")
        finding = structured_output(self.llm, self.output_type).invoke(
            [*messages, HumanMessage(Technical_specific_final_request)]
        )

        return _finalize_finding(finding, agent_name=self.name, has_tools=bool(self.tools), research=research_summary)


def _inspect_research_messages(messages: list[BaseMessage]) -> _ResearchSummary:
    """Extract retrieved sources and tool failures from the `_research` message history."""
    summary = _ResearchSummary()
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        summary.tool_calls += 1
        text = str(message.content)
        if text.startswith(_TOOL_FAILURE_PREFIXES):
            summary.failed_tools.append(text.splitlines()[0])
            continue
        if text.strip() in _NO_RESULTS_MARKERS:
            summary.empty_queries += 1
            continue
        for match in _SOURCE_TAG_RE.finditer(text):
            summary.observed_sources.add(match.group(1).strip())
    return summary


def _finalize_finding(
    finding: TechnicalFinding,
    *,
    agent_name: str,
    has_tools: bool,
    research: _ResearchSummary,
) -> TechnicalFinding:
    """Normalize lists, verify evidence provenance, and record tool/discovery gaps."""
    requirements = _dedupe_strings(finding.requirements)
    data_requirements = _dedupe_strings(finding.data_requirements)
    security_constraints = _dedupe_strings(finding.security_constraints)
    assumptions = _dedupe_strings(finding.assumptions)
    missing_information = _dedupe_strings(finding.missing_information)
    dependencies = _dedupe_dependencies(finding.dependencies)
    evidence, unverified_sources = _verify_evidence(finding.evidence, research.observed_sources)

    # [CHANGE] Surface unverified citations, failed tool lookups, or missing evidence
    # explicitly in `missing_information` instead of silently trusting ungrounded claims.
    for source in unverified_sources:
        missing_information = _append_unique(
            missing_information,
            f"Cited source '{source}' was not returned by tool outputs and requires manual verification.",
        )
    if research.failed_tools:
        missing_information = _append_unique(
            missing_information,
            f"Some technical lookups failed during research ({'; '.join(_dedupe_strings(research.failed_tools))}).",
        )
    if has_tools and research.tool_calls > 0 and not research.observed_sources and not evidence:
        missing_information = _append_unique(
            missing_information,
            "No internal documents or external web sources matched the technical queries; verify architecture and vendor specs manually.",
        )
    elif has_tools and not evidence:
        missing_information = _append_unique(
            missing_information,
            "No supporting technical evidence was cited; confirm claims against company docs and vendor specs.",
        )

    score = round(finding.score, 1) if finding.score is not None else None
    summary = finding.summary.strip() or "Technical feasibility analysis completed with missing summary."

    return finding.model_copy(
        update={
            "agent": agent_name,
            "status": FindingStatus.DONE,
            "summary": summary,
            "score": score,
            "requirements": requirements,
            "dependencies": dependencies,
            "data_requirements": data_requirements,
            "security_constraints": security_constraints,
            "assumptions": assumptions,
            "missing_information": missing_information,
            "evidence": evidence,
        }
    )


def _verify_evidence(
    items: list[Evidence],
    observed_sources: set[str],
) -> tuple[list[Evidence], list[str]]:
    """Deduplicate evidence and flag citations absent from tool `[source: ...]` outputs."""
    deduped: list[Evidence] = []
    seen: set[tuple[str, str]] = set()
    unverified: list[str] = []

    for item in items:
        source = item.source.strip()
        snippet = item.snippet.strip()
        if not source or not snippet:
            continue
        key = (source, snippet)
        if key in seen:
            continue
        seen.add(key)

        # Only enforce source matching when tools actually produced `[source: ...]` tags.
        if observed_sources and not _matches_observed_source(source, observed_sources):
            unverified.append(source)
            continue
        deduped.append(Evidence(source=source, snippet=snippet))

    return deduped, _dedupe_strings(unverified)


def _matches_observed_source(source: str, observed_sources: set[str]) -> bool:
    normalized = source.lower()
    return any(
        obs.lower() == normalized or obs.lower() in normalized or normalized in obs.lower()
        for obs in observed_sources
    )


def _dedupe_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = value.strip()
        if not cleaned or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        result.append(cleaned)
    return result


def _append_unique(values: list[str], item: str) -> list[str]:
    return _dedupe_strings([*values, item])


def _dedupe_dependencies(dependencies: list[SystemDependency]) -> list[SystemDependency]:
    result: list[SystemDependency] = []
    seen: set[tuple[str, str]] = set()
    for dep in dependencies:
        name = dep.system_or_api.strip()
        if not name:
            continue
        key = (name.lower(), dep.access_type)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            SystemDependency(
                system_or_api=name,
                access_type=dep.access_type,
                notes=dep.notes.strip(),
            )
        )
    return result
