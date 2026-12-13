"""Redis connection manager for the job queue and rate limiting."""

import asyncio
import os
from typing import Optional
from urllib.parse import unquote, urlparse

from arq.connections import ArqRedis, create_pool
from arq.connections import RedisSettings as ArqRedisSettings
from redis.asyncio import Redis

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
