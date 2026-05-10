"""User persistence — reads from Supabase auth.users via asyncpg."""

from uuid import UUID

import asyncpg

from app.models.user import User


_USER_SELECT = """
    SELECT id, email,
           COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username,
           COALESCE(raw_user_meta_data->>'display_name', '') AS display_name,
           COALESCE(raw_user_meta_data->>'avatar_url', '') AS avatar_url,
           created_at, updated_at
    FROM auth.users
"""


async def get_user_by_id(conn: asyncpg.Connection, user_id: UUID) -> User | None:
    row = await conn.fetchrow(f"{_USER_SELECT} WHERE id = $1", user_id)
    return _row_to_user(row) if row else None


async def get_user_by_email(conn: asyncpg.Connection, email: str) -> User | None:
    row = await conn.fetchrow(f"{_USER_SELECT} WHERE email = $1", email)
    return _row_to_user(row) if row else None


async def get_user_by_username(conn: asyncpg.Connection, username: str) -> User | None:
    row = await conn.fetchrow(
        """
        SELECT id, email,
               COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username,
               created_at, updated_at
        FROM auth.users
        WHERE raw_user_meta_data->>'username' = $1
        """,
        username,
    )
    return _row_to_user(row) if row else None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def search_users(
    conn: asyncpg.Connection,
    query: str,
    limit: int = 100,
) -> list[asyncpg.Record]:
    like = f"%{_escape_like(query.strip())}%"
    return await conn.fetch(
        """
        SELECT id,
               COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username,
               email
        FROM auth.users
        WHERE raw_user_meta_data->>'username' ILIKE $1
           OR email ILIKE $1
        ORDER BY email LIMIT $2
        """,
        like,
        limit,
    )


async def list_all_users(
    conn: asyncpg.Connection,
    limit: int = 200,
) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT id,
               COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username,
               email
        FROM auth.users
        ORDER BY email LIMIT $1
        """,
        limit,
    )


async def list_users_with_platform_role(
    conn: asyncpg.Connection,
    limit: int = 500,
) -> list[asyncpg.Record]:
    """All users LEFT JOINed with their platform role assignment."""
    return await conn.fetch(
        """
        SELECT u.id,
               COALESCE(u.raw_user_meta_data->>'username', split_part(u.email, '@', 1)) AS username,
               u.email,
               u.created_at,
               u.last_sign_in_at,
               p.id AS assignment_id,
               p.role::text AS platform_role
        FROM auth.users u
        LEFT JOIN auth_gateway.platform_role_assignments p ON p.user_id = u.id
        ORDER BY u.email
        LIMIT $1
        """,
        limit,
    )


def _row_to_user(row: asyncpg.Record) -> User:
    return User(
        id=row["id"],
        email=row["email"],
        username=row["username"],
        display_name=row.get("display_name", ""),
        avatar_url=row.get("avatar_url", ""),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
