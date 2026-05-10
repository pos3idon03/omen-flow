"""Data access layer for chat history persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

CONVERSATIONS_TABLE = "chat_conversations"
MESSAGES_TABLE = "chat_messages"


async def create_conversation(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(CONVERSATIONS_TABLE).insert(data).execute()
    return result.data[0]


async def get_conversation(chat_id: str, user_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .select("*")
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_conversations(user_id: str, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def update_conversation(chat_id: str, user_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .update(data)
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_conversation(chat_id: str, user_id: str) -> bool:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .delete()
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return len(result.data) > 0


async def create_message(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(MESSAGES_TABLE).insert(data).execute()
    return result.data[0]


async def list_messages(
    chat_id: str,
    limit: int = 5,
    offset: int = 0,
) -> list[dict[str, Any]]:
    result = (
        db_manager.table(MESSAGES_TABLE)
        .select("*")
        .eq("chat_id", chat_id)
        .order("order_number", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def update_message(message_id: str, chat_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(MESSAGES_TABLE)
        .update(data)
        .eq("id", message_id)
        .eq("chat_id", chat_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def count_messages(chat_id: str) -> int:
    result = (
        db_manager.table(MESSAGES_TABLE)
        .select("id", count="exact")
        .eq("chat_id", chat_id)
        .execute()
    )
    return result.count or 0


async def get_next_order_number(chat_id: str) -> int:
    result = (
        db_manager.table(MESSAGES_TABLE)
        .select("order_number")
        .eq("chat_id", chat_id)
        .order("order_number", desc=True)
        .limit(1)
        .execute()
    )
    if result.data:
        return result.data[0]["order_number"] + 1
    return 1


async def list_unified_threads_paginated(
    user_id: str,
    limit: int = 20,
    offset: int = 0,
    conversation_type: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Fetch unified threads using the DB-level RPC with JOINs and pagination."""
    params: dict[str, Any] = {
        "p_user_id": user_id,
        "p_limit": limit,
        "p_offset": offset,
    }
    if conversation_type:
        params["p_conversation_type"] = conversation_type
    if search:
        params["p_search"] = search
    if date_from:
        params["p_date_from"] = date_from
    if date_to:
        params["p_date_to"] = date_to

    result = db_manager.client.rpc("list_unified_threads", params).execute()
    rows = result.data or []

    total = rows[0]["total_count"] if rows else 0
    threads = [
        {
            "id": str(r["id"]),
            "job_role_name": r["job_role_name"],
            "conversation_type": r["conversation_type"],
            "title": r["title"],
            "query": r["query"],
            "created_at": r["created_at"],
            "kind": r["kind"],
            "entity_name": r["entity_name"],
        }
        for r in rows
    ]
    has_more = (offset + limit) < total
    return {"threads": threads, "total": total, "has_more": has_more}
