"""The models of OpenRouter that only draw. They are asked at ``/images``: its chat does not take them.

Everything that is asked here is asked once: an image that was drawn is paid, whether or not it arrives.
"""

import asyncio
import base64
import binascii
import json
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from langchain_core.messages import AIMessage

from app.utils.errors import IMAGE_LATE, IMAGE_UNUSABLE, ImageNotMadeError, WorkflowBuilderError
from app.utils.llm_compat.base import TIMEOUT_SECONDS
from app.utils.llm_compat.openai_image import caption, image_prompt
from app.utils.logger import get_logger
from app.utils.model_calls import count_call
from app.utils.model_errors import SENTENCES
from app.utils.url_validator import checked_transport

logger = get_logger(__name__)

_URL = "https://openrouter.ai/api/v1"
_MAX_BYTES = 50 * 1024 * 1024  # an image of 4K as PNG, in base64
_MOST_IMAGES = 4  # one is asked for
_KINDS = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF8", "gif"))

_NOT_ALLOWED = (
    "The AI provider refused this: the API key may not use this model, its spending limit is reached, or the request is "
    "not allowed. Check the key at the provider, or change the request."
)
_REFUSED = "The AI provider refused the request. Change its text or the image options of the agent, or choose another model."


def _client() -> httpx.AsyncClient:
    # Redirects are not followed: the key would go along.
    return httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS, connect=10), transport=checked_transport())


def _place(api_key: str | None, api_base: str | None) -> tuple[str, dict[str, str]]:
    """The address and the headers. Only OpenRouter itself gets the key of this server."""
    key = api_key or (None if api_base else os.getenv("OPENROUTER_API_KEY")) or "none"
    return (api_base or _URL).rstrip("/"), {"Authorization": f"Bearer {key}"}


def _reason(status: int) -> str:
    kind = {401: "key", 402: "spending limit", 404: "unknown model", 429: "too many requests"}.get(status)
    if kind:
        return SENTENCES[kind]
    if status == 403:
        return _NOT_ALLOWED
    if status in (504, 524):  # whoever draws may still be at it
        return IMAGE_LATE
    return _REFUSED if 400 <= status < 500 else SENTENCES["provider down"]


async def check_key(api_key: str | None, api_base: str | None) -> None:
    """Raise with a clear sentence when OpenRouter does not take this key. It costs nothing."""
    base, headers = _place(api_key, api_base)
    try:
        async with _client() as client:
            status = (await client.get(f"{base}/key", headers=headers, timeout=15)).status_code
    except httpx.HTTPError as exc:
        logger.warning("The key check of OpenRouter failed: %s", type(exc).__name__)
        raise WorkflowBuilderError(SENTENCES["unreachable"], status_code=502) from None
    if status != 200:
        raise WorkflowBuilderError(_reason(status), status_code=502)


class OpenRouterImageModel:
    """In the place of a chat model, as ``OpenAIImageChatWrapper``. ``options`` says what to send next to the prompt."""

    only_draws = True

    def __init__(
        self, name: str, *, api_key: str | None, api_base: str | None, options: Callable[[], Awaitable[dict[str, Any]]],
    ) -> None:
        self.name = name
        self._api_key, self._api_base, self._options = api_key, api_base, options

    def bind_tools(self, tools: Any, **_: Any) -> "OpenRouterImageModel":
        return self

    def bind(self, **_: Any) -> "OpenRouterImageModel":
        return self

    async def ainvoke(self, messages: list[Any], **_: Any) -> AIMessage:
        prompt = image_prompt(messages)
        body = {"model": self.name, "prompt": prompt, **await self._options()}
        began = datetime.now(UTC)
        answer = await self._draw(body)
        images = _images(answer)
        reply = AIMessage(
            caption(prompt),
            additional_kwargs={"images": images}, response_metadata={"token_usage": _usage(answer)},
        )
        await count_call(reply, f"openrouter/{self.name}", began)  # before the check: what cannot be shown is paid too
        if not images:
            raise ImageNotMadeError(IMAGE_UNUSABLE)
        return reply

    async def _draw(self, body: dict[str, Any]) -> dict[str, Any]:
        base, headers = _place(self._api_key, self._api_base)
        content = bytearray()
        try:
            async with (
                asyncio.timeout(TIMEOUT_SECONDS), _client() as client,
                client.stream("POST", f"{base}/images", json=body, headers=headers) as response,
            ):
                if response.status_code != 200:
                    logger.warning("OpenRouter drew no image: status %d", response.status_code)
                    raise ImageNotMadeError(_reason(response.status_code))
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > _MAX_BYTES:
                        raise ImageNotMadeError(IMAGE_UNUSABLE)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise ImageNotMadeError(SENTENCES["unreachable"]) from None
        except (httpx.HTTPError, TimeoutError) as exc:
            logger.warning("The answer of OpenRouter to a request for an image was lost: %s", type(exc).__name__)
            raise ImageNotMadeError(IMAGE_LATE) from None
        return await asyncio.to_thread(_json, bytes(content))


def _json(content: bytes) -> dict[str, Any]:
    try:
        answer = json.loads(content)
    except (ValueError, RecursionError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _images(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """As ``image_upload`` takes them. Their kind is read from the image: what is said about it can be missing or wrong."""
    data = answer.get("data")
    found = []
    for item in data[:_MOST_IMAGES] if isinstance(data, list) else []:
        text = item.get("b64_json") if isinstance(item, dict) else None
        if isinstance(text, str) and (kind := _kind(text)):
            found.append({"image_url": {"url": f"data:image/{kind};base64,{text}"}})
    return found


def _kind(text: str) -> str | None:
    try:
        beginning = base64.b64decode(text[:16], validate=True)
    except (binascii.Error, ValueError):
        return None
    if beginning.startswith(b"RIFF") and beginning.endswith(b"WEBP"):
        return "webp"
    return next((kind for mark, kind in _KINDS if beginning.startswith(mark)), None)


def _usage(answer: dict[str, Any]) -> dict[str, Any]:
    said = answer.get("usage")
    said = said if isinstance(said, dict) else {}
    tokens = {
        name: said[name] for name in ("prompt_tokens", "completion_tokens", "total_tokens")
        if type(said.get(name)) is int and 0 <= said[name] < 2**31
    }
    return tokens | {"cost": said.get("cost")}  # checked where it is counted
