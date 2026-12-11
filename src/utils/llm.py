"""The one place that creates chat models and asks them for structured output.

The provider and model come from `.env` (`LLM_PROVIDER`, `LLM_MODEL`).
An agent can override them, or the temperature, in its `llm:` block in
`config/agents.yaml`. Moving from Groq to another provider is a `.env`
change plus installing that provider's LangChain package.

When a provider has several API keys, the model tries the agent's own key
first and moves to the next key on a rate limit (see `src/utils/key_pool.py`).
"""

import time
from functools import partial
from typing import Any, Callable, TypeVar

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda, RunnableWithFallbacks
from pydantic import BaseModel

from config.settings import PROVIDER_KEY_ENV, get_settings
from src.utils.errors import (
    ErrorCategory,
    ProviderRetryExhaustedError,
    StructuredOutputError,
    classify_error,
    compute_backoff,
    extract_retry_after,
    http_status,
)
from src.utils.key_pool import FAILOVER_ERRORS, keys_in_failover_order
from src.utils.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

# How often the provider client retries a failed call, waiting longer each
# time. The default (2 for Groq) is too few: three analysts run in parallel,
# and on Groq's free tier (8,000 tokens per minute) one of them failed with
# "429 rate limit" in a live run. An agent can still set its own `max_retries`.
MAX_RETRIES = 6

# With several keys, a rate-limited key should hand over to the next key at
# once instead of waiting and retrying. When every key is limited,
# `invoke_with_provider_retry` waits (respecting Retry-After) and tries again.
POOLED_KEY_RETRIES = 0

# The longest wait a retry may ask for. Per-minute limits ask for seconds;
# Groq's daily token limit asks for half an hour or more, which no visitor
# will wait for.
MAX_RETRY_WAIT_SECONDS = 90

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


def get_chat_model(llm_params: dict[str, Any] | None = None, key_slot: int = 0) -> Runnable:
    """The chat model for one agent, with fallbacks: every key, then every fallback model.

    Order: the main model with the agent's own key, then with the other keys;
    then the first fallback model with every key, and so on. Providers count
    daily limits per model, so a fallback model still works on a key whose
    main model is used up for the day.

    Fallbacks come from the agent's `llm.fallback_models` in
    `config/agents.yaml`; an agent on the default model gets
    `LLM_FALLBACK_MODELS` from `.env` unless it names its own. A fallback is
    "model" (same provider) or "provider:model", e.g. "groq:openai/gpt-oss-20b".
    `llm.fallback_overrides` changes settings for the fallbacks only, such as
    a smaller `max_tokens` for a provider with smaller limits.
    """
    settings = get_settings()
    params = dict(llm_params or {})
    uses_default_model = "model" not in params
    model = params.pop("model", settings.llm_model)
    provider = params.pop("provider", settings.llm_provider)
    fallbacks = params.pop("fallback_models", settings.fallback_models if uses_default_model else [])
    overrides = params.pop("fallback_overrides", {})
    fallback_params = {**params, **overrides}
    specs = [(provider, model, params), *((*_split_fallback(name, provider), fallback_params) for name in fallbacks)]
    options = [
        (spec_provider, spec_model, spec_params, key)
        for spec_provider, spec_model, spec_params in specs
        for key in keys_in_failover_order(spec_provider, key_slot)
    ]
    logger.debug("Model %s/%s: key slot %d, %d options in all", provider, model, key_slot, len(options))
    if len(options) == 1:
        prov, name, opts, key = options[0]
        return init_chat_model(name, model_provider=prov, api_key=key, **{"max_retries": MAX_RETRIES, **opts})
    models = [
        LazyChatModel(partial(init_chat_model, name, model_provider=prov, api_key=key,
                              **{"max_retries": POOLED_KEY_RETRIES, **opts}))
        for prov, name, opts, key in options
    ]
    return FailoverChain(runnable=models[0], fallbacks=models[1:], exceptions_to_handle=FAILOVER_ERRORS)


class LazyChatModel(Runnable):
    """A chat model that is only created when it is first called.

    An agent has up to 12 options (models x keys) and a run usually needs
    one or two. Creating all of them up front cost about 90 MB, which pushed
    the 512 MB free container out of memory.

    `bind_tools` and `with_structured_output` are recorded and applied when
    the model is created. All variants share one underlying client.
    """

    def __init__(self, build: Callable[[], Runnable], steps: tuple = (), shared: dict | None = None) -> None:
        self._build = build
        self._steps = steps
        self._shared = shared if shared is not None else {}
        self._ready: Runnable | None = None

    @property
    def model(self) -> Runnable:
        if self._ready is None:
            if "base" not in self._shared:
                self._shared["base"] = self._build()
            runnable = self._shared["base"]
            for method, args, kwargs in self._steps:
                runnable = getattr(runnable, method)(*args, **kwargs)
            self._ready = runnable
        return self._ready

    def invoke(self, input: Any, config: RunnableConfig | None = None, **kwargs: Any) -> Any:
        return self.model.invoke(input, config, **kwargs)

    def bind_tools(self, *args: Any, **kwargs: Any) -> Runnable:
        return self._with_step("bind_tools", args, kwargs)

    def with_structured_output(self, *args: Any, **kwargs: Any) -> Runnable:
        return self._with_step("with_structured_output", args, kwargs)

    def _with_step(self, method: str, args: tuple, kwargs: dict) -> "LazyChatModel":
        return LazyChatModel(self._build, (*self._steps, (method, args, kwargs)), self._shared)


def _split_fallback(name: str, default_provider: str) -> tuple[str, str]:
    """("groq", "openai/gpt-oss-20b") from "groq:openai/gpt-oss-20b"; a bare model keeps the provider.

    Only a known provider counts as a prefix: OpenRouter model names contain
    ":" too (":free").
    """
    prefix, _, rest = name.partition(":")
    if rest and prefix.lower() in PROVIDER_KEY_ENV:
        return prefix, rest
    return default_provider, name


class FailoverChain(RunnableWithFallbacks):
    """One model per (model, API key) option: try each in order until one answers.

    Differs from LangChain's fallbacks in one way. When every option fails,
    it raises a rate-limit error if any option was only rate limited, not
    simply the first error. Then `invoke_with_provider_retry` waits and tries
    them all again, instead of giving up because one key was bad.

    `bind_tools` and `with_structured_output` still work: the parent class
    applies them to every option's model and keeps this class.
    """

    def invoke(self, input: Any, config: RunnableConfig | None = None, **kwargs: Any) -> Any:
        errors: list[BaseException] = []
        runnables = list(self.runnables)
        for position, runnable in enumerate(runnables, start=1):
            try:
                return runnable.invoke(input, config, **kwargs)
            except self.exceptions_to_handle as error:
                errors.append(error)
                if position < len(runnables):
                    logger.warning(
                        "Option %d of %d unusable (%s); trying the next key or model",
                        position,
                        len(runnables),
                        classify_error(error).category,
                    )
        if len(errors) == 1:
            raise errors[0]
        raise AllOptionsFailedError(_error_worth_retrying(errors), tried=len(errors))


class AllOptionsFailedError(Exception):
    """Every model/key option of a FailoverChain failed.

    It looks like the one error worth acting on (same HTTP status, same
    "try again in" text), so the retry rules treat it the same way. The
    message also says how many options were tried, so a failed agent shows
    that the fallbacks ran.
    """

    def __init__(self, chosen: BaseException, tried: int) -> None:
        super().__init__(f"All {tried} model/key options failed. The soonest to recover: {chosen}")
        self.status_code = http_status(chosen)
        self.response = getattr(chosen, "response", None)
        self.__cause__ = chosen


def _error_worth_retrying(errors: list[BaseException]) -> BaseException:
    """The rate-limit error with the shortest wait (waiting helps), else the first error.

    The shortest wait matters: one model may be out for the day ("try again
    in 26m") while another only hit its per-minute limit ("try again in 7s").
    Reporting the long wait would make the agent give up for nothing.
    """
    rate_limited = [error for error in errors if classify_error(error).category == ErrorCategory.RATE_LIMIT]
    if not rate_limited:
        return errors[0]
    return min(rate_limited, key=lambda error: extract_retry_after(error) or 0.0)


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
            if delay > MAX_RETRY_WAIT_SECONDS:
                # A long wait means a daily limit, not a per-minute one. Waiting
                # would freeze the run, so the agent fails now and the run goes on.
                raise ProviderRetryExhaustedError(
                    f"Provider asked to wait {delay:.0f}s (limit {MAX_RETRY_WAIT_SECONDS}s): {error}",
                    category=info.category,
                    cause=error,
                ) from error
            logger.warning("Transient provider error (%s); retrying in %.2fs: %s", info.category, delay, error)
            time.sleep(delay)
            attempt += 1


def structured_output(llm: Runnable, schema: type[BaseModel]) -> Runnable:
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
