"""Platform and workflow role assignments (auth_gateway schema)."""

from uuid import UUID

import asyncpg


async def count_role_managers(conn: asyncpg.Connection) -> int:
    """Users who can manage platform roles (Admin or SuperAdmin)."""
    row = await conn.fetchrow(
        """
        SELECT COUNT(*)::int AS n
        FROM auth_gateway.platform_role_assignments
        WHERE role::text IN ('SuperAdmin', 'Admin')
        """
    )
    return int(row["n"]) if row else 0


async def get_platform_role_for_user(conn: asyncpg.Connection, user_id: UUID) -> str | None:
    row = await conn.fetchrow(
        "SELECT role::text FROM auth_gateway.platform_role_assignments WHERE user_id = $1",
        user_id,
    )
    return row["role"] if row else None


async def list_platform_assignments(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        """
        SELECT p.id, p.user_id,
               COALESCE(u.raw_user_meta_data->>'username', split_part(u.email, '@', 1)) AS username,
               u.email,
               p.role::text AS role
        FROM auth_gateway.platform_role_assignments p
        JOIN auth.users u ON u.id = p.user_id
        ORDER BY u.email
        """
    )
    return [dict(r) for r in rows]


async def upsert_platform_role(
    conn: asyncpg.Connection, user_id: UUID, role: str
) -> dict:
    row = await conn.fetchrow(
        """
        INSERT INTO auth_gateway.platform_role_assignments (user_id, role)
        VALUES ($1, $2::auth_gateway.platform_role_type)
        ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role
        RETURNING id, user_id, role::text AS role
        """,
        user_id,
        role,
    )
    u = await conn.fetchrow(
        """
        SELECT COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username, email
        FROM auth.users WHERE id = $1
        """,
        user_id,
    )
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "username": u["username"],
        "email": u["email"],
        "role": row["role"],
    }


async def update_platform_role(
    conn: asyncpg.Connection, assignment_id: UUID, role: str
) -> dict | None:
    row = await conn.fetchrow(
        """
        UPDATE auth_gateway.platform_role_assignments
        SET role = $2::auth_gateway.platform_role_type
        WHERE id = $1
        RETURNING id, user_id, role::text AS role
        """,
        assignment_id,
        role,
    )
    if not row:
        return None
    u = await conn.fetchrow(
        """
        SELECT COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username, email
        FROM auth.users WHERE id = $1
        """,
        row["user_id"],
    )
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "username": u["username"],
        "email": u["email"],
        "role": row["role"],
    }


async def delete_platform_assignment(conn: asyncpg.Connection, assignment_id: UUID) -> bool:
    result = await conn.execute(
        "DELETE FROM auth_gateway.platform_role_assignments WHERE id = $1", assignment_id
    )
    return result.split()[-1] != "0"


async def list_workflow_assignments(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        """
        SELECT w.id, w.user_id,
               COALESCE(u.raw_user_meta_data->>'username', split_part(u.email, '@', 1)) AS username,
               u.email,
               w.workflow_id, w.workflow_name, w.access_level::text AS access_level
        FROM auth_gateway.workflow_role_assignments w
        JOIN auth.users u ON u.id = w.user_id
        ORDER BY u.email, w.workflow_name
        """
    )
    return [dict(r) for r in rows]


async def upsert_workflow_role(
    conn: asyncpg.Connection,
    user_id: UUID,
    workflow_id: str,
    workflow_name: str,
    access_level: str,
) -> dict:
    row = await conn.fetchrow(
        """
        INSERT INTO auth_gateway.workflow_role_assignments (user_id, workflow_id, workflow_name, access_level)
        VALUES ($1, $2, $3, $4::auth_gateway.workflow_access_level)
        ON CONFLICT (user_id, workflow_id) DO UPDATE SET
            workflow_name = EXCLUDED.workflow_name,
            access_level = EXCLUDED.access_level
        RETURNING id, user_id, workflow_id, workflow_name, access_level::text AS access_level
        """,
        user_id,
        workflow_id,
        workflow_name,
        access_level,
    )
    u = await conn.fetchrow(
        """
        SELECT COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username, email
        FROM auth.users WHERE id = $1
        """,
        user_id,
    )
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "username": u["username"],
        "email": u["email"],
        "workflow_id": row["workflow_id"],
        "workflow_name": row["workflow_name"],
        "access_level": row["access_level"],
    }


async def update_workflow_role(
    conn: asyncpg.Connection,
    assignment_id: UUID,
    workflow_name: str | None,
    access_level: str | None,
) -> dict | None:
    if workflow_name is None and access_level is None:
        row = await conn.fetchrow(
            """
            SELECT w.id, w.user_id, w.workflow_id, w.workflow_name, w.access_level::text AS access_level
            FROM auth_gateway.workflow_role_assignments w WHERE w.id = $1
            """,
            assignment_id,
        )
    elif workflow_name is not None and access_level is not None:
        row = await conn.fetchrow(
            """
            UPDATE auth_gateway.workflow_role_assignments
            SET workflow_name = $2, access_level = $3::auth_gateway.workflow_access_level
            WHERE id = $1
            RETURNING id, user_id, workflow_id, workflow_name, access_level::text AS access_level
            """,
            assignment_id,
            workflow_name,
            access_level,
        )
    elif workflow_name is not None:
        row = await conn.fetchrow(
            """
            UPDATE auth_gateway.workflow_role_assignments SET workflow_name = $2
            WHERE id = $1
            RETURNING id, user_id, workflow_id, workflow_name, access_level::text AS access_level
            """,
            assignment_id,
            workflow_name,
        )
    else:
        row = await conn.fetchrow(
            """
            UPDATE auth_gateway.workflow_role_assignments SET access_level = $2::auth_gateway.workflow_access_level
            WHERE id = $1
            RETURNING id, user_id, workflow_id, workflow_name, access_level::text AS access_level
            """,
            assignment_id,
            access_level,
        )
    if not row:
        return None
    u = await conn.fetchrow(
        """
        SELECT COALESCE(raw_user_meta_data->>'username', split_part(email, '@', 1)) AS username, email
        FROM auth.users WHERE id = $1
        """,
        row["user_id"],
    )
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "username": u["username"],
        "email": u["email"],
        "workflow_id": row["workflow_id"],
        "workflow_name": row["workflow_name"],
        "access_level": row["access_level"],
    }


async def delete_workflow_assignment(conn: asyncpg.Connection, assignment_id: UUID) -> bool:
    result = await conn.execute(
        "DELETE FROM auth_gateway.workflow_role_assignments WHERE id = $1", assignment_id
    )
    return result.split()[-1] != "0"


async def list_workflow_access_for_user(conn: asyncpg.Connection, user_id: UUID) -> list[dict]:
    rows = await conn.fetch(
        """
        SELECT workflow_id, workflow_name, access_level::text AS access_level
        FROM auth_gateway.workflow_role_assignments
        WHERE user_id = $1
        """,
        user_id,
    )
    return [dict(r) for r in rows]


async def sync_workflow_access_for_user(
    conn: asyncpg.Connection,
    user_id: UUID,
    workflows: list[dict],
) -> list[dict]:
    """Replace all workflow assignments for a user with the given set.

    Each item in *workflows* must have ``workflow_id`` and ``workflow_name``.
    Access level is always set to ``Executor`` (binary access model).
    """
    desired_ids = {w["workflow_id"] for w in workflows}

    existing = await conn.fetch(
        "SELECT id, workflow_id FROM auth_gateway.workflow_role_assignments WHERE user_id = $1",
        user_id,
    )

    to_delete = [r["id"] for r in existing if r["workflow_id"] not in desired_ids]
    if to_delete:
        await conn.execute(
            "DELETE FROM auth_gateway.workflow_role_assignments WHERE id = ANY($1::uuid[])",
            to_delete,
        )

    for w in workflows:
        await conn.fetchrow(
            """
            INSERT INTO auth_gateway.workflow_role_assignments
                (user_id, workflow_id, workflow_name, access_level)
            VALUES ($1, $2, $3, 'Executor'::auth_gateway.workflow_access_level)
            ON CONFLICT (user_id, workflow_id) DO UPDATE SET workflow_name = EXCLUDED.workflow_name
            RETURNING id
            """,
            user_id,
            w["workflow_id"],
            w["workflow_name"],
        )

    rows = await conn.fetch(
        """
        SELECT w.id, w.user_id, w.workflow_id, w.workflow_name,
               w.access_level::text AS access_level,
               COALESCE(u.raw_user_meta_data->>'username', split_part(u.email, '@', 1)) AS username,
               u.email
        FROM auth_gateway.workflow_role_assignments w
        JOIN auth.users u ON u.id = w.user_id
        WHERE w.user_id = $1
        ORDER BY w.workflow_name
        """,
        user_id,
    )
    return [dict(r) for r in rows]
