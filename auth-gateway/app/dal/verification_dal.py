"""Data-access layer for the verification_codes table."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

import asyncpg


async def create_code(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    code: str,
    purpose: str,
    expires_at: datetime,
) -> UUID:
    """Insert a new verification code and return its id."""
    row = await conn.fetchrow(
        """
        INSERT INTO auth_gateway.verification_codes (user_id, code, purpose, expires_at)
        VALUES ($1, $2, $3, $4)
        RETURNING id
        """,
        user_id,
        code,
        purpose,
        expires_at,
    )
    return row["id"]


async def get_valid_code(
    conn: asyncpg.Connection,
    *,
    code: str,
    purpose: str,
) -> dict | None:
    """Return an unused, non-expired code row or None."""
    row = await conn.fetchrow(
        """
        SELECT id, user_id, code, purpose, expires_at, used_at, created_at
        FROM auth_gateway.verification_codes
        WHERE code = $1
          AND purpose = $2
          AND used_at IS NULL
          AND expires_at > NOW()
        ORDER BY created_at DESC
        LIMIT 1
        """,
        code,
        purpose,
    )
    return dict(row) if row else None


async def get_valid_code_for_user(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    code: str,
    purpose: str,
) -> dict | None:
    """Return an unused, non-expired code row for a specific user or None."""
    row = await conn.fetchrow(
        """
        SELECT id, user_id, code, purpose, expires_at, used_at, created_at
        FROM auth_gateway.verification_codes
        WHERE user_id = $1
          AND code = $2
          AND purpose = $3
          AND used_at IS NULL
          AND expires_at > NOW()
        ORDER BY created_at DESC
        LIMIT 1
        """,
        user_id,
        code,
        purpose,
    )
    return dict(row) if row else None


async def mark_used(conn: asyncpg.Connection, code_id: UUID) -> None:
    """Mark a verification code as used."""
    await conn.execute(
        """
        UPDATE auth_gateway.verification_codes
        SET used_at = NOW()
        WHERE id = $1
        """,
        code_id,
    )


async def invalidate_codes_for_user(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    purpose: str,
) -> None:
    """Invalidate all pending codes for a user/purpose combination."""
    await conn.execute(
        """
        UPDATE auth_gateway.verification_codes
        SET used_at = NOW()
        WHERE user_id = $1
          AND purpose = $2
          AND used_at IS NULL
        """,
        user_id,
        purpose,
    )


async def cleanup_expired(conn: asyncpg.Connection) -> int:
    """Delete expired verification codes. Returns number deleted."""
    result = await conn.execute(
        """
        DELETE FROM auth_gateway.verification_codes
        WHERE expires_at < NOW()
        """,
    )
    count_str = result.split()[-1] if result else "0"
    return int(count_str)
