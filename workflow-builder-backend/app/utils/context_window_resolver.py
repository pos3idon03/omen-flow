"""Resolve model context window sizes using LiteLLM's model catalog."""

from functools import lru_cache

import litellm


@lru_cache(maxsize=256)
def get_context_window(model_name: str) -> int | None:
    """Return the input context window size for a model, or None if unknown.

    Uses ``litellm.get_model_info()`` to retrieve ``max_input_tokens``
    which represents the true input context window.  Falls back to
    ``litellm.get_max_tokens()`` (output limit) only when model info
    is unavailable.
    """
    if not model_name:
        return None
    try:
        info = litellm.get_model_info(model_name)
        max_input = info.get("max_input_tokens")
        if max_input:
            return int(max_input)
    except Exception:
        pass
    try:
        return litellm.get_max_tokens(model_name)
    except Exception:
        return None
