"""From when on the sign-ins of a person count (table ``sign_ins``)."""

from datetime import datetime
from uuid import UUID

import asyncpg


async def now(conn: asyncpg.Connection) -> datetime:
    """The clock of the database, which all processes of the gateway share."""
    return (await conn.fetchrow("SELECT NOW() AS now"))["now"]


async def end_all(conn: asyncpg.Connection, user_id: UUID) -> datetime:
    """End every sign-in up to now. Returns the moment from which the next ones count."""
    row = await conn.fetchrow(
        """
        INSERT INTO auth_gateway.sign_ins (user_id, valid_from) VALUES ($1, NOW())
        ON CONFLICT (user_id) DO UPDATE SET valid_from = EXCLUDED.valid_from
        RETURNING valid_from
        """,
        user_id,
    )
    return row["valid_from"]


async def get_state(conn: asyncpg.Connection, user_id: UUID) -> dict | None:
    """``valid_from`` (None: every sign-in counts) and the present ``role``. None for somebody who does not exist."""
    row = await conn.fetchrow(
        """
        SELECT s.valid_from, p.role::text AS role
        FROM auth.users u
        LEFT JOIN auth_gateway.sign_ins s ON s.user_id = u.id
        LEFT JOIN auth_gateway.platform_role_assignments p ON p.user_id = u.id
        WHERE u.id = $1
        """,
        user_id,
    )
    return dict(row) if row else None
