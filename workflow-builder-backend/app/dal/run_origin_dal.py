"""Data access layer for run origins: the conversation in a channel that started a thread."""

from typing import Any, Optional

from app.dal.database import db_manager

TABLE = "run_origins"


async def create_origin(data: dict[str, Any]) -> None:
    db_manager.table(TABLE).insert(data).execute()


async def get_origin(thread_id: str) -> Optional[dict[str, Any]]:
    result = db_manager.table(TABLE).select("*").eq("thread_id", thread_id).execute()
    return result.data[0] if result.data else None


async def get_of_job(job_id: str) -> Optional[dict[str, Any]]:
    """The origin of the run that this job of the channel began or answered."""
    result = db_manager.table(TABLE).select("*").eq("event_payload->>_job", job_id).execute()
    return result.data[0] if result.data else None


async def set_payload(thread_id: str, event_payload: dict[str, Any]) -> None:
    db_manager.table(TABLE).update({"event_payload": event_payload}).eq("thread_id", thread_id).execute()


async def take_origin(thread_id: str) -> Optional[dict[str, Any]]:
    """Delete the origin and return it. In one step, so only one caller gets it."""
    result = db_manager.table(TABLE).delete().eq("thread_id", thread_id).execute()
    return result.data[0] if result.data else None


async def delete_older_than(created_at: str) -> int:
    """Returns how many were deleted."""
    return len(db_manager.table(TABLE).delete().lt("created_at", created_at).execute().data)
