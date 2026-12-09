"""Centralized error classification, retry policies, and resilience exceptions."""

from dataclasses import dataclass
from enum import StrEnum
import random
import re

from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

_RETRY_AFTER_RE = re.compile(r"try again in\s+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


class ErrorCategory(StrEnum):
    """High-level classification of failures across providers and structured outputs."""

    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    PROVIDER_SERVER = "provider_server"
    AUTH_OR_CONFIG = "auth_or_config"
    STRUCTURED_OUTPUT_PARSING = "structured_output_parsing"
    SCHEMA_VALIDATION = "schema_validation"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ErrorClassification:
    category: ErrorCategory
    retryable: bool
    max_retries: int
    base_delay: float
    reason: str


class ResilienceError(RuntimeError):
    """Base exception for classified resilience failures."""

    def __init__(self, message: str, *, category: ErrorCategory, cause: Exception | None = None) -> None:
        super().__init__(message)
        self.category = category
        self.cause = cause


class ProviderRetryExhaustedError(ResilienceError):
    """Raised when transient provider retries are exhausted."""


class StructuredOutputError(ResilienceError):
    """Raised when structured output parsing or schema validation fails after retries."""

    def __init__(
        self,
        message: str,
        *,
        category: ErrorCategory,
        raw_response: str | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message, category=category, cause=cause)
        self.raw_response = raw_response


def classify_error(error: Exception) -> ErrorClassification:
    """Classify an exception into a retry policy and category."""
    if isinstance(error, StructuredOutputError):
        return ErrorClassification(error.category, False, 0, 0.0, str(error))
    if isinstance(error, ProviderRetryExhaustedError):
        return ErrorClassification(error.category, False, 0, 0.0, str(error))
    if isinstance(error, ValidationError):
        return ErrorClassification(ErrorCategory.SCHEMA_VALIDATION, True, 2, 0.0, "Pydantic schema validation failed")
    if isinstance(error, OutputParserException):
        return ErrorClassification(ErrorCategory.STRUCTURED_OUTPUT_PARSING, True, 2, 0.0, "Malformed structured output")
    if isinstance(error, TimeoutError):
        return ErrorClassification(ErrorCategory.TIMEOUT, True, 2, 1.0, "Request timed out")
    if isinstance(error, ConnectionError):
        return ErrorClassification(ErrorCategory.CONNECTION, True, 2, 1.0, "Network connection error")

    text = str(error).lower()
    if "429" in text or "rate_limit" in text or "rate limit" in text:
        return ErrorClassification(ErrorCategory.RATE_LIMIT, True, 3, 2.0, "Provider rate limit (429)")
    if "timeout" in text or "timed out" in text:
        return ErrorClassification(ErrorCategory.TIMEOUT, True, 2, 1.0, "Request timed out")
    if "connection" in text or "connecterror" in text:
        return ErrorClassification(ErrorCategory.CONNECTION, True, 2, 1.0, "Connection error")
    if any(
        marker in text
        for marker in (
            "json_validate_failed",
            "output_parsing_failure",
            "failed to generate json",
            "tool_use_failed",
            "failed to parse tool call arguments as json",
        )
    ):
        return ErrorClassification(ErrorCategory.STRUCTURED_OUTPUT_PARSING, True, 2, 0.0, "Provider JSON validation failed")
    if "401" in text or "403" in text or "api_key" in text or "authentication" in text:
        return ErrorClassification(ErrorCategory.AUTH_OR_CONFIG, False, 0, 0.0, "Authentication or config error")
    if any(code in text for code in ("500", "502", "503", "504")):
        return ErrorClassification(ErrorCategory.PROVIDER_SERVER, True, 2, 1.5, "Provider server error")
    return ErrorClassification(ErrorCategory.UNKNOWN, False, 0, 0.0, str(error))


def extract_retry_after(error: Exception) -> float | None:
    """Extract `Retry-After` seconds from headers or provider error messages."""
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers and "retry-after" in headers:
        try:
            return float(headers["retry-after"])
        except (TypeError, ValueError):
            pass
    match = _RETRY_AFTER_RE.search(str(error))
    return float(match.group(1)) if match else None


def compute_backoff(attempt: int, base_delay: float, retry_after: float | None = None) -> float:
    """Compute exponential backoff with jitter, respecting `Retry-After` when present."""
    if retry_after is not None and retry_after > 0:
        return retry_after + random.uniform(0.05, 0.25)
    delay = base_delay * (2**attempt)
    return delay + random.uniform(0.0, 0.25 * max(delay, 0.1))
