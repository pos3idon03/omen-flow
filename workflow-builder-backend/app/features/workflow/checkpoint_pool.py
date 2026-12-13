"""Singleton LangGraph Postgres checkpointer backed by an async connection pool.

A single :class:`psycopg.AsyncConnection` held open across long LLM calls is often
closed by Postgres, PgBouncer, or cloud proxies while idle. LangGraph's
:class:`~langgraph.checkpoint.postgres.aio.AsyncPostgresSaver` accepts
:class:`psycopg_pool.AsyncConnectionPool`; each checkpoint read/write checks out a
connection and returns it, avoiding stale handles after idle gaps.
"""

from __future__ import annotations

import asyncio
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from app.utils.config import get_checkpoint_connect_timeout, get_env_int
from app.utils.logger import get_logger

logger = get_logger(__name__)

_init_lock = asyncio.Lock()
_pool: AsyncConnectionPool | None = None
_saver: AsyncPostgresSaver | None = None


def _checkpoint_uri() -> str:
    return os.getenv("CHECKPOINT_DB_URI", "").strip()


def are_checkpoints_kept() -> bool:
    """Whether this installation has a store for them, which may be down."""
    return bool(_checkpoint_uri())


async def is_store_down() -> bool:
    """Whether checkpoints are kept, but cannot be read now. ``get_async_postgres_saver`` does not tell that apart."""
    return are_checkpoints_kept() and await get_async_postgres_saver() is None


def _pool_max_size() -> int:
    return max(2, min(50, get_env_int("CHECKPOINT_POOL_MAX_SIZE", 10)))


async def get_async_postgres_saver() -> AsyncPostgresSaver | None:
    """Return a shared :class:`AsyncPostgresSaver`, or ``None`` if checkpointing is disabled.

    Uses :envvar:`CHECKPOINT_DB_URI`. On repeated failures, logs and returns ``None``
    (workflows compile without persistence), matching previous behaviour.
    """
    global _pool, _saver

    checkpoint_uri = _checkpoint_uri()
    if not checkpoint_uri:
        logger.warning(
            "CHECKPOINT_DB_URI is not set. Workflow interrupts (human-in-the-loop, "
            "clarification) will NOT be resumable across requests. Set this env var "
            "to a Postgres connection string to enable conversation persistence."
        )
        return None

    async with _init_lock:
        if _saver is not None:
            return _saver

        timeout = get_checkpoint_connect_timeout()
        max_attempts = 3

        for attempt in range(1, max_attempts + 1):
            pool: AsyncConnectionPool | None = None
            try:
                pool = AsyncConnectionPool(
                    conninfo=checkpoint_uri,
                    kwargs={
                        "autocommit": True,
                        "prepare_threshold": None,
                        "connect_timeout": timeout,
                    },
                    min_size=1,
                    max_size=_pool_max_size(),
                    open=False,
                    timeout=float(timeout),
                    check=AsyncConnectionPool.check_connection,
                )
                await pool.open()
                saver = AsyncPostgresSaver(pool)
                await saver.setup()
                _pool = pool
                _saver = saver
                logger.info(
                    "Checkpoint Postgres pool ready (max_size=%s)",
                    pool.max_size,
                )
                return _saver
            except Exception as exc:
                if pool is not None:
                    await pool.close()
                if attempt < max_attempts:
                    delay = 2 * attempt
                    logger.warning(
                        "Checkpoint DB pool attempt %s/%s failed (%s), retrying in %ss...",
                        attempt,
                        max_attempts,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.warning(
                        "Checkpoint DB unavailable after %s attempts, compiling without "
                        "persistence: %s. If running in Docker, ensure the container can "
                        "reach the DB (e.g. Supabase). You can increase "
                        "CHECKPOINT_CONNECT_TIMEOUT (default 15s) for slow networks.",
                        max_attempts,
                        exc,
                    )
                    break

        return None


async def close_checkpoint_pool() -> None:
    """Close the checkpoint pool (e.g. application shutdown)."""
    global _pool, _saver

    async with _init_lock:
        pool = _pool
        _pool = None
        _saver = None

    if pool is not None:
        await pool.close()
        logger.info("Checkpoint Postgres pool closed")
