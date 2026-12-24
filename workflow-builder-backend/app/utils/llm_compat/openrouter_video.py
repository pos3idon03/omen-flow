"""The videos of OpenRouter: order one, ask how far it is, fetch it. Who does that, and when again, is in ``video_jobs``.

An order is paid, so each has a key of its own: the same key with the same body gives the same video, for a day.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Literal
from urllib.parse import urlsplit

import httpx

from app.utils.llm_compat.openrouter import error_body, place
from app.utils.url_validator import checked_transport

VENDOR = "openrouter"
MAX_BYTES = 500 * 1024 * 1024
_MOST_USD = 1_000_000  # more is no cost, and fits in no column
_ANSWER_BYTES = 1024 * 1024
_ANSWER_SECONDS = 120  # the first answer to an order can take long
_FETCH_SECONDS = 1200
_JOB_ID = re.compile(r"(?!\.+$)[A-Za-z0-9._:-]{1,200}")
_OPENROUTER = "openrouter.ai"


class RefusedError(Exception):
    """An answer that stays the same when it is asked again. ``body`` can repeat a prompt or a key: it is only for ``reason``."""

    def __init__(self, status: int, body: bytes = b"") -> None:
        super().__init__(f"status {status}")
        self.status, self.body = status, body


class UnansweredError(Exception):
    """Nobody knows what came of the request: ask again. ``sent``: it may have arrived."""

    def __init__(self, reason: str, *, sent: bool = True) -> None:
        super().__init__(reason)
        self.sent = sent


class NoVideoError(Exception):
    """What came is no MP4, or too large."""


@dataclass(frozen=True)
class Place:
    base: str
    headers: dict[str, str] = field(repr=False)

    @property
    def fingerprint(self) -> str:
        """Tells whether an order was sent with another key. The key cannot be found from it."""
        return hashlib.sha256(self.headers["Authorization"].encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Progress:
    state: Literal["making", "completed", "ended"]
    cost: float | None = None  # in USD, once the provider says it
    error: Any = field(default=None, repr=False)  # why it ended, as the provider says it: only for ``why``


def place_of(api_key: str | None, api_base: str | None) -> Place:
    return Place(*place(api_key, api_base))


def _client() -> httpx.AsyncClient:
    # Redirects are not followed: the key would go along.
    return httpx.AsyncClient(timeout=httpx.Timeout(_ANSWER_SECONDS, connect=10), transport=checked_transport())


async def order(at: Place, key: str, body: dict[str, Any]) -> tuple[str, str | None]:
    """The id of the job, and the address to ask at when the provider names one."""
    # Sorted, as the database does not keep the order of the keys: the body must be the same when it is sent again.
    content = json.dumps(body, sort_keys=True)
    said = await _ask("POST", f"{at.base}/videos", {**at.headers, "Content-Type": "application/json", "Idempotency-Key": key}, content, again=(409,))
    job, address = said.get("id"), said.get("polling_url")
    if not isinstance(job, str) or not _JOB_ID.fullmatch(job):
        raise UnansweredError("no id of a job")
    return job, address if isinstance(address, str) and len(address) < 2000 else None


async def check(at: Place, job: str, address: str | None) -> Progress:
    said = await _ask("GET", _address(at, job, address), at.headers, again=(409, 429))
    status, usage = said.get("status"), said.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    known = type(cost) in (int, float) and 0 <= cost < _MOST_USD
    state = "completed" if status == "completed" else "ended" if status in ("failed", "cancelled", "expired") else "making"
    return Progress(state, float(cost) if known else None, said.get("error"))


async def fetch(at: Place, job: str, address: str | None, into: Path, check_room: Callable[[], None]) -> None:
    """Write the video to this file, as it comes. ``check_room`` raises when the disk is almost full."""

    def write(file: BinaryIO, chunk: bytes) -> None:
        check_room()
        file.write(chunk)

    size, beginning = 0, b""
    await asyncio.to_thread(check_room)
    try:
        async with asyncio.timeout(_FETCH_SECONDS), _client() as client, client.stream(
            "GET", f"{_address(at, job, address)}/content", params={"index": 0}, headers=at.headers,
        ) as response:
            await _check_status(response, again=(404, 409, 429))  # not ready, although it was said to be
            with into.open("wb") as file:
                async for chunk in response.aiter_raw(1 << 20):
                    size += len(chunk)
                    beginning = beginning or chunk[:12]
                    if size > MAX_BYTES or beginning[4:8] != b"ftyp":
                        raise NoVideoError
                    await asyncio.to_thread(write, file, chunk)
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as exc:
        raise UnansweredError(type(exc).__name__) from None
    if not size:
        raise NoVideoError


def _address(at: Place, job: str, address: str | None) -> str:
    """Where to ask about a job. The ``address`` that the provider gave counts only where the key may go: below that of the
    config, or for OpenRouter itself anywhere at it, as it answers in several regions."""
    own = f"{at.base}/videos/{job}"
    if not address or not address.endswith(f"/videos/{job}") or re.search(r"[^!-~]|[\\?#%@]|/\.", address):
        return own
    is_there = address.startswith(f"{at.base}/") or _is_openrouter(at.base) and _is_openrouter(address)
    return address if is_there else own


def _is_openrouter(address: str) -> bool:
    parts = urlsplit(address)
    return parts.scheme == "https" and f".{parts.netloc}".endswith(f".{_OPENROUTER}")


async def _ask(method: str, url: str, headers: dict[str, str], content: str | None = None, *, again: tuple[int, ...]) -> dict[str, Any]:
    answer = bytearray()
    try:
        async with asyncio.timeout(_ANSWER_SECONDS), _client() as client, client.stream(
            method, url, headers=headers, content=content,
        ) as response:
            await _check_status(response, again)
            async for chunk in response.aiter_raw():
                answer += chunk
                if len(answer) > _ANSWER_BYTES:
                    raise UnansweredError("too long")
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.InvalidURL) as exc:
        raise UnansweredError(type(exc).__name__, sent=False) from None
    except (httpx.HTTPError, TimeoutError) as exc:
        raise UnansweredError(type(exc).__name__) from None
    try:
        said = json.loads(answer)
    except (ValueError, RecursionError):
        said = None
    if not isinstance(said, dict):
        raise UnansweredError("not JSON")
    return said


async def _check_status(response: httpx.Response, again: tuple[int, ...]) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status >= 500 or status == 408 or status in again:
        raise UnansweredError(f"status {status}")
    raise RefusedError(status, await error_body(response))
