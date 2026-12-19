"""Data access layer for the owners of workflow and agent conversations (migration 080)."""

from typing import Any

from app.dal.database import db_manager
from app.dal.many_rows import in_parts

TABLE = "conversation_owners"


async def claim(thread_id: str, user_id: str | None) -> bool:
    """Give a thread that has no owner this one, in one step. ``None`` is nobody. False when it had one."""
    result = (
        db_manager.table(TABLE)
        .upsert({"thread_id": thread_id, "user_id": user_id}, on_conflict="thread_id", ignore_duplicates=True)
        .execute()
    )
    return bool(result.data)


async def get_owner(thread_id: str) -> dict[str, Any] | None:
    result = db_manager.table(TABLE).select("thread_id, user_id").eq("thread_id", thread_id).execute()
    return result.data[0] if result.data else None


async def get_owners(thread_ids: list[str]) -> dict[str, str | None]:
    """The owners by thread, of those threads that have a row."""
    found: dict[str, str | None] = {}
    for ids in in_parts(thread_ids):
        result = db_manager.table(TABLE).select("thread_id, user_id").in_("thread_id", ids).execute()
        found.update({row["thread_id"]: row["user_id"] for row in result.data})
    return found
