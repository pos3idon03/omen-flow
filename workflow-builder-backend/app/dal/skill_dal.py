"""Data access layer for the library of skills."""

from typing import Any, Optional

from app.dal.database import db_manager

TABLE = "skills"
SUMMARY = "id, name, description, header, has_scripts, source, source_url, created_at, updated_at"


async def create_skill(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_skill(skill_id: str) -> Optional[dict[str, Any]]:
    result = db_manager.table(TABLE).select("*").eq("id", skill_id).execute()
    return result.data[0] if result.data else None


async def list_skills() -> list[dict[str, Any]]:
    """Every skill without its body and files."""
    result = db_manager.table(TABLE).select(SUMMARY).order("name", desc=False).execute()
    return result.data


async def update_skill(skill_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = db_manager.table(TABLE).update(data).eq("id", skill_id).execute()
    return result.data[0] if result.data else None


async def delete_skill(skill_id: str) -> bool:
    result = db_manager.table(TABLE).delete().eq("id", skill_id).execute()
    return len(result.data) > 0


async def get_skills_by_ids(skill_ids: list[str]) -> list[dict[str, Any]]:
    result = db_manager.table(TABLE).select("*").in_("id", skill_ids).execute()
    return result.data
