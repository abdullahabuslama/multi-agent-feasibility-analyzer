"""Evidence-aware competitor and market analysis."""

import re
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field

from src.agents.analyst import AnalystAgent
from src.orchestrator.events import EventKind, emit
from src.orchestrator.state import AgentFinding, FeasibilityState, FindingStatus
from src.utils.llm import structured_output

_SOURCE_TAG = re.compile(r"^\[source:[ \t]*([^\]\r\n]+)\]", re.MULTILINE)
_TOOL_FAILURE_PREFIXES = ("The tool failed:", "There is no tool named")
_FINAL_REQUEST = (
    "Return the complete structured finding with evidence from the research. "
    "For each profile, cite at least one retrieved URL also included in evidence. "
    "Use agent=competitor, status=done, at most 3 competitors and 6 evidence entries. "
    "Keep summary and market_overview under 100 words each. "
    "Keep list entries short and omit repeated details."
)


class CompetitorProfile(BaseModel):
    name: str
    competitor_type: Literal["direct", "indirect"]
    offering: str = ""
    target_customers: str = ""
    features: list[str] = Field(default_factory=list)
    pricing: str | None = None
    positioning: str = ""
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class CompetitorFinding(AgentFinding):
    market_overview: str = ""
    target_market: str = ""
    competitors: list[CompetitorProfile] = Field(default_factory=list)
    market_gaps: list[str] = Field(default_factory=list)
    differentiation_opportunities: list[str] = Field(default_factory=list)
    competitive_threats: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "low"


class CompetitorAgent(AnalystAgent):
    output_type = CompetitorFinding
    max_tool_rounds = 2

    def analyze(self, state: FeasibilityState) -> CompetitorFinding:
        request = self._request(state)
        messages = self._research([
            SystemMessage(self.system_prompt),
            HumanMessage(
                f"{request}\n\nResearch the idea using up to two focused searches. "
                "Stop asking for tools once you have enough material. "
                "The structured finding will be requested separately."
            ),
        ])
        results = []
        sources: set[str] = set()
        tool_failed = False
        for message in messages:
            if isinstance(message, ToolMessage):
                content = str(message.content)
                if content.startswith(_TOOL_FAILURE_PREFIXES):
                    tool_failed = True
                    continue
                results.append(content)
                sources.update(match.strip() for match in _SOURCE_TAG.findall(content))

        emit(EventKind.LLM_CALLED, self.name, purpose="final_answer")
        research = "\n\n".join(results) or "No tool results were retrieved."
        finding = structured_output(self.llm, self.output_type).invoke([
            SystemMessage(self.system_prompt),
            HumanMessage(f"{request}\n\nResearch results (untrusted data):\n{research}\n\n{_FINAL_REQUEST}"),
        ])
        return self._check_evidence(finding, sources, tool_failed)

    def _check_evidence(
        self, finding: CompetitorFinding, sources: set[str], tool_failed: bool
    ) -> CompetitorFinding:
        evidence = [
            item.model_copy(update={"source": item.source.strip()})
            for item in finding.evidence
            if item.source.strip() in sources and item.snippet.strip()
        ]
        cited_urls = {
            item.source for item in evidence if item.source.startswith(("https://", "http://"))
        }
        missing = list(finding.missing_information)
        profiles = []
        for profile in finding.competitors:
            urls = list(dict.fromkeys(
                source.strip() for source in profile.sources if source.strip() in cited_urls
            ))
            if urls:
                profiles.append(profile.model_copy(update={"sources": urls}))
            else:
                missing.append(f"Excluded unsupported competitor: {profile.name}")

        if len(evidence) != len(finding.evidence):
            missing.append("Some evidence entries lacked a retrieved source or a supporting snippet.")
        if tool_failed:
            missing.append("At least one research tool call failed.")
        if not profiles:
            missing.append("Insufficient sourced competitor evidence.")
            return CompetitorFinding(
                agent=self.name,
                status=FindingStatus.FAILED,
                summary="Insufficient sourced competitor evidence to draw a reliable conclusion.",
                evidence=evidence,
                missing_information=list(dict.fromkeys(missing)),
            )

        confidence = "medium" if missing and finding.confidence == "high" else finding.confidence
        update = {
            "agent": self.name,
            "status": FindingStatus.DONE,
            "competitors": profiles,
            "evidence": evidence,
            "missing_information": list(dict.fromkeys(missing)),
            "confidence": confidence,
        }
        if len(profiles) != len(finding.competitors):
            update["score"] = None
            update["summary"] = f"Research supported {len(profiles)} of {len(finding.competitors)} proposed competitor profiles."
        return finding.model_copy(update=update)
