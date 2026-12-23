"""What the requests for images and for videos to OpenRouter have in common: where they go, and why they were refused."""

import os

from app.utils.errors import IMAGE_LATE
from app.utils.model_errors import SENTENCES

_URL = "https://openrouter.ai/api/v1"
_NOT_ALLOWED = (
    "The AI provider refused this: the API key may not use this model, its spending limit is reached, or the request is "
    "not allowed. Check the key at the provider, or change the request."
)


def place(api_key: str | None, api_base: str | None) -> tuple[str, dict[str, str]]:
    """The address and the headers. Only OpenRouter itself gets the key of this server."""
    key = api_key or (None if api_base else os.getenv("OPENROUTER_API_KEY")) or "none"
    return (api_base or _URL).rstrip("/"), {"Authorization": f"Bearer {key}"}


def reason(status: int, refused: str) -> str:
    """Why the provider answered with this status, for people. ``refused``: when nothing more is known."""
    kind = {401: "key", 402: "spending limit", 404: "unknown model", 429: "too many requests"}.get(status)
    if kind:
        return SENTENCES[kind]
    if status == 403:
        return _NOT_ALLOWED
    if status in (504, 524):  # whoever draws may still be at it
        return IMAGE_LATE
    return refused if 400 <= status < 500 else SENTENCES["provider down"]
