"""Data access layer for pending workflow interrupts."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "pending_interrupts"


async def create_interrupt(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Insert a new pending interrupt record. None when there is one with this id, which stays as it is."""
    result = db_manager.table(TABLE).upsert(data, on_conflict="id", ignore_duplicates=True).execute()
    return result.data[0] if result.data else None


async def list_open_for_sender(channel_id: str, sender_key: str) -> list[dict[str, Any]]:
    """The unresolved interrupts of a sender on a channel, oldest first."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("channel_id", channel_id)
        .eq("sender_key", sender_key)
        .eq("resolved", False)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data or []


async def list_newest_ids(channel_id: str, sender_key: str, limit: int = 20) -> list[str]:
    """The ids of the newest rows of this sender, open or not."""
    result = (
        db_manager.table(TABLE)
        .select("id")
        .eq("channel_id", channel_id)
        .eq("sender_key", sender_key)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return [row["id"] for row in result.data or []]


async def is_open(interrupt_id: str) -> bool:
    result = db_manager.table(TABLE).select("id").eq("id", interrupt_id).eq("resolved", False).execute()
    return bool(result.data)


async def set_prompt(interrupt_id: str, prompt: str) -> None:
    """Store what the sender was shown."""
    db_manager.table(TABLE).update({"interrupt_prompt": prompt}).eq("id", interrupt_id).execute()


async def resolve_interrupt(interrupt_id: str) -> Optional[dict[str, Any]]:
    """Mark a pending interrupt as resolved."""
    result = (
        db_manager.table(TABLE)
        .update({"resolved": True})
        .eq("id", interrupt_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def resolve_for_thread(thread_id: str) -> None:
    db_manager.table(TABLE).update({"resolved": True}).eq("thread_id", thread_id).eq("resolved", False).execute()


async def reopen_interrupt(interrupt_id: str) -> None:
    """Let a claimed question be answered again."""
    db_manager.table(TABLE).update({"resolved": False}).eq("id", interrupt_id).execute()


async def claim_interrupt(interrupt_id: str) -> bool:
    """Resolve the interrupt only if it is still open; True for the one caller that did."""
    result = (
        db_manager.table(TABLE)
        .update({"resolved": True})
        .eq("id", interrupt_id)
        .eq("resolved", False)
        .execute()
    )
    return bool(result.data)
