"""Who may give and take platform roles. Only a SuperAdmin decides about SuperAdmins, and one always stays.

A changed role ends the sign-ins of the person, as their tokens still name the old one. A first role does not: they get
it with their next token.
"""

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from uuid import UUID

import asyncpg

from app.dal import database, role_dal, sign_in_dal

SUPER_ADMIN = "SuperAdmin"


class RoleError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@asynccontextmanager
async def _changing_roles() -> AsyncIterator[asyncpg.Connection]:
    """A transaction. Two who take the role from each other at once come one after the other."""
    pool = await database.get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await role_dal.lock_platform_roles(conn)
        yield conn


async def _require_super_admin(conn: asyncpg.Connection, actor: UUID) -> None:
    if await role_dal.get_platform_role_for_user(conn, actor) != SUPER_ADMIN:
        raise RoleError("Only a SuperAdmin can appoint, change or remove a SuperAdmin.", 403)


async def _require_may_change(conn: asyncpg.Connection, actor: UUID, person: UUID, new: str | None) -> str | None:
    """Returns the present role of the person."""
    present = await role_dal.get_platform_role_for_user(conn, person)
    if SUPER_ADMIN in (present, new):
        await _require_super_admin(conn, actor)
    if present == SUPER_ADMIN and new != SUPER_ADMIN and await role_dal.count_super_admins(conn) < 2:
        raise RoleError("This is the last SuperAdmin. Appoint another one first.", 409)
    return present


async def give(actor: UUID, person: UUID, role: str) -> dict[str, Any]:
    async with _changing_roles() as conn:
        present = await _require_may_change(conn, actor, person, role)
        assignment = await role_dal.upsert_platform_role(conn, person, role)
        if present not in (None, role):
            await sign_in_dal.end_all(conn, person)
        return assignment


async def person_of(assignment_id: UUID) -> UUID:
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        person = await role_dal.get_user_of_platform_assignment(conn, assignment_id)
    if person is None:
        raise RoleError("Not found", 404)
    return person


async def take(actor: UUID, person: UUID) -> str | None:
    """Returns the role that the person had."""
    async with _changing_roles() as conn:
        present = await _require_may_change(conn, actor, person, None)
        if present is not None:
            await role_dal.delete_platform_role(conn, person)
            await sign_in_dal.end_all(conn, person)
        return present


async def give_back(person: UUID, role: str | None) -> None:
    """After ``take``, when what it was for did not work."""
    if role is None:
        return
    async with _changing_roles() as conn:
        await role_dal.upsert_platform_role(conn, person, role)


async def require_may_manage(actor: UUID, person: UUID) -> None:
    """For a change to the account of somebody else, such as its second factor."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        if await role_dal.get_platform_role_for_user(conn, person) == SUPER_ADMIN:
            await _require_super_admin(conn, actor)
