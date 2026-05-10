"""Data access layer for workflow schedule persistence."""

from datetime import datetime, timezone
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "workflow_schedules"


async def upsert_schedule(workflow_id: str, data: dict[str, Any]) -> dict[str, Any]:
    data["workflow_id"] = workflow_id
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = (
        db_manager.table(TABLE)
        .upsert(data, on_conflict="workflow_id")
        .execute()
    )
    return result.data[0]


async def get_schedule(workflow_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_schedules_for_workflows(workflow_ids: list[str]) -> list[dict[str, Any]]:
    if not workflow_ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("workflow_id", workflow_ids)
        .execute()
    )
    return result.data


async def delete_schedule(workflow_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return len(result.data) > 0


async def get_due_schedules() -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("enabled", True)
        .lte("next_run_at", now_iso)
        .execute()
    )
    rows = result.data
    return [
        r for r in rows
        if r.get("end_at") is None or r["end_at"] > now_iso
    ]


async def mark_executed(
    schedule_id: str,
    next_run_at: datetime,
) -> Optional[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    result = (
        db_manager.table(TABLE)
        .update({
            "last_run_at": now.isoformat(),
            "next_run_at": next_run_at.isoformat(),
            "updated_at": now.isoformat(),
        })
        .eq("id", schedule_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def disable_schedule(schedule_id: str) -> Optional[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    result = (
        db_manager.table(TABLE)
        .update({
            "enabled": False,
            "updated_at": now.isoformat(),
        })
        .eq("id", schedule_id)
        .execute()
    )
    return result.data[0] if result.data else None
