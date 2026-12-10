"""The contract every agent follows, and the factory that builds agents.

An agent is built from its entry in `config/agents.yaml`. `build_agent`
reads that entry, the system prompt file, the agent's task, and its tools,
and hands them to the agent. The agent itself reads no files and no config,
so it can also be built in a test with any prompt or tools.

Each agent implements one method, `analyze(state)`, and returns one output
model. `run(state)` is what the graph calls: it runs `analyze`, checks the
output, and posts it on the blackboard. Agents never write the state
themselves.
"""

import importlib
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from config.models import AgentConfig, TaskConfig
from config.settings import PROMPTS_DIR, load_agents_config, load_tasks_config
from src.memory import blackboard
from src.orchestrator.state import (
    AgentFinding,
    FeasibilityState,
    FinalReport,
    FindingStatus,
    ValidationResult,
)
from src.tools import resolve_tools
from src.utils.errors import ErrorCategory, ResilienceError, classify_error
from src.utils.guardrails import ensure_output
from src.utils.key_pool import current_key_slot
from src.utils.llm import get_chat_model
from src.utils.logger import get_logger

logger = get_logger(__name__)


class BaseAgent(ABC):
    """Parent class of all agents.

    Attributes ready for subclasses: `name`, `config` (its agents.yaml
    entry: role, goal, backstory, ...), `system_prompt`, `task` (its
    tasks.yaml entry, or None), `tools`, and `llm`.
    """

    # What `analyze` returns. Analysts return an AgentFinding; the supervisor,
    # validator, and reporter override this with their own model.
    output_type: ClassVar[type[BaseModel]] = AgentFinding

    def __init__(
        self,
        name: str,
        config: AgentConfig,
        system_prompt: str,
        task: TaskConfig | None,
        tools: list[BaseTool],
    ) -> None:
        self.name = name
        self.config = config
        self.system_prompt = system_prompt
        self.task = task
        self.tools = tools
        self._llm: Runnable | None = None

    @property
    def llm(self) -> Runnable:
        # Created on first use, so building the graph needs no API key.
        if self._llm is None:
            self._llm = get_chat_model(self.config.llm, self.config.key_slot)
        return self._llm

    @abstractmethod
    def analyze(self, state: FeasibilityState) -> BaseModel:
        """Do this agent's work and return an instance of `output_type`."""

    def run(self, state: FeasibilityState) -> dict[str, Any]:
        """The graph node: analyze, check, and post the result."""
        # Tools this agent calls (web search) use the same key slot as its LLM.
        slot_token = current_key_slot.set(self.config.key_slot)
        try:
            output = ensure_output(self.analyze(state), self.name, self.output_type)
        except Exception as error:
            fallback = self._fallback_on_resilience_error(error, state)
            if fallback is None:
                raise
            output = ensure_output(fallback, self.name, self.output_type)
        finally:
            current_key_slot.reset(slot_token)
        return blackboard.post(output, state)

    def _fallback_on_resilience_error(self, error: Exception, state: FeasibilityState) -> BaseModel | None:
        """Convert classified provider/output errors into graceful fallback outputs."""
        info = classify_error(error)
        if not isinstance(error, ResilienceError) and info.category == ErrorCategory.UNKNOWN:
            return None
        logger.error("Agent '%s' failed (%s): %s", self.name, info.category, error)
        if issubclass(self.output_type, AgentFinding):
            return self.output_type(
                agent=self.name,
                status=FindingStatus.FAILED,
                summary=f"Analysis failed ({info.category}): {error}",
                evidence=[],
            )
        if self.output_type is ValidationResult:
            return ValidationResult(
                approved=False,
                summary=f"Validation failed ({info.category}): {error}",
                issues=[f"[{self.name}] Validation failed: {error}"],
                revision_requests=[],
            )
        if self.output_type is FinalReport:
            findings = blackboard.read_findings(state)
            lines = "\n".join(f"- **{name}** ({f.status}): {f.summary}" for name, f in findings.items())
            return FinalReport(
                markdown=(
                    "# Feasibility report\n\n"
                    f"_Partial report: report generation failed ({error})._\n\n"
                    f"## Analyst summaries\n{lines or 'No findings available.'}\n"
                )
            )
        return None


def build_agent(name: str) -> BaseAgent:
    """Create the agent declared as `name` in `config/agents.yaml`."""
    config = load_agents_config()[name]
    module_path, class_name = config.class_path.rsplit(".", 1)
    agent_class = getattr(importlib.import_module(module_path), class_name)
    return agent_class(
        name=name,
        config=config,
        system_prompt=(PROMPTS_DIR / config.prompt_file).read_text(encoding="utf-8"),
        task=load_tasks_config().tasks.get(name),
        tools=resolve_tools(config.tools),
    )
