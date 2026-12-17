"""The asyncpg pool for auth.users and the tables of the gateway."""

import logging
from pathlib import Path
from typing import Optional

import asyncpg

from app.config import get_settings

logger = logging.getLogger(__name__)

_pool: Optional[asyncpg.Pool] = None

SCHEMA = "auth_gateway"


async def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool not initialized")
    return _pool


async def connect() -> None:
    global _pool
    settings = get_settings()
    if settings.auth_provider == "mock":
        logger.info("AUTH_PROVIDER=mock — skipping database connections")
        return

    _pool = await asyncpg.create_pool(
        settings.auth_db_url,
        min_size=1,
        max_size=10,
        command_timeout=60,
        statement_cache_size=0,
        server_settings={"search_path": f"{SCHEMA},public"},
    )
    logger.info("Postgres pool created (schema: %s)", SCHEMA)


async def disconnect() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Postgres pool closed")


async def run_migrations() -> None:
    settings = get_settings()
    if settings.auth_provider == "mock":
        return
    pool = await get_pool()
    migrations_dir = Path(__file__).resolve().parent.parent.parent / "migrations"
    if not migrations_dir.is_dir():
        logger.warning("No migrations directory at %s", migrations_dir)
        return
    sql_files = sorted(migrations_dir.glob("*.sql"))
    async with pool.acquire() as conn:
        await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        await conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {SCHEMA}._schema_migrations (
                id SERIAL PRIMARY KEY,
                filename TEXT NOT NULL UNIQUE,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        for path in sql_files:
            row = await conn.fetchrow(
                f"SELECT 1 FROM {SCHEMA}._schema_migrations WHERE filename = $1",
                path.name,
            )
            if row:
                continue
            body = path.read_text(encoding="utf-8")
            async with conn.transaction():
                await conn.execute(body)
                await conn.execute(
                    f"INSERT INTO {SCHEMA}._schema_migrations (filename) VALUES ($1)",
                    path.name,
                )
            logger.info("Applied migration %s", path.name)
