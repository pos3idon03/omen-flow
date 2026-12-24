"""Data access layer for workflow persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.dal.many_rows import rows_for
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "workflows"


async def create_workflow(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_workflow(workflow_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", workflow_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def is_name_taken(name: str) -> bool:
    return bool(db_manager.table(TABLE).select("id").eq("name", name).limit(1).execute().data)


async def list_workflows(
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*, nodes(count), edges(count)")
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def update_workflow(
    workflow_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", workflow_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_workflow(workflow_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", workflow_id)
        .execute()
    )
    return len(result.data) > 0


async def list_workflows_by_ids(
    workflow_ids: list[str],
) -> list[dict[str, Any]]:
    """Return lightweight workflow rows (id, name, description) for the given IDs, by name."""
    rows = rows_for(workflow_ids, lambda ids: (
        db_manager.table(TABLE).select("id, name, description").in_("id", ids)
    ))
    return sorted(rows, key=lambda row: (row["name"], str(row["id"])))
