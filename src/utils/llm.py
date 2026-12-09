"""The one place that creates chat models and asks them for structured output.

The provider and model come from `.env` (`LLM_PROVIDER`, `LLM_MODEL`).
An agent can override them, or the temperature, in its `llm:` block in
`config/agents.yaml`. Moving from Groq to another provider is a `.env`
change plus installing that provider's LangChain package.
"""

import time
from typing import Any, Callable, TypeVar

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from config.settings import get_settings
from src.utils.errors import (
    ErrorCategory,
    ProviderRetryExhaustedError,
    StructuredOutputError,
    classify_error,
    compute_backoff,
    extract_retry_after,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

# How often the provider client retries a failed call, waiting longer each
# time. The default (2 for Groq) is too few: three analysts run in parallel,
# and on Groq's free tier (8,000 tokens per minute) one of them failed with
# "429 rate limit" in a live run. An agent can still set its own `max_retries`.
MAX_RETRIES = 6

# "json_schema" makes the provider return JSON that matches the model, and
# nothing else. The default way ("function_calling") lets the model answer
# in plain text instead: Groq's gpt-oss did exactly that after a long
# research step, and the call failed. If a new provider does not support
# "json_schema", change it here.
STRUCTURED_OUTPUT_METHOD = "json_schema"

JSON_RETRY_ATTEMPTS = 2
_TRANSIENT_PROVIDER_CATEGORIES = frozenset(
    {
        ErrorCategory.RATE_LIMIT,
        ErrorCategory.TIMEOUT,
        ErrorCategory.CONNECTION,
        ErrorCategory.PROVIDER_SERVER,
    }
)
_STRUCTURED_CATEGORIES = frozenset(
    {
        ErrorCategory.STRUCTURED_OUTPUT_PARSING,
        ErrorCategory.SCHEMA_VALIDATION,
    }
)


def get_chat_model(llm_params: dict[str, Any] | None = None) -> BaseChatModel:
    settings = get_settings()
    params = {"max_retries": MAX_RETRIES, **(llm_params or {})}
    model = params.pop("model", settings.llm_model)
    provider = params.pop("provider", settings.llm_provider)
    return init_chat_model(model, model_provider=provider, **params)


def invoke_with_provider_retry(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Retry transient provider errors (429, timeout, connection, 5xx) with backoff + jitter."""
    attempt = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as error:
            info = classify_error(error)
            if not info.retryable or info.category not in _TRANSIENT_PROVIDER_CATEGORIES:
                raise
            if attempt >= info.max_retries:
                logger.error("Provider call failed after %d retries (%s): %s", attempt, info.category, error)
                raise ProviderRetryExhaustedError(
                    f"Provider failed after {attempt} retries ({info.category}): {error}",
                    category=info.category,
                    cause=error,
                ) from error
            delay = compute_backoff(attempt, info.base_delay, extract_retry_after(error))
            logger.warning("Transient provider error (%s); retrying in %.2fs: %s", info.category, delay, error)
            time.sleep(delay)
            attempt += 1


def structured_output(llm: BaseChatModel, schema: type[BaseModel]) -> Runnable:
    """`llm`, set up to answer with an instance of `schema`, with separated provider & JSON retries."""
    runner = llm.with_structured_output(schema, method=STRUCTURED_OUTPUT_METHOD)

    def invoke_resilient(messages: Any, **kwargs: Any) -> BaseModel:
        current = messages
        for attempt in range(JSON_RETRY_ATTEMPTS + 1):
            try:
                return invoke_with_provider_retry(runner.invoke, current, **kwargs)
            except Exception as error:
                info = classify_error(error)
                if info.category not in _STRUCTURED_CATEGORIES:
                    raise
                raw_response = getattr(error, "llm_output", None)
                logger.warning(
                    "Structured output failed (%s, attempt %d/%d): %s",
                    info.category,
                    attempt + 1,
                    JSON_RETRY_ATTEMPTS + 1,
                    error,
                )
                if attempt >= JSON_RETRY_ATTEMPTS:
                    raise StructuredOutputError(
                        f"Structured output failed for {schema.__name__} after {attempt + 1} attempts: {error}",
                        category=info.category,
                        raw_response=str(raw_response) if raw_response is not None else None,
                        cause=error,
                    ) from error
                corrective = (
                    f"Your previous response failed {info.category} validation ({error}). "
                    f"Return ONLY valid, complete JSON matching the {schema.__name__} schema."
                )
                if isinstance(current, list):
                    current = [*current, HumanMessage(corrective)]

        raise AssertionError("unreachable")

    return RunnableLambda(invoke_resilient)
