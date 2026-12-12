"""Redis connection manager for the job queue and rate limiting."""

import os
from typing import Optional
from urllib.parse import unquote, urlparse

from arq.connections import ArqRedis, create_pool
from arq.connections import RedisSettings as ArqRedisSettings
from redis.asyncio import Redis

from app.utils.logger import get_logger

logger = get_logger(__name__)


def redis_settings() -> ArqRedisSettings:
    """Connection settings from ``REDIS_URL`` and ``REDIS_PASSWORD``.

    ``REDIS_PASSWORD`` is used as it is. A password inside the URL must be
    percent-encoded, and wins over ``REDIS_PASSWORD``.
    """
    parsed = urlparse(os.getenv("REDIS_URL", "redis://redis:6379/0"))
    return ArqRedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=int(parsed.path.lstrip("/") or 0),
        password=unquote(parsed.password or "") or os.getenv("REDIS_PASSWORD") or None,
        ssl=parsed.scheme == "rediss",
    )


class RedisManager:
    """Singleton managing both a raw ``redis.asyncio`` client and an arq pool."""

    def __init__(self) -> None:
        self._redis: Optional[Redis] = None
        self._arq_pool: Optional[ArqRedis] = None

    async def connect(self) -> None:
        settings = redis_settings()

        self._redis = Redis(
            host=settings.host,
            port=settings.port,
            db=settings.database,
            password=settings.password,
            ssl=settings.ssl,
            decode_responses=True,
        )
        await self._redis.ping()
        logger.info("Redis connected: %s:%s/%s (ssl=%s)", settings.host, settings.port, settings.database, settings.ssl)

        self._arq_pool = await create_pool(settings)
        logger.info("arq pool created")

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
