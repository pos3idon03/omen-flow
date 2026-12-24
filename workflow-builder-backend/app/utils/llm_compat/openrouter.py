"""What the requests for images and for videos to OpenRouter have in common: where they go, and why they were refused.

What the provider says is only searched for its content filter. No word of it is shown or logged: it can repeat a key or a brief.
"""

import asyncio
import json
import os
from typing import Any

import httpx

from app.utils.errors import IMAGE_LATE, NOT_ALLOWED
from app.utils.model_errors import SENTENCES, is_filtered

_URL = "https://openrouter.ai/api/v1"
_ERROR_BYTES = 64 * 1024
_ERROR_SECONDS = 5


def place(api_key: str | None, api_base: str | None) -> tuple[str, dict[str, str]]:
    """The address and the headers. Only OpenRouter itself gets the key of this server.

    The answers are not to be compressed, and are read as they come: a small one could become a huge one.
    """
    key = api_key or (None if api_base else os.getenv("OPENROUTER_API_KEY")) or "none"
    return (api_base or _URL).rstrip("/"), {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}


async def error_body(response: httpx.Response) -> bytes:
    """What the provider says about its refusal. Empty when it cannot be read, is too long or does not come soon."""
    body = bytearray()
    try:
        async with asyncio.timeout(_ERROR_SECONDS):
            async for chunk in response.aiter_raw():
                body += chunk
                if len(body) > _ERROR_BYTES:
                    return b""
    except (httpx.HTTPError, TimeoutError):
        return b""
    return bytes(body)


def reason(status: int, refused: str, body: bytes = b"") -> str:
    """Why the provider answered with this status, for people. ``refused``: when nothing more is known."""
    kind = {401: "key", 402: "spending limit", 404: "unknown model", 429: "too many requests"}.get(status)
    if kind:
        return SENTENCES[kind]
    said = _read(body)
    late = status in (408, 504, 524)  # whoever draws may still be at it
    otherwise = IMAGE_LATE if late else NOT_ALLOWED if status == 403 else refused if 400 <= status < 500 else SENTENCES["provider down"]
    return why(said.get("error") if isinstance(said, dict) else None, otherwise)


def why(error: Any, otherwise: str) -> str:
    """The sentence about the content filter when this ``error`` of the provider, which can be anything, tells of it."""
    texts, has_reasons = _texts(error)
    return SENTENCES["content filter"] if has_reasons or any(map(is_filtered, texts)) else otherwise


def for_logs(text: str) -> str:
    """The kind of a ``reason``. Each is a sentence of ours, so what is no kind is logged as it is."""
    return next((kind for kind, sentence in SENTENCES.items() if sentence == text), text)


def _texts(error: Any) -> tuple[list[str], bool]:
    """All that says what is wrong, also in the answer of the provider behind OpenRouter. And whether it names the
    ``reasons`` of its moderation."""
    if not isinstance(error, dict):
        return ([error] if isinstance(error, str) else []), False
    more = error.get("metadata")
    more = more if isinstance(more, dict) else {}
    raw = _read(more.get("raw"))
    inner = raw.get("error", raw) if isinstance(raw, dict) else more.get("raw")
    found = [*(own.get(key) for own in (error, inner) if isinstance(own, dict) for key in ("message", "code", "type")), inner]
    return [text for text in found if isinstance(text, str)], bool(more.get("reasons"))


def _read(content: Any) -> Any:
    try:
        return json.loads(content)
    except (TypeError, ValueError, RecursionError):
        return None
