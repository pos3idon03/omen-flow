"""Session and rate-limiting utilities for Yahoo Finance API calls.

yfinance >=1.3 uses curl_cffi internally, which is incompatible with
requests-cache sessions.  Instead of injecting a custom session, we let
yfinance manage its own HTTP transport and provide only:

- ``get_ticker(symbol)`` — returns a ``yf.Ticker`` with a lightweight LRU cache.
- ``throttle()`` — simple sleep-based rate limiter to avoid Yahoo 429s.
"""

from __future__ import annotations

import functools
import os
import time
import threading

import yfinance as yf


_THROTTLE_SECONDS: float = float(os.getenv("YF_THROTTLE_SECONDS", "0.35"))
_TICKER_CACHE_SIZE: int = int(os.getenv("YF_TICKER_CACHE_SIZE", "256"))

_throttle_lock = threading.Lock()
_last_call_ts: float = 0.0


def throttle() -> None:
    """Block the caller until at least ``_THROTTLE_SECONDS`` have elapsed
    since the previous call, preventing Yahoo Finance rate-limit errors."""
    global _last_call_ts
    with _throttle_lock:
        now = time.monotonic()
        elapsed = now - _last_call_ts
        if elapsed < _THROTTLE_SECONDS:
            time.sleep(_THROTTLE_SECONDS - elapsed)
        _last_call_ts = time.monotonic()


@functools.lru_cache(maxsize=_TICKER_CACHE_SIZE)
def get_ticker(symbol: str) -> yf.Ticker:
    """Return a (cached) ``yf.Ticker`` for *symbol*."""
    return yf.Ticker(symbol.upper())


def get_session() -> None:
    """No-op kept for backward compatibility with api_server warm-up call.

    Previously returned a ``requests_cache.CachedSession``, but yfinance now
    uses curl_cffi which is incompatible with requests-cache.
    """
    return None
