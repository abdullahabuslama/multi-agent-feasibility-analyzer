"""App-wide settings and the loaders for the two YAML config files.

Values come from environment variables or the `.env` file in the project
root. Every other module asks this file for configuration, so there is one
place to look when a value seems wrong.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

import os

import yaml
from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from config.models import AgentConfig, TasksConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
PROMPTS_DIR = PROJECT_ROOT / "src" / "prompts"
ENV_FILE = PROJECT_ROOT / ".env"

# The environment variable that holds each provider's first API key.
# Extra keys use the same name with `_2`, `_3`, ... (see `api_keys`).
# A new provider is one line here.
PROVIDER_KEY_ENV = {
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "exa": "EXA_API_KEY",
}


class Settings(BaseSettings):
    """Typed view of the environment. Field names match `.env.example`."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    llm_provider: str = "groq"
    llm_model: str = "openai/gpt-oss-120b"
    # Comma-separated models to fall back to, on the same provider, when
    # LLM_MODEL is rate limited on every key (e.g. its daily limit is used).
    llm_fallback_models: str = ""

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    qdrant_url: str = ""
    qdrant_api_key: str = ""
    qdrant_path: Path = Path(".qdrant")
    qdrant_collection: str = "company_knowledge"

    knowledge_base_dir: Path = Path("data/knowledge_base")

    runs_db_path: Path = Path(".runs/runs.sqlite")
    # How many analyses may run at the same time. Each run spends the shared
    # API keys, and parallel runs share their rate limits.
    max_concurrent_runs: int = Field(default=1, ge=1)

    log_level: str = "INFO"

    @property
    def fallback_models(self) -> list[str]:
        return [name.strip() for name in self.llm_fallback_models.split(",") if name.strip()]

    @field_validator("qdrant_path", "knowledge_base_dir", "runs_db_path")
    @classmethod
    def _relative_to_project_root(cls, path: Path) -> Path:
        # Relative paths in `.env` mean "from the project root",
        # whatever folder the app is started from.
        return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache
def get_settings() -> Settings:
    # Provider SDKs (Groq, OpenAI, ...) read their API key from the
    # environment themselves, so the `.env` values are also exported there.
    load_dotenv(ENV_FILE)
    return Settings()


def api_keys(provider: str) -> list[str]:
    """Every API key set for `provider`, in order: `NAME`, `NAME_2`, `NAME_3`, ...

    The scan stops at the first missing number, and empty values are
    skipped. With only `NAME` set this is one key, as before key pools.
    """
    get_settings()  # makes sure `.env` is loaded into the environment
    base_name = key_env_name(provider)
    keys: list[str] = []
    for number in range(1, 100):
        name = base_name if number == 1 else f"{base_name}_{number}"
        if name not in os.environ:
            break
        value = os.environ[name].strip()
        if value:
            keys.append(value)
    return keys


def key_env_name(provider: str) -> str:
    """The environment variable of `provider`'s first key, e.g. GROQ_API_KEY."""
    try:
        return PROVIDER_KEY_ENV[provider.lower()]
    except KeyError:
        raise KeyError(
            f"No API key variable is declared for provider '{provider}'. "
            f"Add it to PROVIDER_KEY_ENV in config/settings.py."
        ) from None


@lru_cache
def load_agents_config() -> dict[str, AgentConfig]:
    """Agent definitions from `config/agents.yaml`, keyed by agent name."""
    return {name: AgentConfig(**entry) for name, entry in _read_yaml("agents.yaml").items()}


@lru_cache
def load_tasks_config() -> TasksConfig:
    """Workflow and task definitions from `config/tasks.yaml`.

    Also checks that every agent the workflow or the scoring weights name is
    declared in `config/agents.yaml`, because the two files are edited separately.
    """
    config = TasksConfig(**_read_yaml("tasks.yaml"))
    workflow = config.workflow
    named = {workflow.entry, *workflow.agents, *config.scoring.weights}
    undeclared = sorted(named - set(load_agents_config()))
    if undeclared:
        raise ValueError(f"tasks.yaml uses agents not declared in agents.yaml: {undeclared}.")
    return config


def _read_yaml(file_name: str) -> dict[str, Any]:
    with open(CONFIG_DIR / file_name, encoding="utf-8") as file:
        return yaml.safe_load(file)
