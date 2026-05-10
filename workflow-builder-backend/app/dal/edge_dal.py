"""Data access layer for edge persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "edges"


async def create_edge(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_edge(edge_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", edge_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_edges_by_workflow(workflow_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return result.data


async def delete_edge(edge_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", edge_id)
        .execute()
    )
    return len(result.data) > 0


async def delete_edges_by_workflow(workflow_id: str) -> int:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return len(result.data)


async def delete_edges_by_node(node_id: str) -> int:
    """Delete all edges that reference a node as source or target."""
    r1 = (
        db_manager.table(TABLE)
        .delete()
        .eq("source_id", node_id)
        .execute()
    )
    r2 = (
        db_manager.table(TABLE)
        .delete()
        .eq("target_id", node_id)
        .execute()
    )
    return len(r1.data) + len(r2.data)
