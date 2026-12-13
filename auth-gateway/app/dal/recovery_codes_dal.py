"""Data-access layer for the recovery_codes table."""

from __future__ import annotations

from uuid import UUID

import asyncpg
import bcrypt


def _hash_code(code: str) -> str:
    return bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode()


def _check_code(code: str, hashed: str) -> bool:
    return bcrypt.checkpw(code.encode(), hashed.encode())


async def store_codes(
    conn: asyncpg.Connection,
    user_id: UUID,
    plaintext_codes: list[str],
) -> None:
    """Hash and store a fresh set of recovery codes, replacing any existing ones."""
    await conn.execute(
        "DELETE FROM auth_gateway.recovery_codes WHERE user_id = $1",
        user_id,
    )
    for code in plaintext_codes:
        await conn.execute(
            """
            INSERT INTO auth_gateway.recovery_codes (user_id, code_hash)
            VALUES ($1, $2)
            """,
            user_id,
            _hash_code(code),
        )


async def verify_and_consume(
    conn: asyncpg.Connection,
    user_id: UUID,
    code: str,
) -> bool:
    """Check a recovery code against stored hashes. Of two requests at once only one can use it."""
    rows = await conn.fetch(
        """
        SELECT id, code_hash
        FROM auth_gateway.recovery_codes
        WHERE user_id = $1 AND used_at IS NULL
        """,
        user_id,
    )
    for row in rows:
        if _check_code(code, row["code_hash"]):
            result = await conn.execute(
                "UPDATE auth_gateway.recovery_codes SET used_at = NOW() WHERE id = $1 AND used_at IS NULL",
                row["id"],
            )
            return result != "UPDATE 0"
    return False


async def remaining_count(conn: asyncpg.Connection, user_id: UUID) -> int:
    """Return the number of unused recovery codes for a user."""
    row = await conn.fetchrow(
        """
        SELECT COUNT(*) AS cnt
        FROM auth_gateway.recovery_codes
        WHERE user_id = $1 AND used_at IS NULL
        """,
        user_id,
    )
    return int(row["cnt"]) if row else 0


async def delete_all(conn: asyncpg.Connection, user_id: UUID) -> None:
    """Remove all recovery codes for a user."""
    await conn.execute(
        "DELETE FROM auth_gateway.recovery_codes WHERE user_id = $1",
        user_id,
    )
