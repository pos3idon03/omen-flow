"""Data-access layer for the two_factor_settings table (TOTP-based)."""

from __future__ import annotations

from uuid import UUID

import asyncpg


async def get_settings(conn: asyncpg.Connection, user_id: UUID) -> dict | None:
    """Return the 2FA settings row for a user, or None."""
    row = await conn.fetchrow(
        """
        SELECT id, user_id, totp_secret_encrypted, is_enabled, totp_verified,
               verified_at, created_at, updated_at
        FROM auth_gateway.two_factor_settings
        WHERE user_id = $1
        """,
        user_id,
    )
    return dict(row) if row else None


async def upsert_secret(
    conn: asyncpg.Connection,
    user_id: UUID,
    totp_secret_encrypted: str,
) -> dict:
    """Create or update the encrypted TOTP secret for a user (unverified)."""
    row = await conn.fetchrow(
        """
        INSERT INTO auth_gateway.two_factor_settings (user_id, totp_secret_encrypted, is_enabled, totp_verified)
        VALUES ($1, $2, FALSE, FALSE)
        ON CONFLICT (user_id) DO UPDATE
            SET totp_secret_encrypted = EXCLUDED.totp_secret_encrypted,
                is_enabled   = FALSE,
                totp_verified = FALSE,
                verified_at  = NULL,
                updated_at   = NOW()
        RETURNING id, user_id, totp_secret_encrypted, is_enabled, totp_verified,
                  verified_at, created_at, updated_at
        """,
        user_id,
        totp_secret_encrypted,
    )
    return dict(row)


async def enable(conn: asyncpg.Connection, user_id: UUID) -> bool:
    """Mark 2FA as enabled and verified. Returns True if row existed."""
    result = await conn.execute(
        """
        UPDATE auth_gateway.two_factor_settings
        SET is_enabled   = TRUE,
            totp_verified = TRUE,
            verified_at  = NOW(),
            updated_at   = NOW()
        WHERE user_id = $1
        """,
        user_id,
    )
    return result != "UPDATE 0"


async def disable(conn: asyncpg.Connection, user_id: UUID) -> bool:
    """Delete the 2FA settings row. Returns True if row existed."""
    result = await conn.execute(
        """
        DELETE FROM auth_gateway.two_factor_settings
        WHERE user_id = $1
        """,
        user_id,
    )
    return result != "DELETE 0"


async def is_enabled(conn: asyncpg.Connection, user_id: UUID) -> bool:
    """Return True if 2FA is enabled for the user."""
    row = await conn.fetchrow(
        """
        SELECT is_enabled
        FROM auth_gateway.two_factor_settings
        WHERE user_id = $1
        """,
        user_id,
    )
    return bool(row and row["is_enabled"])


async def get_encrypted_secret(conn: asyncpg.Connection, user_id: UUID) -> str | None:
    """Return the encrypted TOTP secret for an enabled user, or None."""
    row = await conn.fetchrow(
        """
        SELECT totp_secret_encrypted
        FROM auth_gateway.two_factor_settings
        WHERE user_id = $1 AND is_enabled = TRUE
        """,
        user_id,
    )
    return row["totp_secret_encrypted"] if row else None


async def get_unverified_secret(conn: asyncpg.Connection, user_id: UUID) -> str | None:
    """Return the encrypted TOTP secret for a pending (unverified) setup, or None."""
    row = await conn.fetchrow(
        """
        SELECT totp_secret_encrypted
        FROM auth_gateway.two_factor_settings
        WHERE user_id = $1 AND totp_verified = FALSE
        """,
        user_id,
    )
    return row["totp_secret_encrypted"] if row else None
