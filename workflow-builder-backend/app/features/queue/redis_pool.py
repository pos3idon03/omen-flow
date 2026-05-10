"""Redis connection manager for the job queue and rate limiting."""

import os
from typing import Optional

from arq.connections import ArqRedis, create_pool
from arq.connections import RedisSettings as ArqRedisSettings
from redis.asyncio import Redis

from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_redis_url(url: str) -> dict:
    """Extract host, port, database, password, and ssl from a redis(s):// URL."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 6379,
        "database": int(parsed.path.lstrip("/") or 0),
        "password": parsed.password,
        "ssl": parsed.scheme == "rediss",
    }


class RedisManager:
    """Singleton managing both a raw ``redis.asyncio`` client and an arq pool."""

    def __init__(self) -> None:
        self._redis: Optional[Redis] = None
        self._arq_pool: Optional[ArqRedis] = None

    async def connect(self) -> None:
        url = os.getenv("REDIS_URL", "redis://redis:6379/0")
        params = _parse_redis_url(url)

        self._redis = Redis(
            host=params["host"],
            port=params["port"],
            db=params["database"],
            password=params["password"],
            ssl=params["ssl"],
            decode_responses=True,
        )
        await self._redis.ping()
        logger.info("Redis connected: %s:%s/%s (ssl=%s)", params["host"], params["port"], params["database"], params["ssl"])

        self._arq_pool = await create_pool(
            ArqRedisSettings(
                host=params["host"],
                port=params["port"],
                database=params["database"],
                password=params["password"],
                ssl=params["ssl"],
            ),
        )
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
