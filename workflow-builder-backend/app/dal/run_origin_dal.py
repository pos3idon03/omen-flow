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


async def list_for_sender(channel_id: str, sender: str) -> list[dict[str, Any]]:
    """The origins of one sender. ``sender`` is their key, in which a "%" stands for any text."""
    result = db_manager.table(TABLE).select("*").eq("channel_id", channel_id).ilike("sender_key", sender).execute()
    return result.data or []


async def claim_key(origin: dict[str, Any], key: str) -> bool:
    """Set ``key`` in the payload. True for the one caller that did. False too when another job took the run over."""
    payload = origin["event_payload"]
    result = (
        db_manager.table(TABLE)
        .update({"event_payload": {**payload, key: True}})
        .eq("thread_id", origin["thread_id"])
        .eq("event_payload->>_job", payload.get("_job", ""))
        .is_(f"event_payload->>{key}", "null")
        .execute()
    )
    return bool(result.data)


async def set_payload(thread_id: str, event_payload: dict[str, Any]) -> None:
    db_manager.table(TABLE).update({"event_payload": event_payload}).eq("thread_id", thread_id).execute()


async def take_origin(thread_id: str) -> Optional[dict[str, Any]]:
    """Delete the origin and return it. In one step, so only one caller gets it."""
    result = db_manager.table(TABLE).delete().eq("thread_id", thread_id).execute()
    return result.data[0] if result.data else None


async def delete_older_than(created_at: str) -> int:
    """Returns how many were deleted."""
    return len(db_manager.table(TABLE).delete().lt("created_at", created_at).execute().data)
