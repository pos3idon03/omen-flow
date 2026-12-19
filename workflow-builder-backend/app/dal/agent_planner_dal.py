"""Data access layer for agent planner conversation persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

CONVERSATIONS_TABLE = "agent_planner_conversations"
MESSAGES_TABLE = "agent_planner_messages"


async def create_conversation(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(CONVERSATIONS_TABLE).insert(data).execute()
    return result.data[0]


async def get_conversation(conversation_id: str, user_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .select("*")
        .eq("id", conversation_id)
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


async def delete_conversation(conversation_id: str, user_id: str) -> bool:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .delete()
        .eq("id", conversation_id)
        .eq("user_id", user_id)
        .execute()
    )
    return len(result.data) > 0


async def save_message(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(MESSAGES_TABLE).insert(data).execute()
    return result.data[0]


async def list_messages(conversation_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(MESSAGES_TABLE)
        .select("*")
        .eq("conversation_id", conversation_id)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def get_message(message_id: str, conversation_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(MESSAGES_TABLE).select("*").eq("id", message_id).eq("conversation_id", conversation_id).execute()
    )
    return result.data[0] if result.data else None


async def update_message(
    message_id: str, conversation_id: str, data: dict[str, Any], only: dict[str, str | None],
) -> Optional[dict[str, Any]]:
    """The changed message. None, with nothing changed, when its columns are not those of ``only`` any more."""
    query = db_manager.table(MESSAGES_TABLE).update(data).eq("id", message_id).eq("conversation_id", conversation_id)
    for column, value in only.items():
        query = query.is_(column, "null") if value is None else query.eq(column, value)
    result = query.execute()
    return result.data[0] if result.data else None


async def delete_message(message_id: str, conversation_id: str) -> None:
    db_manager.table(MESSAGES_TABLE).delete().eq("id", message_id).eq("conversation_id", conversation_id).execute()


async def update_conversation(
    conversation_id: str,
    user_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .update(data)
        .eq("id", conversation_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None
