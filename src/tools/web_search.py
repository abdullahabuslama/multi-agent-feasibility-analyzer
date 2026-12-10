"""The web search tool, backed by Exa (https://exa.ai).

Agents use it for public, current facts that the company documents do not
have: technical documentation, public prices, competitors, regulations, and
incidents. Why Exa was picked is in `docs/research/web_search_selection.md`.

Every result keeps its URL, so findings can cite it as `Evidence`.

With several Exa keys (`EXA_API_KEY`, `EXA_API_KEY_2`, ...), the search
starts with the calling agent's key and moves to the next key when one is
rate limited, out of credits, or rejected.
"""

from functools import lru_cache

from exa_py import Exa
from exa_py.api import Result

from src.tools.base import register_tool
from src.utils.errors import http_status
from src.utils.key_pool import FAILOVER_STATUSES, current_key_slot, keys_in_failover_order
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Every search result stays in the agent's conversation until it writes its
# finding, so results must be small. Groq's free tier allows 8,000 tokens per
# minute. With 5 results of 1,000 characters, three searches already broke
# that limit. 3 results of 600 characters is about 500 tokens per search.
RESULTS_PER_SEARCH = 3
CHARACTERS_PER_RESULT = 600


@register_tool
def web_search(query: str) -> str:
    """Search the public web for current information that is not in the
    company's documents: technical documentation, public prices of cloud
    services and vendors, competitors and their offerings, laws and
    regulations, and known incidents.

    Write the country into the query when it matters, for example
    "Paymob transaction fees Egypt". Returns the best matching pages, each
    with its URL and the passages that match the query, so you can cite the
    URL as evidence.
    """
    response = _search_with_failover(query)
    if not response.results:
        return "No matching web pages found."
    return "\n\n".join(_format_result(result) for result in response.results)


def _search_with_failover(query: str):
    """Search with the calling agent's Exa key, then the next keys if one cannot be used."""
    keys = keys_in_failover_order("exa", current_key_slot.get())
    for position, key in enumerate(keys):
        try:
            return get_exa_client(key).search(
                query,
                type="auto",
                num_results=RESULTS_PER_SEARCH,
                # Highlights are the passages that match the query, chosen by Exa.
                # They make a better evidence snippet than the top of the page.
                contents={"highlights": {"max_characters": CHARACTERS_PER_RESULT}},
            )
        except Exception as error:
            is_last_key = position == len(keys) - 1
            if is_last_key or http_status(error) not in FAILOVER_STATUSES:
                raise
            logger.warning("Exa key %d of %d unusable (%s); trying the next key", position + 1, len(keys), http_status(error))
    raise AssertionError("unreachable")


@lru_cache
def get_exa_client(api_key: str) -> Exa:
    """One Exa client per key, created on its first search, so building the agents needs no key."""
    return Exa(api_key=api_key)


def _format_result(result: Result) -> str:
    published = f" (published {result.published_date[:10]})" if result.published_date else ""
    passages = "\n".join(result.highlights or [])
    return f"[source: {result.url}]\n{result.title or ''}{published}\n{passages}"
