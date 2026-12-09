"""Shared post-processing helpers for analyst agents.

Keeps source-tag extraction, evidence provenance verification, and string
deduplication in one place so `TechnicalAgent`, `RiskAgent`, and future
analysts do not duplicate them.
"""

# [CHANGE] Extracted shared post-processing helpers from technical.py, risk.py, reporter.py, and validator.py.

import json
import re

from langchain_core.messages import BaseMessage, ToolMessage

from src.orchestrator.state import AgentFinding, Evidence

ANALYST_ORDER = ("technical", "financial", "competitor", "risk")
SOURCE_TAG_RE = re.compile(r"^\[source:\s*([^\]]+)\]", re.MULTILINE)


def extract_observed_sources(messages: list[BaseMessage]) -> set[str]:
    """Collect `[source: ...]` tags returned by tool calls during research."""
    sources: set[str] = set()
    for message in messages:
        if isinstance(message, ToolMessage):
            for match in SOURCE_TAG_RE.finditer(str(message.content)):
                sources.add(match.group(1).strip())
    return sources


def verify_evidence(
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

        if observed_sources and not _matches_observed_source(source, observed_sources):
            unverified.append(source)
            continue
        deduped.append(Evidence(source=source, snippet=snippet))

    return deduped, dedupe_strings(unverified)


def _matches_observed_source(source: str, observed_sources: set[str]) -> bool:
    normalized = source.lower()
    return any(
        obs.lower() == normalized or obs.lower() in normalized or normalized in obs.lower()
        for obs in observed_sources
    )


def dedupe_strings(values: list[str]) -> list[str]:
    """Strip whitespace, drop empty items, and deduplicate case-insensitively."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = value.strip()
        if not cleaned or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        result.append(cleaned)
    return result


def append_unique(values: list[str], item: str) -> list[str]:
    """Append `item` to `values` if not already present (case-insensitive)."""
    return dedupe_strings([*values, item])


def serialize_finding(finding: AgentFinding) -> str:
    """Dump a finding to compact JSON, omitting None and empty collections to save tokens."""
    raw = finding.model_dump(exclude_none=True)
    compact = {k: v for k, v in raw.items() if v not in ([], {}, "")}
    return json.dumps(compact, ensure_ascii=False)
