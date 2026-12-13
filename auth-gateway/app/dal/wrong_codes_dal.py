"""Wrong codes of the second factor (table ``wrong_codes``)."""

from datetime import timedelta
from uuid import UUID

import asyncpg


async def add(conn: asyncpg.Connection, user_id: UUID, challenge_id: str) -> UUID:
    """Count a try, before its code is looked at. Returns its id."""
    row = await conn.fetchrow(
        "INSERT INTO auth_gateway.wrong_codes (user_id, challenge_id) VALUES ($1, $2) RETURNING id", user_id, challenge_id,
    )
    return row["id"]


async def count(conn: asyncpg.Connection, user_id: UUID, challenge_id: str, within: timedelta) -> tuple[int, int]:
    """How many there are for this challenge, and for the person within this time. Forgets the older ones."""
    since = (await conn.fetchrow("SELECT NOW() AS now"))["now"] - within
    await conn.execute("DELETE FROM auth_gateway.wrong_codes WHERE user_id = $1 AND tried_at <= $2", user_id, since)
    rows = await conn.fetch("SELECT challenge_id FROM auth_gateway.wrong_codes WHERE user_id = $1", user_id)
    return sum(row["challenge_id"] == challenge_id for row in rows), len(rows)


async def remove(conn: asyncpg.Connection, try_id: UUID) -> None:
    await conn.execute("DELETE FROM auth_gateway.wrong_codes WHERE id = $1", try_id)


async def remove_all(conn: asyncpg.Connection, user_id: UUID) -> None:
    await conn.execute("DELETE FROM auth_gateway.wrong_codes WHERE user_id = $1", user_id)
