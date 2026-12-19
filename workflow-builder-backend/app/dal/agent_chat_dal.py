"""Data access layer for standalone agent chat history."""

import uuid
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "agent_chat_history"


async def save_message(
    agent_id: str,
    thread_id: str,
    role: str,
    content: str,
    tool_calls: list[Any] | None = None,
    attachments: list[Any] | None = None,
    message_id: str | None = None,
) -> dict[str, Any]:
    """With ``message_id`` a message that is there already is replaced."""
    row = {
        "id": message_id or str(uuid.uuid4()),
        "agent_id": agent_id,
        "thread_id": thread_id,
        "role": role,
        "content": content,
        "tool_calls": tool_calls or [],
        "attachments": attachments or [],
    }
    table = db_manager.table(TABLE)
    result = (table.upsert(row, on_conflict="id") if message_id else table.insert(row)).execute()
    return result.data[0]


async def get_thread_messages(
    agent_id: str,
    thread_id: str,
) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("agent_id", agent_id)
        .eq("thread_id", thread_id)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def has_messages(thread_id: str) -> bool:
    """Whether any agent has talked on this thread."""
    return bool(db_manager.table(TABLE).select("id").eq("thread_id", thread_id).limit(1).execute().data)


async def list_threads(agent_id: str) -> list[dict[str, Any]]:
    """Return all messages grouped by thread, newest thread first."""
    result = (
        db_manager.table(TABLE)
        .select("thread_id, created_at, content, role")
        .eq("agent_id", agent_id)
        .order("created_at", desc=True)
        .execute()
    )
    seen: set[str] = set()
    threads: list[dict[str, Any]] = []
    for row in result.data:
        tid = row["thread_id"]
        if tid not in seen:
            seen.add(tid)
            threads.append({
                "thread_id": tid,
                "last_message": row["content"][:120],
                "last_role": row["role"],
                "last_at": row["created_at"],
            })
    return threads


async def delete_message(message_id: str) -> None:
    db_manager.table(TABLE).delete().eq("id", message_id).execute()


async def delete_on_thread(thread_id: str) -> None:
    """Delete what any agent and its people have said on this thread."""
    db_manager.table(TABLE).delete().eq("thread_id", thread_id).execute()


async def delete_thread(agent_id: str, thread_id: str) -> int:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("agent_id", agent_id)
        .eq("thread_id", thread_id)
        .execute()
    )
    return len(result.data)
