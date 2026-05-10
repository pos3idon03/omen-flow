"""Shared transient-error detection for LLM invoke strategies."""

import re

_TRANSIENT_CLASS_NAMES = frozenset({
    "ServiceUnavailableError",
    "RateLimitError",
    "APIConnectionError",
    "InternalServerError",
})

_TRANSIENT_KEYWORDS = (
    "503", "429", "rate limit", "overloaded",
    "unavailable", "high demand", "capacity",
    "disconnected",
)

_RETRY_DELAY_PATTERN = re.compile(
    r"(?:retry\s+in|retryDelay[\"']?\s*:\s*[\"']?)"
    r"\s*([\d.]+)\s*s",
    re.IGNORECASE,
)


def is_transient_llm_error(exc: Exception) -> bool:
    """Return True for transient LLM API errors worth retrying."""
    for cls in type(exc).__mro__:
        if cls.__name__ in _TRANSIENT_CLASS_NAMES:
            return True
    err_lower = str(exc).lower()
    return any(kw in err_lower for kw in _TRANSIENT_KEYWORDS)


def is_rate_limit_error(exc: Exception) -> bool:
    """Return True specifically for rate-limit / quota-exhausted errors."""
    for cls in type(exc).__mro__:
        if cls.__name__ == "RateLimitError":
            return True
    err_lower = str(exc).lower()
    return "429" in err_lower or "rate limit" in err_lower or "resource_exhausted" in err_lower


def parse_retry_delay(exc: Exception, default: float = 0.0) -> float:
    """Extract the server-suggested retry delay (seconds) from an error.

    Gemini 429 responses include hints like ``"Please retry in 12.37s"``
    and ``"retryDelay": "12s"``.  Returns *default* when no delay is found.
    """
    match = _RETRY_DELAY_PATTERN.search(str(exc))
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    return default
