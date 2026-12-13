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


async def store_pending_secret(
    conn: asyncpg.Connection,
    user_id: UUID,
    totp_secret_encrypted: str,
) -> bool:
    """Store the encrypted TOTP secret of a setup. An active second factor stays as it is, and the answer is False."""
    result = await conn.execute(
        """
        INSERT INTO auth_gateway.two_factor_settings (user_id, totp_secret_encrypted, is_enabled, totp_verified)
        VALUES ($1, $2, FALSE, FALSE)
        ON CONFLICT (user_id) DO UPDATE
            SET totp_secret_encrypted = EXCLUDED.totp_secret_encrypted,
                is_enabled   = FALSE,
                totp_verified = FALSE,
                verified_at  = NULL,
                last_totp_step = NULL,
                updated_at   = NOW()
            WHERE two_factor_settings.is_enabled = FALSE
        """,
        user_id,
        totp_secret_encrypted,
    )
    return result != "INSERT 0 0"


async def enable(conn: asyncpg.Connection, user_id: UUID, step: int) -> bool:
    """Mark 2FA as enabled, with the time step of the code that confirmed it. Returns True if row existed."""
    result = await conn.execute(
        """
        UPDATE auth_gateway.two_factor_settings
        SET is_enabled   = TRUE,
            totp_verified = TRUE,
            verified_at  = NOW(),
            last_totp_step = $2,
            updated_at   = NOW()
        WHERE user_id = $1
        """,
        user_id,
        step,
    )
    return result != "UPDATE 0"


async def use_step(conn: asyncpg.Connection, user_id: UUID, step: int) -> bool:
    """Use up the TOTP code of a time step. False when it, or a later one, was used already. One atomic update."""
    result = await conn.execute(
        """
        UPDATE auth_gateway.two_factor_settings
        SET last_totp_step = $2
        WHERE user_id = $1 AND is_enabled = TRUE AND (last_totp_step IS NULL OR last_totp_step < $2)
        """,
        user_id,
        step,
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
