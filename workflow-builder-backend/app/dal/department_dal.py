"""Data access layer for department persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "departments"


async def create_department(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_department(department_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", department_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_departments() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("name", desc=False)
        .execute()
    )
    return result.data


async def update_department(
    department_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", department_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_department(department_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", department_id)
        .execute()
    )
    return len(result.data) > 0
