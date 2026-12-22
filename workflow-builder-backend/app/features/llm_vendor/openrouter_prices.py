"""The public price list of OpenRouter. LiteLLM's catalog has only a few of its models."""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from time import monotonic as _now
from typing import Any

import httpx

from app.utils.logger import get_logger

logger = get_logger(__name__)

_URL = "https://openrouter.ai/api/v1/models"
_TIMEOUT_SECONDS = 4  # for all of it: the form waits
_MAX_BYTES = 10 * 1024 * 1024  # it is 1 MB today
_KEEP_SECONDS = 3600
_WAIT_AFTER_FAILURE_SECONDS = 60
_WARN_AGAIN_SECONDS = 24 * 3600
_MODEL_ID = re.compile(r"[A-Za-z0-9._:~/-]{1,200}")

# Cost in USD per token of the input, the output, and the input from the cache, each None when it is not known.
Costs = tuple[float | None, float | None, float | None]
UNKNOWN: Costs = (None, None, None)


class _UnusableListError(ValueError):
    """The answer is not a price list. The text is ours, and never a part of the answer."""


@dataclass
class _Cache:
    prices: dict[str, Costs] = field(default_factory=dict)
    fetched_at: float = 0.0
    next_fetch_at: float = 0.0
    next_warning_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_cache = _Cache()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=False)


async def get_prices() -> dict[str, Costs]:
    """The costs by model id, in small letters. An older list, or an empty one, when OpenRouter cannot be asked."""
    async with _cache.lock:  # whoever comes during a request gets its answer
        if _now() >= _cache.next_fetch_at:
            try:
                async with asyncio.timeout(_TIMEOUT_SECONDS):
                    _cache.prices = await asyncio.to_thread(_read, await _fetch())
                _cache.fetched_at, _cache.next_warning_at = _now(), 0.0
                _cache.next_fetch_at = _now() + _KEEP_SECONDS
            except (httpx.HTTPError, TimeoutError, _UnusableListError) as exc:
                _cache.next_fetch_at = _now() + _WAIT_AFTER_FAILURE_SECONDS
                _log_failure(exc)
        return _cache.prices


def _log_failure(exc: Exception) -> None:
    """A warning at first and then once a day, as the form asks for a price at every pause in typing."""
    level = logging.DEBUG
    if _now() >= _cache.next_warning_at:
        level, _cache.next_warning_at = logging.WARNING, _now() + _WARN_AGAIN_SECONDS
    reason = type(exc).__name__
    if isinstance(exc, httpx.HTTPStatusError):
        reason = f"status {exc.response.status_code}"
    elif isinstance(exc, _UnusableListError):
        reason = str(exc)
    in_use = f"the copy of {(_now() - _cache.fetched_at) / 3600:.0f} hours ago" if _cache.prices else "LiteLLM's catalog"
    logger.log(level, "The price list of OpenRouter could not be read (%s). In use: %s", reason, in_use)


async def _fetch() -> bytes:
    content = bytearray()
    # Not compressed, and counted as it comes: a small answer could become a huge one.
    async with _client() as client, client.stream("GET", _URL, headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        async for chunk in response.aiter_raw():
            content += chunk
            if len(content) > _MAX_BYTES:
                raise _UnusableListError("too long")
    return bytes(content)


def _read(content: bytes) -> dict[str, Costs]:
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        raise _UnusableListError("not JSON") from None
    models = data.get("data") if isinstance(data, dict) else None
    prices = {
        model["id"].lower(): _costs(model) for model in (models if isinstance(models, list) else [])
        if isinstance(model, dict) and isinstance(model.get("id"), str) and _MODEL_ID.fullmatch(model["id"])
    }
    if not prices:
        raise _UnusableListError("no models")
    return prices


def names_to_suggest(prices: dict[str, Costs]) -> list[str]:
    """The models with a price that can be chatted with: not a batch, nor "openrouter/...", which the app sends without it."""
    return [
        name for name, costs in prices.items()
        if costs != UNKNOWN and not name.endswith(":batch") and not name.startswith("openrouter/")
    ]


def _costs(model: dict[str, Any]) -> Costs:
    pricing, architecture = model.get("pricing"), model.get("architecture")
    if not isinstance(pricing, dict):
        return UNKNOWN
    costs = _usd(pricing.get("prompt")), _usd(pricing.get("completion")), _usd(pricing.get("input_cache_read"))
    if any(costs[:2]):
        return costs
    # Without a cost for tokens it is free, unless it is paid in another way. A search is optional.
    # The list does not say what a song costs, so only a model that writes text is taken for free.
    others = [value for name, value in pricing.items() if name not in ("prompt", "completion", "web_search")]
    writes = architecture.get("output_modalities") if isinstance(architecture, dict) else None
    if any(_usd(value) != 0 for value in others) or writes != ["text"]:
        return UNKNOWN
    return costs


def _usd(value: Any) -> float | None:
    """A cost per token. "-1" is a price that varies, and nothing costs a dollar per token."""
    try:
        cost = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return cost if 0 <= cost < 1 else None
