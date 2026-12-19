"""Data access layer for chat history persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.dal.many_rows import rows_for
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


async def get_conversations(chat_ids: list[str], user_id: str) -> list[dict[str, Any]]:
    """Those of these conversations that are this person's, the newest first."""
    rows = rows_for(chat_ids, lambda ids: (
        db_manager.table(CONVERSATIONS_TABLE).select("*").in_("id", ids).eq("user_id", user_id)
    ))
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


async def update_conversation(chat_id: str, user_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .update(data)
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_conversation(chat_id: str, user_id: str) -> Optional[dict[str, Any]]:
    """The conversation as it was at the end."""
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .delete()
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None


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


_OF_A_TURN = "id,chat_id,message_type,metadata,created_at"
_MOST_UNFINISHED = 500  # of some conversations


async def list_unfinished(chat_ids: list[str]) -> list[dict[str, Any]]:
    """What is needed of the messages of these conversations that wait for a run, or for what follows a reviewer's answer."""
    def newest(ids: list[str], message_type: str) -> Any:
        return (
            db_manager.table(MESSAGES_TABLE).select(_OF_A_TURN).in_("chat_id", ids).eq("message_type", message_type)
            .order("created_at", desc=True).limit(_MOST_UNFINISHED)
        )

    def asked(ids: list[str]) -> Any:
        return newest(ids, "clarifier").not_.is_("metadata->>resume_run_id", "null").is_("metadata->>closed_reason", "null")

    return [*rows_for(chat_ids, asked), *rows_for(chat_ids, lambda ids: newest(ids, "pending"))]


async def list_questions(chat_id: str) -> list[dict[str, Any]]:
    """The questions in this conversation that are not closed, the newest first."""
    result = (
        db_manager.table(MESSAGES_TABLE).select(_OF_A_TURN).eq("chat_id", chat_id).eq("message_type", "clarifier")
        .is_("metadata->>closed_reason", "null").order("order_number", desc=True).limit(_MOST_UNFINISHED).execute()
    )
    return result.data


async def get_message(message_id: str, chat_id: str) -> Optional[dict[str, Any]]:
    result = db_manager.table(MESSAGES_TABLE).select("*").eq("id", message_id).eq("chat_id", chat_id).execute()
    return result.data[0] if result.data else None


async def update_message(
    message_id: str, chat_id: str, data: dict[str, Any], only: dict[str, str | None] | None = None,
) -> Optional[dict[str, Any]]:
    """The changed message. None, with nothing changed, when its columns are not those of ``only`` any more."""
    query = db_manager.table(MESSAGES_TABLE).update(data).eq("id", message_id).eq("chat_id", chat_id)
    for column, value in (only or {}).items():
        query = query.is_(column, "null") if value is None else query.eq(column, value)
    result = query.execute()
    return result.data[0] if result.data else None


async def delete_message(message_id: str, chat_id: str) -> None:
    db_manager.table(MESSAGES_TABLE).delete().eq("id", message_id).eq("chat_id", chat_id).execute()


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
