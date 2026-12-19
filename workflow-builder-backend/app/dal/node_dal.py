"""Data access layer for node persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.dal.many_rows import all_pages, rows_for
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "nodes"


async def create_node(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_node(node_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", node_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_nodes_by_workflow(workflow_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def update_node(
    node_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", node_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def update_node_position(
    node_id: str,
    x: float,
    y: float,
) -> Optional[dict[str, Any]]:
    """Merge {position: {x, y}} into the existing config JSONB without replacing other keys."""
    existing = await get_node(node_id)
    if not existing:
        return None
    config = existing.get("config", {}) or {}
    config["position"] = {"x": x, "y": y}
    result = (
        db_manager.table(TABLE)
        .update({"config": config})
        .eq("id", node_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_node(node_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", node_id)
        .execute()
    )
    return len(result.data) > 0


async def list_trigger_nodes_by_workflow_ids(
    workflow_ids: list[str],
) -> list[dict[str, Any]]:
    """Batch-fetch trigger nodes for multiple workflows."""
    return rows_for(workflow_ids, lambda ids: (
        db_manager.table(TABLE)
        .select("workflow_id, config")
        .in_("workflow_id", ids)
        .eq("node_type", "trigger")
    ))


async def list_workflow_ids_by_trigger_service(
    service: str,
) -> list[str]:
    """Return distinct workflow IDs that have a trigger node with the given service."""
    rows = all_pages(lambda: (
        db_manager.table(TABLE)
        .select("workflow_id")
        .eq("node_type", "trigger")
        .eq("config->>trigger_service", service)
        .order("workflow_id")
        .order("id")
    ))
    return list(dict.fromkeys(row["workflow_id"] for row in rows))


async def list_agent_nodes_with_departments() -> list[dict[str, Any]]:
    """Return all agent/supervisor nodes that have a department_id assigned."""
    result = (
        db_manager.table(TABLE)
        .select("id, workflow_id, node_type, name, description, department_id, config")
        .not_.is_("department_id", "null")
        .in_("node_type", ["agent", "supervisor"])
        .order("name", desc=False)
        .execute()
    )
    return result.data


async def delete_nodes_by_workflow(workflow_id: str) -> int:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return len(result.data)
