"""Proactive Nango token refresh loop.

Periodically forces a token refresh for every stored Nango connection so that
integrations remain valid even when not actively used.  Without this, providers
with refresh-token inactivity policies (e.g. Microsoft 90-day, Google 6-month)
would silently invalidate idle connections.
"""

import asyncio
import os
from typing import Any

import httpx

from app.dal import nango_connection_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_INTERVAL_SECONDS = 43200  # 12 hours
_TIMEOUT = 30.0
_INTER_REQUEST_DELAY = 1.0  # seconds between per-connection requests


def _get_interval() -> int:
    return int(
        os.environ.get("NANGO_TOKEN_REFRESH_INTERVAL_SECONDS", _DEFAULT_INTERVAL_SECONDS)
    )


def _get_server_url() -> str:
    return os.environ.get("NANGO_SERVER_URL", "http://nango-server:3003").rstrip("/")


def _get_secret_key() -> str:
    key = os.environ.get("NANGO_SECRET_KEY", "")
    if not key:
        raise RuntimeError("NANGO_SECRET_KEY environment variable is not set")
    return key


async def refresh_single_connection(row: dict[str, Any]) -> bool:
    """Force-refresh the token for a single Nango connection.

    Returns True on success, False on failure (error is persisted to DB).
    """
    connection_id = row["connection_id"]
    provider_config_key = row["provider_config_key"]
    row_id = row["id"]

    base_url = _get_server_url()
    secret = _get_secret_key()

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{base_url}/connection/{connection_id}",
                headers={"Authorization": f"Bearer {secret}"},
                params={
                    "provider_config_key": provider_config_key,
                    "force_refresh": "true",
                },
            )
            resp.raise_for_status()

        await nango_connection_dal.update_connection_health(row_id, error=None)
        return True

    except httpx.HTTPStatusError as exc:
        error_msg = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
        logger.warning(
            "Token refresh failed for connection_id=%s (user=%s, tool=%s): %s",
            connection_id, row.get("user_id"), row.get("source_tool"), error_msg,
        )
        await nango_connection_dal.update_connection_health(row_id, error=error_msg)
        return False

    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"
        logger.warning(
            "Token refresh failed for connection_id=%s (user=%s, tool=%s): %s",
            connection_id, row.get("user_id"), row.get("source_tool"), error_msg,
        )
        await nango_connection_dal.update_connection_health(row_id, error=error_msg)
        return False


async def refresh_all_connections() -> dict[str, int]:
    """Refresh tokens for all stored Nango connections.

    Returns a summary dict with keys: total, refreshed, failed.
    """
    connections = await nango_connection_dal.get_all_connections()
    total = len(connections)
    refreshed = 0
    failed = 0

    for conn in connections:
        success = await refresh_single_connection(conn)
        if success:
            refreshed += 1
        else:
            failed += 1
        if total > 1:
            await asyncio.sleep(_INTER_REQUEST_DELAY)

    logger.info(
        "Nango token refresh cycle complete: total=%d refreshed=%d failed=%d",
        total, refreshed, failed,
    )
    return {"total": total, "refreshed": refreshed, "failed": failed}


async def nango_token_refresh_loop() -> None:
    """Background loop that refreshes all Nango tokens on a fixed interval."""
    interval = _get_interval()
    logger.info(
        "Nango token refresh loop started (interval=%ds)", interval,
    )

    try:
        await refresh_all_connections()
    except Exception as exc:
        logger.error("Nango token refresh (initial) error: %s", exc)

    while True:
        await asyncio.sleep(interval)
        try:
            await refresh_all_connections()
        except Exception as exc:
            logger.error("Nango token refresh loop error: %s", exc)
