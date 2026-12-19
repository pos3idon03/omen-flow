"""Redis connection manager for the job queue and rate limiting."""

import asyncio
import os
from dataclasses import replace
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from arq.connections import ArqRedis, create_pool
from arq.connections import RedisSettings as ArqRedisSettings
from arq.constants import in_progress_key_prefix
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError, TimeoutError, WatchError

from app.utils.logger import get_logger

logger = get_logger(__name__)

RETRY_SECONDS = 5
WARN_SECONDS = 300


def redis_settings() -> ArqRedisSettings:
    """Connection settings from ``REDIS_URL`` and ``REDIS_PASSWORD``.

    A password in the URL wins, and an empty one (``redis://:@host``) says that
    this Redis has none. Without either, ``REDIS_PASSWORD`` is used, as it is.
    The user name and password in the URL must be percent-encoded.
    """
    parsed = urlparse(os.getenv("REDIS_URL", "redis://redis:6379/0"))
    password = os.getenv("REDIS_PASSWORD") if parsed.password is None else unquote(parsed.password)
    return ArqRedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=int(parsed.path.lstrip("/") or 0),
        username=unquote(parsed.username or "") or None,
        password=password or None,
        ssl=parsed.scheme == "rediss",
    )


def worker_redis_settings() -> ArqRedisSettings:
    """``redis_settings`` for the loop of the worker, which ends at the first error that reaches it and takes no job any more.

    Only for that loop: elsewhere a command without an answer is not sent again, as it may have queued a run.
    """
    return replace(
        redis_settings(), retry_on_error=[ConnectionError, TimeoutError, OSError],
        retry=Retry(ExponentialBackoff(cap=5, base=0.5), 20),
    )


def outlive_lost_connections(pool: ArqRedis) -> None:
    """Let arq's loop, whose connections these are, go on where the settings alone do not see to it.

    That is when a connection breaks while it is made, or while the loop takes a job (``_TakingPipeline``).
    Never queue jobs through this pool: a lost connection would look like a job that exists already.
    """
    connections = pool.connection_pool
    ensure = connections.ensure_connection

    async def ensure_connection(connection: Any) -> None:
        await connection.retry.call_with_retry(lambda: ensure(connection), lambda error: connection.disconnect())

    connections.ensure_connection = ensure_connection
    pool.pipeline = lambda transaction=True, shard_hint=None: _TakingPipeline(
        connections, pool.response_callbacks, transaction, shard_hint,
    )


class _TakingPipeline(Pipeline):
    """Nothing is sent again after WATCH: what was read may be out of date. So the job is left for the next look at the queue.

    shortcut: one worker only, as its mark on a job is removed when nobody knows whether it was made.
    """

    async def immediate_execute_command(self, *args: Any, **options: Any) -> Any:
        try:
            return await super().immediate_execute_command(*args, **options)
        except WatchError:  # which arq does not expect from a read. "It exists" is what makes it leave the job
            return 1 if args[0] == "EXISTS" else None

    async def execute(self, raise_on_error: bool = True) -> list[Any]:
        marks = [args[1] for args, _ in self.command_stack if args[0] == "PSETEX" and args[1].startswith(in_progress_key_prefix)]
        try:
            return await super().execute(raise_on_error)
        except WatchError as error:
            if marks and error.__context__:  # the connection broke. Without a context somebody else has the job
                await Redis(connection_pool=self.connection_pool).delete(*marks)
            raise


class RedisManager:
    """Singleton managing both a raw ``redis.asyncio`` client and an arq pool."""

    def __init__(self) -> None:
        self._redis: Optional[Redis] = None
        self._arq_pool: Optional[ArqRedis] = None

    async def connect(self) -> None:
        """Both connections, or an error and neither of them."""
        settings = redis_settings()

        client = Redis(
            host=settings.host,
            port=settings.port,
            db=settings.database,
            username=settings.username,
            password=settings.password,
            ssl=settings.ssl,
            decode_responses=True,
        )
        try:
            await client.ping()
            self._arq_pool = await create_pool(settings)
        except BaseException:
            await client.aclose()
            raise
        self._redis = client
        logger.info("Redis connected: %s:%s/%s (ssl=%s)", settings.host, settings.port, settings.database, settings.ssl)

    async def keep_connecting(self) -> None:
        """``connect`` as soon as Redis answers.

        Compose starts Redis first, but after a reboot Docker starts every container at once.
        While it stays away, the log says so every few minutes, by the type of the error: its
        text can hold the address.
        """
        clock = asyncio.get_running_loop().time
        warned = clock()  # the caller has just said it
        while True:
            await asyncio.sleep(RETRY_SECONDS)
            try:
                await self.connect()
                return
            except Exception as exc:
                if clock() - warned >= WARN_SECONDS:
                    warned = clock()
                    logger.warning("Redis still not there, the queue is off: error=%s", type(exc).__name__)

    async def disconnect(self) -> None:
        if self._arq_pool is not None:
            await self._arq_pool.aclose()
            self._arq_pool = None
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        logger.info("Redis connections closed")

    @property
    def redis(self) -> Redis:
        if self._redis is None:
            raise RuntimeError("Redis not connected. Call connect() first.")
        return self._redis

    @property
    def arq_pool(self) -> ArqRedis:
        if self._arq_pool is None:
            raise RuntimeError("arq pool not initialised. Call connect() first.")
        return self._arq_pool


redis_manager = RedisManager()
