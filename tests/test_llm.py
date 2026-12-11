"""Tests for `get_chat_model`: one model per key, chained in the agent's failover order."""

from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableWithFallbacks
from pydantic import BaseModel

import src.utils.llm as llm_module
from src.tools import resolve_tools
from src.utils.errors import ErrorCategory, classify_error, extract_retry_after
from src.utils.key_pool import FAILOVER_ERRORS
from config.settings import get_settings
from src.utils.llm import (
    MAX_RETRIES,
    POOLED_KEY_RETRIES,
    AllOptionsFailedError,
    FailoverChain,
    LazyChatModel,
    get_chat_model,
)


def _build_every_option(chain: RunnableWithFallbacks) -> None:
    """Fallback options are built only when first used; build them all to inspect them."""
    for option in chain.runnables:
        option.model


class _Answer(BaseModel):
    answer: str


@pytest.fixture
def built_models(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Records the arguments of every model `get_chat_model` builds."""
    calls: list[dict[str, Any]] = []

    def fake_init_chat_model(model: str, **kwargs: Any) -> FakeListChatModel:
        calls.append({"model": model, **kwargs})
        return FakeListChatModel(responses=[kwargs["api_key"]])

    monkeypatch.setattr(llm_module, "init_chat_model", fake_init_chat_model)
    return calls


def test_one_key_gives_a_plain_model_with_normal_retries(built_models) -> None:
    model = get_chat_model({"provider": "groq", "model": "m"})

    assert not isinstance(model, RunnableWithFallbacks)
    assert built_models == [
        {"model": "m", "model_provider": "groq", "api_key": "test-groq_api_key", "max_retries": MAX_RETRIES}
    ]


def test_several_keys_give_a_fallback_chain_in_slot_order(built_models, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "key-1")
    monkeypatch.setenv("GROQ_API_KEY_2", "key-2")
    monkeypatch.setenv("GROQ_API_KEY_3", "key-3")

    model = get_chat_model({"provider": "groq", "model": "m", "temperature": 0.1}, key_slot=1)
    _build_every_option(model)

    assert isinstance(model, RunnableWithFallbacks)
    assert [call["api_key"] for call in built_models] == ["key-2", "key-3", "key-1"]
    assert {call["max_retries"] for call in built_models} == {POOLED_KEY_RETRIES}
    assert {call["temperature"] for call in built_models} == {0.1}
    assert model.exceptions_to_handle == FAILOVER_ERRORS
    assert model.invoke("hi").content == "key-2"  # the agent's own key answers first


@pytest.mark.parametrize("provider", ["groq", "OpenRouter"])
def test_the_chain_still_supports_tools_and_structured_output(monkeypatch, provider: str) -> None:
    # Real provider classes: building them makes no network call.
    monkeypatch.setenv("GROQ_API_KEY_2", "key-2")
    monkeypatch.setenv("OPENROUTER_API_KEY_2", "key-2")
    model = get_chat_model({"provider": provider, "model": "m"})

    # RunnableWithFallbacks.__getattr__ applies both to every key's model.
    assert isinstance(model.bind_tools(resolve_tools(["web_search"])), RunnableWithFallbacks)
    assert isinstance(model.with_structured_output(_Answer, method="json_schema"), RunnableWithFallbacks)


def test_sdk_rate_limit_errors_fail_over_to_the_next_key() -> None:
    import groq
    import openrouter.errors

    assert groq.RateLimitError in FAILOVER_ERRORS
    assert openrouter.errors.TooManyRequestsResponseError in FAILOVER_ERRORS


class _StatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@pytest.mark.parametrize(
    ("error", "category"),
    [
        # OpenRouter's 429 text has no "429" in it: the status decides.
        (_StatusError("Rate limit exceeded: free-models-per-min", 429), ErrorCategory.RATE_LIMIT),
        (_StatusError("Insufficient credits", 402), ErrorCategory.AUTH_OR_CONFIG),
        (_StatusError("Bad gateway", 502), ErrorCategory.PROVIDER_SERVER),
        (ValueError("Request failed with status code 429: too many"), ErrorCategory.RATE_LIMIT),
        (ModuleNotFoundError("No module named 'langchain_openrouter'"), ErrorCategory.AUTH_OR_CONFIG),
    ],
)
def test_errors_are_classified_by_http_status(error: Exception, category: ErrorCategory) -> None:
    assert classify_error(error).category == category


class _FailingModel(FakeListChatModel):
    error: Exception

    def invoke(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error


def _groq_error(cls_name: str, status: int, retry_after: str | None = None) -> Exception:
    import groq
    import httpx

    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(status, headers=headers, request=httpx.Request("POST", "https://api.groq.com"))
    return getattr(groq, cls_name)(f"Error code: {status}", response=response, body=None)


def test_a_bad_key_hands_over_to_the_next() -> None:
    chain = FailoverChain(
        runnable=_FailingModel(responses=["-"], error=_groq_error("AuthenticationError", 401)),
        fallbacks=[FakeListChatModel(responses=["second key"])],
        exceptions_to_handle=FAILOVER_ERRORS,
    )
    assert chain.invoke("hi").content == "second key"


def test_when_every_key_fails_a_rate_limit_wins_over_a_bad_key() -> None:
    # Key 1 is invalid, keys 2 and 3 are only busy: waiting helps, so the
    # chain must report the rate limit, not the 401.
    chain = FailoverChain(
        runnable=_FailingModel(responses=["-"], error=_groq_error("AuthenticationError", 401)),
        fallbacks=[
            _FailingModel(responses=["-"], error=_groq_error("RateLimitError", 429)),
            _FailingModel(responses=["-"], error=_groq_error("RateLimitError", 429)),
        ],
        exceptions_to_handle=FAILOVER_ERRORS,
    )
    with pytest.raises(Exception) as raised:
        chain.invoke("hi")
    assert classify_error(raised.value).category == ErrorCategory.RATE_LIMIT


def test_fallback_models_come_after_every_key_of_the_main_model(built_models, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_2", "key-2")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "small-model, other-model")
    get_settings.cache_clear()

    _build_every_option(get_chat_model({"temperature": 0}, key_slot=1))

    assert [(call["model"], call["api_key"]) for call in built_models] == [
        ("openai/gpt-oss-120b", "key-2"),
        ("openai/gpt-oss-120b", "test-groq_api_key"),
        ("small-model", "key-2"),
        ("small-model", "test-groq_api_key"),
        ("other-model", "key-2"),
        ("other-model", "test-groq_api_key"),
    ]


def test_an_agent_with_its_own_model_gets_no_default_fallbacks(built_models, monkeypatch) -> None:
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "small-model")
    get_settings.cache_clear()

    get_chat_model({"provider": "OpenRouter", "model": "big-model"})

    assert [call["model"] for call in built_models] == ["big-model"]


def test_when_every_option_fails_the_shortest_wait_is_reported() -> None:
    # The main model is out for the day; a fallback only hit its per-minute limit.
    chain = FailoverChain(
        runnable=_FailingModel(responses=["-"], error=_groq_error("RateLimitError", 429, retry_after="1608")),
        fallbacks=[_FailingModel(responses=["-"], error=_groq_error("RateLimitError", 429, retry_after="7"))],
        exceptions_to_handle=FAILOVER_ERRORS,
    )
    with pytest.raises(AllOptionsFailedError, match="All 2 model/key options failed") as raised:
        chain.invoke("hi")
    assert extract_retry_after(raised.value) == 7.0
    assert classify_error(raised.value).category == ErrorCategory.RATE_LIMIT


def test_a_fallback_on_another_provider_gets_its_own_settings(built_models, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_2", "groq-2")
    chain = get_chat_model(
        {
            "provider": "OpenRouter",
            "model": "big:free",
            "max_tokens": 8192,
            "fallback_models": ["groq:small-model"],
            "fallback_overrides": {"max_tokens": 2000},
        },
        key_slot=1,
    )
    _build_every_option(chain)

    assert [(c["model_provider"], c["model"], c["api_key"], c["max_tokens"]) for c in built_models] == [
        ("OpenRouter", "big:free", "test-openrouter_api_key", 8192),
        ("groq", "small-model", "groq-2", 2000),
        ("groq", "small-model", "test-groq_api_key", 2000),
    ]


def test_fallback_options_are_built_only_when_needed(built_models, monkeypatch) -> None:
    # Building all options up front cost about 90 MB on a 512 MB host.
    monkeypatch.setenv("GROQ_API_KEY_2", "key-2")
    monkeypatch.setenv("GROQ_API_KEY_3", "key-3")
    chain = get_chat_model({"provider": "groq", "model": "m"})
    assert built_models == []

    assert chain.invoke("hi").content == "test-groq_api_key"  # the first option answers

    assert [call["api_key"] for call in built_models] == ["test-groq_api_key"]


class _Client:
    """Stands in for a provider client: records what was applied to it."""

    def __init__(self, applied: list[str]) -> None:
        self.applied = applied

    def bind_tools(self, tools: list[Any]) -> "_Client":
        self.applied.append("bind_tools")
        return self

    def with_structured_output(self, schema: type) -> "_Client":
        self.applied.append("with_structured_output")
        return self


def test_tool_and_structured_variants_share_one_client() -> None:
    created: list[_Client] = []
    applied: list[str] = []
    option = LazyChatModel(lambda: created.append(_Client(applied)) or created[-1])

    tools_variant = option.bind_tools([])
    structured_variant = option.with_structured_output(_Answer)
    assert created == []  # nothing built yet

    tools_variant.model, structured_variant.model, option.model

    assert len(created) == 1
    assert applied == ["bind_tools", "with_structured_output"]
