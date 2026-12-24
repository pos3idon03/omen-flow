"""OpenRouter as the tests see it: its public lists as it really sent them (shortened), its key check and its Images API."""

import base64
import json
from pathlib import Path

import httpx

LISTS = json.loads((Path(__file__).parents[2] / "fixtures/openrouter_media.json").read_text())
FLUX, FLUX_VIDEO = "black-forest-labs/flux-3-1-image", "black-forest-labs/flux-3-1-video"
GEMINI, VECTOR, GPT_IMAGE = "google/gemini-3-pro-image", "recraft/recraft-v4-vector", "openai/gpt-image-2"
CHAT_MODELS = {"data": [
    {"id": "openai/gpt-4o", "architecture": {"output_modalities": ["text"]}, "pricing": {"prompt": "0.0000025", "completion": "0.00001"}},
]}
LINK = "https://files.example/storage/v1/object/sign/x/a.png?token=t"
PNG, JPEG = b"\x89PNG\r\n\x1a\n" + b"p" * 20, b"\xff\xd8\xff\xe0" + b"j" * 20


def drawn(image: bytes = PNG, media_type: str | None = "image/png", **usage) -> dict:
    """An answer of the Images API, in the form that its documentation shows."""
    return {
        "created": 1748372400,
        "data": [{"b64_json": base64.b64encode(image).decode(), **({"media_type": media_type} if media_type else {})}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 4175, "total_tokens": 4175, "cost": 0.01125} | usage,
    }


def streamed(content: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(status, stream=httpx.ByteStream(json.dumps(content).encode()))


class OpenRouter:
    """``lists_down``: the public lists do not answer. ``answer``: of the Images API, or a status, a response, or an error to raise."""

    def __init__(self) -> None:
        self.lists = {"models": CHAT_MODELS, **LISTS}
        self.lists_down, self.key_status = False, 200
        self.answer = drawn()
        self.listed: list[str] = []
        self.keys: list[tuple[str, str]] = []  # the address and the key of each check
        self.paid: list[httpx.Request] = []

    async def public(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and "authorization" not in request.headers
        path = str(request.url).removeprefix("https://openrouter.ai/api/v1/")
        self.listed.append(path)
        if self.lists_down:
            return httpx.Response(500)
        return streamed(self.lists[path]) if path in self.lists else httpx.Response(404)

    async def private(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.keys.append((str(request.url), request.headers["authorization"]))
            return httpx.Response(self.key_status, json={"data": {}})
        self.paid.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, httpx.Response):
            return self.answer
        if isinstance(self.answer, int):
            return streamed({"error": {"code": self.answer, "message": "secret text sk-own"}}, self.answer)
        return streamed(self.answer)

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.paid]
