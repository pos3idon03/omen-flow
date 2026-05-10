"""Business logic for operational role management."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import operational_role_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class OperationalRoleNotFoundError(WorkflowBuilderError):
    def __init__(self, role_id: str):
        super().__init__(f"Operational role '{role_id}' not found", status_code=404)


async def create_role(name: str, description: str = "") -> dict[str, Any]:
    data = {
        "id": str(uuid.uuid4()),
        "name": name,
        "description": description,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return await operational_role_dal.create_role(data)


async def list_roles() -> list[dict[str, Any]]:
    """Return all operational roles with their members attached."""
    roles = await operational_role_dal.list_roles()
    if not roles:
        return []
    role_ids = [r["id"] for r in roles]
    members = await operational_role_dal.list_members_for_roles(role_ids)
    members_by_role: dict[str, list[dict[str, Any]]] = {}
    for m in members:
        members_by_role.setdefault(m["role_id"], []).append(m)
    for role in roles:
        role["members"] = members_by_role.get(role["id"], [])
    return roles


async def get_role(role_id: str) -> dict[str, Any]:
    role = await operational_role_dal.get_role(role_id)
    if not role:
        raise OperationalRoleNotFoundError(role_id)
    role["members"] = await operational_role_dal.list_members(role_id)
    return role


async def update_role(role_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    row = await operational_role_dal.update_role(role_id, updates)
    if not row:
        raise OperationalRoleNotFoundError(role_id)
    row["members"] = await operational_role_dal.list_members(role_id)
    return row


async def delete_role(role_id: str) -> None:
    deleted = await operational_role_dal.delete_role(role_id)
    if not deleted:
        raise OperationalRoleNotFoundError(role_id)


async def add_member(
    role_id: str,
    user_id: str,
    username: str = "",
    email: str = "",
) -> dict[str, Any]:
    await get_role(role_id)
    data = {
        "id": str(uuid.uuid4()),
        "role_id": role_id,
        "user_id": user_id,
        "username": username,
        "email": email,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return await operational_role_dal.add_member(data)


async def remove_member(role_id: str, member_id: str) -> None:
    removed = await operational_role_dal.remove_member(member_id)
    if not removed:
        raise WorkflowBuilderError(f"Member '{member_id}' not found in role '{role_id}'", status_code=404)


async def remove_user_from_all_roles(user_id: str) -> int:
    """Remove a user from every operational role membership."""
    removed_count = await operational_role_dal.remove_members_by_user_id(user_id)
    return removed_count
