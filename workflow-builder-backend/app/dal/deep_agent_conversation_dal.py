"""Data access layer for deep-agent orchestrator conversation persistence."""

from typing import Any, Optional

from postgrest.exceptions import APIError

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

CONVERSATIONS_TABLE = "deep_agent_conversations"
MESSAGES_TABLE = "deep_agent_messages"
_NOT_A_UUID = "22P02"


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


async def get_owner(conversation_id: str) -> Optional[dict[str, Any]]:
    """The row with only its ``user_id``. None when there is none, also for a text that cannot be an id."""
    try:
        result = db_manager.table(CONVERSATIONS_TABLE).select("user_id").eq("id", conversation_id).execute()
    except APIError as exc:
        if exc.code == _NOT_A_UUID:
            return None
        raise
    return result.data[0] if result.data else None


async def list_conversations(
    user_id: str, limit: int = 50, offset: int = 0,
) -> list[dict[str, Any]]:
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def update_conversation(
    conversation_id: str,
    user_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    data["updated_at"] = "now()"
    result = (
        db_manager.table(CONVERSATIONS_TABLE)
        .update(data)
        .eq("id", conversation_id)
        .eq("user_id", user_id)
        .execute()
    )
    return result.data[0] if result.data else None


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
