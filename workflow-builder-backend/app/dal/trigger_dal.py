"""Data access layer for trigger persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "triggers"


async def create_trigger(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_trigger(trigger_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", trigger_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_by_workflow(workflow_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_by_workflow(workflow_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return result.data


async def get_by_trigger_node(trigger_node_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("trigger_node_id", trigger_node_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_by_event_key(
    trigger_service: str, event_key: str,
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("trigger_service", trigger_service)
        .eq("event_key", event_key)
        .eq("is_active", True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_active() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("is_active", True)
        .execute()
    )
    return result.data


async def list_expiring(before_iso: str) -> list[dict[str, Any]]:
    """Return active triggers whose watch expires before the given ISO timestamp."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("is_active", True)
        .lt("watch_expiration", before_iso)
        .execute()
    )
    return result.data


async def update_trigger(
    trigger_id: str, data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", trigger_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_trigger(trigger_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", trigger_id)
        .execute()
    )
    return len(result.data) > 0


async def delete_by_workflow(workflow_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return len(result.data) > 0
