from types import SimpleNamespace
from typing import Any

import pytest

import src.tools.web_search as web_search_module
from src.tools import TOOL_REGISTRY
from src.tools.web_search import web_search
from src.utils.key_pool import MissingApiKeyError, current_key_slot

PAYMOB_RESULT = SimpleNamespace(
    url="https://paymob.com/en/pricing",
    title="Paymob | Pricing",
    published_date="2026-10-29T00:00:00.000Z",
    highlights=["Local cards: 2.75% + EGP 3 per transaction."],
)


class FakeExa:
    """Stands in for the Exa client. Returns canned results and keeps the last call."""

    def __init__(self, results: list[Any]) -> None:
        self.results = results
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def search(self, query: str, **options: Any) -> SimpleNamespace:
        self.calls.append((query, options))
        return SimpleNamespace(results=self.results)


@pytest.fixture
def fake_exa(monkeypatch: pytest.MonkeyPatch) -> FakeExa:
    client = FakeExa([PAYMOB_RESULT])
    monkeypatch.setattr(web_search_module, "get_exa_client", lambda _key: client)
    return client


def test_result_starts_with_its_url_so_it_can_be_cited(fake_exa: FakeExa) -> None:
    result = web_search.invoke({"query": "Paymob transaction fees Egypt"})

    assert result.startswith("[source: https://paymob.com/en/pricing]")
    assert "(published 2026-10-29)" in result
    assert "2.75% + EGP 3" in result


def test_search_asks_exa_for_matching_passages(fake_exa: FakeExa) -> None:
    web_search.invoke({"query": "Paymob transaction fees Egypt"})

    query, options = fake_exa.calls[0]
    assert query == "Paymob transaction fees Egypt"
    assert options["contents"] == {"highlights": {"max_characters": web_search_module.CHARACTERS_PER_RESULT}}


def test_no_results_says_so(fake_exa: FakeExa) -> None:
    fake_exa.results = []

    assert web_search.invoke({"query": "nothing matches"}) == "No matching web pages found."


def test_missing_api_key_fails_with_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EXA_API_KEY")

    with pytest.raises(MissingApiKeyError, match="EXA_API_KEY is not set"):
        web_search.invoke({"query": "anything"})


class KeyedExa:
    """One fake Exa client per key. `limited` keys answer with Exa's 429 error."""

    def __init__(self, limited: set[str]) -> None:
        self.limited = limited
        self.keys_used: list[str] = []

    def client(self, key: str) -> "KeyedExa":
        self.keys_used.append(key)
        self._key = key
        return self

    def search(self, query: str, **options: Any) -> SimpleNamespace:
        if self._key in self.limited:
            raise ValueError("Request failed with status code 429: rate limited")
        return SimpleNamespace(results=[PAYMOB_RESULT])


def _three_exa_keys(monkeypatch: pytest.MonkeyPatch, limited: set[str]) -> KeyedExa:
    monkeypatch.setenv("EXA_API_KEY", "key-1")
    monkeypatch.setenv("EXA_API_KEY_2", "key-2")
    monkeypatch.setenv("EXA_API_KEY_3", "key-3")
    exa = KeyedExa(limited)
    monkeypatch.setattr(web_search_module, "get_exa_client", exa.client)
    return exa


def test_search_uses_the_calling_agents_key(monkeypatch: pytest.MonkeyPatch) -> None:
    exa = _three_exa_keys(monkeypatch, limited=set())
    token = current_key_slot.set(1)
    try:
        web_search.invoke({"query": "Paymob fees"})
    finally:
        current_key_slot.reset(token)

    assert exa.keys_used == ["key-2"]


def test_a_rate_limited_key_hands_over_to_the_next(monkeypatch: pytest.MonkeyPatch) -> None:
    exa = _three_exa_keys(monkeypatch, limited={"key-1"})

    result = web_search.invoke({"query": "Paymob fees"})

    assert exa.keys_used == ["key-1", "key-2"]
    assert result.startswith("[source: https://paymob.com/en/pricing]")


def test_when_every_key_is_limited_the_error_is_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    exa = _three_exa_keys(monkeypatch, limited={"key-1", "key-2", "key-3"})

    with pytest.raises(ValueError, match="429"):
        web_search.invoke({"query": "Paymob fees"})
    assert exa.keys_used == ["key-1", "key-2", "key-3"]


def test_web_search_tool_is_registered() -> None:
    assert "web_search" in TOOL_REGISTRY
