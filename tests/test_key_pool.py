"""Tests for the API key pools: which key an agent uses, and in which order it fails over."""

import pytest

from config.settings import api_keys
from src.utils.errors import ErrorCategory, classify_error
from src.utils.key_pool import MissingApiKeyError, keys_in_failover_order


@pytest.fixture
def three_groq_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "key-1")
    monkeypatch.setenv("GROQ_API_KEY_2", "key-2")
    monkeypatch.setenv("GROQ_API_KEY_3", "key-3")


def test_one_key_works_as_before() -> None:
    # conftest sets exactly one fake key per provider
    assert api_keys("groq") == ["test-groq_api_key"]


def test_numbered_keys_are_picked_up_in_order(three_groq_keys) -> None:
    assert api_keys("groq") == ["key-1", "key-2", "key-3"]


def test_a_gap_in_the_numbers_stops_the_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_3", "key-3")  # no _2
    assert api_keys("groq") == ["test-groq_api_key"]


def test_empty_values_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_2", "  ")
    monkeypatch.setenv("GROQ_API_KEY_3", "key-3")
    assert api_keys("groq") == ["test-groq_api_key", "key-3"]


def test_provider_names_ignore_case() -> None:
    assert api_keys("OpenRouter") == api_keys("openrouter") == ["test-openrouter_api_key"]


@pytest.mark.parametrize(
    ("slot", "order"),
    [
        (0, ["key-1", "key-2", "key-3"]),
        (1, ["key-2", "key-3", "key-1"]),
        (2, ["key-3", "key-1", "key-2"]),
        (4, ["key-2", "key-3", "key-1"]),  # wraps when there are fewer keys than slots
    ],
)
def test_each_slot_starts_with_its_own_key(three_groq_keys, slot: int, order: list[str]) -> None:
    assert keys_in_failover_order("groq", slot) == order


def test_missing_key_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY")

    with pytest.raises(MissingApiKeyError, match="GROQ_API_KEY is not set") as raised:
        keys_in_failover_order("groq", 0)
    # A setup mistake: the agent falls back to a FAILED finding, the run goes on.
    assert classify_error(raised.value).category == ErrorCategory.AUTH_OR_CONFIG


def test_unknown_provider_says_where_to_declare_it() -> None:
    with pytest.raises(KeyError, match="PROVIDER_KEY_ENV"):
        api_keys("not-a-provider")
