"""Which API key an agent uses, and which keys it tries next.

Each provider can have several keys (`GROQ_API_KEY`, `GROQ_API_KEY_2`, ...,
see `config.settings.api_keys`). Each agent owns one position in that list,
its `key_slot` in `config/agents.yaml`. It always tries its own key first,
then the others in order. So agents that run in parallel can use different
keys, and one rate-limited key does not stop the run.

Think of it as checkout lanes: every agent has its own lane, and when its
lane is blocked it moves to the next free one.
"""

import importlib
from contextvars import ContextVar

from config.settings import api_keys, key_env_name
from src.utils.errors import ErrorCategory, ResilienceError

# The calling agent's key slot. `BaseAgent.run` sets it, so a shared tool
# (like `web_search`) uses the same key position as the agent that calls it.
current_key_slot: ContextVar[int] = ContextVar("current_key_slot", default=0)

# HTTP statuses that mean "this key cannot be used right now, try the next".
# 429 rate limit, 402 credits used up, 401/403 bad or blocked key.
FAILOVER_STATUSES = frozenset({401, 402, 403, 429})

# The exception classes each LLM SDK raises for FAILOVER_STATUSES. LangChain's
# `with_fallbacks` needs classes, not status codes. A provider whose SDK is
# not installed is skipped.
_FAILOVER_ERROR_CLASSES = {
    "groq": ("RateLimitError", "AuthenticationError", "PermissionDeniedError"),
    "openrouter.errors": (
        "TooManyRequestsResponseError",
        "PaymentRequiredResponseError",
        "UnauthorizedResponseError",
        "ForbiddenResponseError",
    ),
}


class MissingApiKeyError(ResilienceError):
    """No key is set for a provider an agent needs."""

    def __init__(self, provider: str) -> None:
        name = key_env_name(provider)
        super().__init__(
            f"{name} is not set. Add it to `.env` (extra keys go in {name}_2, {name}_3, ...).",
            category=ErrorCategory.AUTH_OR_CONFIG,
        )


def keys_in_failover_order(provider: str, slot: int) -> list[str]:
    """The provider's keys, starting at `slot` and wrapping round.

    With keys [a, b, c]: slot 0 gives [a, b, c], slot 1 gives [b, c, a],
    slot 4 gives [b, c, a] (slots wrap when there are fewer keys).
    """
    keys = api_keys(provider)
    if not keys:
        raise MissingApiKeyError(provider)
    start = slot % len(keys)
    return keys[start:] + keys[:start]


def _load_failover_errors() -> tuple[type[BaseException], ...]:
    classes: list[type[BaseException]] = []
    for module_name, class_names in _FAILOVER_ERROR_CLASSES.items():
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        classes += [getattr(module, name) for name in class_names]
    return tuple(classes)


FAILOVER_ERRORS = _load_failover_errors()
