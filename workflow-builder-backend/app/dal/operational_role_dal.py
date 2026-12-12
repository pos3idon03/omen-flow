"""Data access layer for operational roles and their members."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

ROLES_TABLE = "operational_roles"
MEMBERS_TABLE = "operational_role_members"


async def create_role(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(ROLES_TABLE).insert(data).execute()
    return result.data[0]


async def get_role(role_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(ROLES_TABLE)
        .select("*")
        .eq("id", role_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_role_names(role_ids: list[str]) -> dict[str, str]:
    """The names of these roles by id."""
    result = db_manager.table(ROLES_TABLE).select("id,name").in_("id", role_ids).execute()
    return {str(row["id"]): row["name"] for row in result.data}


async def list_roles() -> list[dict[str, Any]]:
    result = (
        db_manager.table(ROLES_TABLE)
        .select("*")
        .order("name", desc=False)
        .execute()
    )
    return result.data


async def update_role(role_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(ROLES_TABLE)
        .update(data)
        .eq("id", role_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_role(role_id: str) -> bool:
    result = (
        db_manager.table(ROLES_TABLE)
        .delete()
        .eq("id", role_id)
        .execute()
    )
    return len(result.data) > 0


async def list_members(role_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(MEMBERS_TABLE)
        .select("*")
        .eq("role_id", role_id)
        .order("username", desc=False)
        .execute()
    )
    return result.data


async def list_members_for_roles(role_ids: list[str]) -> list[dict[str, Any]]:
    if not role_ids:
        return []
    result = (
        db_manager.table(MEMBERS_TABLE)
        .select("*")
        .in_("role_id", role_ids)
        .execute()
    )
    return result.data


async def add_member(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(MEMBERS_TABLE).insert(data).execute()
    return result.data[0]


async def remove_member(member_id: str) -> bool:
    result = (
        db_manager.table(MEMBERS_TABLE)
        .delete()
        .eq("id", member_id)
        .execute()
    )
    return len(result.data) > 0


async def remove_members_by_user_id(user_id: str) -> int:
    result = (
        db_manager.table(MEMBERS_TABLE)
        .delete()
        .eq("user_id", user_id)
        .execute()
    )
    return len(result.data)


async def get_roles_for_user(user_id: str) -> list[dict[str, Any]]:
    """Return all role IDs where the given user is a member."""
    result = (
        db_manager.table(MEMBERS_TABLE)
        .select("role_id")
        .eq("user_id", user_id)
        .execute()
    )
    return result.data
