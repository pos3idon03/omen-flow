"""Structured error classification for tool execution failures.

Produces category + retry hint dicts that are appended to ``ToolMessage``
error content, giving the LLM actionable context for deciding whether and
how to retry a failed tool call.

Each result includes an ``is_permanent`` flag indicating whether the error
is unlikely to resolve on its own (e.g. wrong credentials, missing
resource).  Transient errors (rate limits, timeouts, server hiccups) are
marked ``is_permanent=False``.
"""

_PERMANENT_CATEGORIES = frozenset({
    "auth_failure",
    "not_found",
    "invalid_args",
    "dns_resolution_failed",
    "policy_violation",
    "quota_exceeded",
    "payload_too_large",
    "access_denied",
})


def classify_tool_error(error: Exception) -> dict[str, str | bool]:
    """Classify a tool execution error for better LLM retry decisions.

    Returns a dict with ``category``, ``retry_hint``, and ``is_permanent`` keys.
    """
    msg = str(error).lower()

    if "401" in msg or "403" in msg or "unauthorized" in msg or "forbidden" in msg:
        return {
            "category": "auth_failure",
            "retry_hint": "Authentication failed. Do not retry with the same credentials.",
            "is_permanent": True,
        }

    if "429" in msg or "rate limit" in msg or "rate_limit" in msg or "too many requests" in msg:
        return {
            "category": "rate_limit",
            "retry_hint": "Rate limited. Wait before retrying or try a different approach.",
            "is_permanent": False,
        }

    if "timeout" in msg or "timed out" in msg:
        return {
            "category": "timeout",
            "retry_hint": "Request timed out. Retry with simpler parameters or a different tool.",
            "is_permanent": False,
        }

    if isinstance(error, FileNotFoundError) or "not found in shared volume" in msg:
        return {
            "category": "file_not_ready",
            "retry_hint": "File may not be written yet. The agent should wait briefly and retry.",
            "is_permanent": False,
        }

    if "404" in msg or "not found" in msg:
        return {
            "category": "not_found",
            "retry_hint": "Resource not found. Verify the parameters and try again.",
            "is_permanent": True,
        }

    if "500" in msg or "internal server error" in msg or "502" in msg or "503" in msg:
        return {
            "category": "server_error",
            "retry_hint": "Server error. This may be transient — retry once, then try a different approach.",
            "is_permanent": False,
        }

    if "dns resolution failed" in msg or "name resolution failed" in msg or "could not resolve host" in msg:
        return {
            "category": "dns_resolution_failed",
            "retry_hint": (
                "The domain name could not be resolved. The website may not exist, "
                "the URL may be misspelled, or the domain may have expired. "
                "Do NOT retry with the same URL. Verify the URL or try a different source."
            ),
            "is_permanent": True,
        }

    if "connection" in msg or "network" in msg or "dns" in msg:
        return {
            "category": "network_error",
            "retry_hint": "Network connectivity issue. Retry once, then try a different approach.",
            "is_permanent": False,
        }

    if (
        "stale element" in msg
        or "stale ref" in msg
        or "stale" in msg and "element" in msg
        or "frame was detached" in msg
    ):
        return {
            "category": "browser_stale_ref",
            "retry_hint": (
                "Browser reference is stale after page updates. "
                "Take a fresh snapshot and retry with new refs."
            ),
            "is_permanent": False,
        }

    if (
        "not visible" in msg
        or "not clickable" in msg
        or "outside of the viewport" in msg
        or "intercepts pointer events" in msg
        or "element is obscured" in msg
        or "element is not attached" in msg
        or "element is not enabled" in msg
        or "element is disabled" in msg
    ):
        return {
            "category": "browser_not_actionable",
            "retry_hint": (
                "Element is not actionable yet. Scroll into view or wait briefly, "
                "then take a fresh snapshot and retry."
            ),
            "is_permanent": False,
        }

    if (
        "navigation interrupted" in msg
        or "execution context was destroyed" in msg
        or "navigating frame was detached" in msg
        or "target closed" in msg
        or "page closed" in msg
    ):
        return {
            "category": "browser_navigation_race",
            "retry_hint": (
                "Page is still transitioning. Wait briefly, take a fresh snapshot, "
                "and retry once the page stabilizes."
            ),
            "is_permanent": False,
        }

    if (
        "invalid ref" in msg
        or ("ref" in msg and "required" in msg)
        or "unknown ref" in msg
        or "selector is required" in msg
    ):
        return {
            "category": "browser_invalid_target",
            "retry_hint": (
                "Invalid browser target arguments. Re-read the latest snapshot and "
                "send a valid ref/selector."
            ),
            "is_permanent": True,
        }

    if "400" in msg or "invalid" in msg or "validation" in msg or "bad request" in msg:
        return {
            "category": "invalid_args",
            "retry_hint": "Invalid arguments. Fix parameters and retry.",
            "is_permanent": True,
        }

    if (
        "queryselector" in msg
        or "evaluatefunction" in msg
        or "element is not" in msg
        or ("playwright" in msg and ("error" in msg or "crash" in msg or "disconnected" in msg))
        or ("browser" in msg and ("crash" in msg or "disconnected" in msg))
    ):
        return {
            "category": "browser_error",
            "retry_hint": (
                "Browser element not found or page state changed. "
                "Take a fresh snapshot before retrying — do NOT reuse "
                "element refs from previous turns."
            ),
            "is_permanent": False,
        }

    if "safety" in msg or "policy violation" in msg or "content filter" in msg or "blocked by" in msg or "filtered" in msg:
        return {
            "category": "policy_violation",
            "retry_hint": "Request blocked by safety filters. Do not retry this specific request.",
            "is_permanent": True,
        }

    if "quota" in msg or "limit exceeded" in msg or "insufficient funds" in msg or "billing" in msg:
        return {
            "category": "quota_exceeded",
            "retry_hint": "Account quota or credit limit reached. Switch tools or contact admin.",
            "is_permanent": True,
        }

    if "too large" in msg or "too many tokens" in msg or "context_length_exceeded" in msg or "413" in msg or "payload too large" in msg:
        return {
            "category": "payload_too_large",
            "retry_hint": "The data is too large for the tool. Try processing in smaller chunks.",
            "is_permanent": True,
        }

    if isinstance(error, PermissionError) or "permission denied" in msg or "access denied" in msg or "eacces" in msg:
        return {
            "category": "access_denied",
            "retry_hint": "Filesystem or OS permission denied. The agent cannot fix this directly.",
            "is_permanent": True,
        }

    return {
        "category": "unknown",
        "retry_hint": "Unexpected error. Try a different approach.",
        "is_permanent": False,
    }


def is_permanent_category(category: str) -> bool:
    """Return True if the error category represents a permanent failure."""
    return category in _PERMANENT_CATEGORIES
