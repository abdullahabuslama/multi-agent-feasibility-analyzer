"""The config models catch broken YAML at load time."""

import pytest
from pydantic import ValidationError

from config.models import AgentConfig, ScoringConfig, WorkflowConfig
from config.settings import load_agents_config, load_tasks_config

REVIEW = {"agent": "validator", "max_revisions": 2}


def test_project_config_files_load() -> None:
    workflow = load_tasks_config().workflow

    assert set(workflow.agents) <= set(load_agents_config())
    assert workflow.stages[workflow.review_stage_index] == [workflow.review.agent]


def test_review_agent_must_be_alone_in_its_stage() -> None:
    with pytest.raises(ValidationError, match="alone in its stage"):
        WorkflowConfig(entry="supervisor", stages=[["technical", "validator"]], review=REVIEW)


def test_review_agent_must_be_in_a_stage() -> None:
    with pytest.raises(ValidationError, match="not in any workflow stage"):
        WorkflowConfig(entry="supervisor", stages=[["technical"]], review=REVIEW)


def test_agent_in_two_stages_is_rejected() -> None:
    with pytest.raises(ValidationError, match="more than one workflow stage"):
        WorkflowConfig(entry="supervisor", stages=[["technical"], ["technical"], ["validator"]], review=REVIEW)


def test_misspelled_agent_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match="tool"):
        AgentConfig(class_path="x.Y", role="r", goal="g", prompt_file="p.md", tool=["web_search"])


def test_negative_key_slot_is_rejected() -> None:
    with pytest.raises(ValidationError, match="key_slot"):
        AgentConfig(class_path="x.Y", role="r", goal="g", prompt_file="p.md", key_slot=-1)


def test_parallel_agents_use_different_key_slots() -> None:
    # Agents in one stage run at the same time; sharing a key shares its rate limit.
    agents = load_agents_config()
    for stage in load_tasks_config().workflow.stages:
        slots = [agents[name].key_slot for name in stage]
        assert len(slots) == len(set(slots)), f"Stage {stage} shares a key slot: {slots}"


def test_negative_scoring_weight_is_rejected() -> None:
    with pytest.raises(ValidationError, match="negative"):
        ScoringConfig(weights={"technical": -0.1})
