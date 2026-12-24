"""Data access layer for the conversations of the agent planner and the workflow planner."""

from typing import Any, Optional

from app.dal.database import db_manager


def _where(query: Any, only: dict[str, str | None]) -> Any:
    for column, value in only.items():
        query = query.is_(column, "null") if value is None else query.eq(column, value)
    return query


class PlannerDal:
    """The conversations of a planner and their messages. The tables of each planner have the same columns."""

    def __init__(self, conversations: str, messages: str) -> None:
        self.conversations = conversations
        self.messages = messages

    async def create_conversation(self, data: dict[str, Any]) -> dict[str, Any]:
        result = db_manager.table(self.conversations).insert(data).execute()
        return result.data[0]

    async def get_conversation(self, conversation_id: str, user_id: str) -> Optional[dict[str, Any]]:
        result = (
            db_manager.table(self.conversations)
            .select("*")
            .eq("id", conversation_id)
            .eq("user_id", user_id)
            .execute()
        )
        return result.data[0] if result.data else None

    async def list_conversations(
        self, user_id: str, limit: int = 50, offset: int = 0, only: dict[str, str | None] | None = None,
    ) -> list[dict[str, Any]]:
        """The newest first, only those whose columns are those of ``only``."""
        query = db_manager.table(self.conversations).select("*").eq("user_id", user_id)
        result = _where(query, only or {}).order("created_at", desc=True).range(offset, offset + limit - 1).execute()
        return result.data

    async def workflow_of(self, conversation_id: str) -> Optional[str]:
        """The saved workflow that a conversation with the workflow planner is about. Only its table has the column."""
        result = db_manager.table(self.conversations).select("workflow_id").eq("id", conversation_id).execute()
        return result.data[0].get("workflow_id") if result.data else None

    async def delete_conversation(self, conversation_id: str, user_id: str) -> bool:
        result = (
            db_manager.table(self.conversations)
            .delete()
            .eq("id", conversation_id)
            .eq("user_id", user_id)
            .execute()
        )
        return len(result.data) > 0

    async def save_message(self, data: dict[str, Any]) -> dict[str, Any]:
        result = db_manager.table(self.messages).insert(data).execute()
        return result.data[0]

    async def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        result = (
            db_manager.table(self.messages)
            .select("*")
            .eq("conversation_id", conversation_id)
            .order("created_at", desc=False)
            .execute()
        )
        return result.data

    async def get_message(self, message_id: str, conversation_id: str) -> Optional[dict[str, Any]]:
        result = (
            db_manager.table(self.messages).select("*").eq("id", message_id).eq("conversation_id", conversation_id).execute()
        )
        return result.data[0] if result.data else None

    async def update_message(
        self, message_id: str, conversation_id: str, data: dict[str, Any], only: dict[str, str | None],
    ) -> Optional[dict[str, Any]]:
        """The changed message. None, with nothing changed, when its columns are not those of ``only`` any more."""
        query = db_manager.table(self.messages).update(data).eq("id", message_id).eq("conversation_id", conversation_id)
        result = _where(query, only).execute()
        return result.data[0] if result.data else None

    async def delete_message(self, message_id: str, conversation_id: str) -> None:
        db_manager.table(self.messages).delete().eq("id", message_id).eq("conversation_id", conversation_id).execute()

    async def update_conversation(
        self, conversation_id: str, user_id: str, data: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        result = (
            db_manager.table(self.conversations)
            .update(data)
            .eq("id", conversation_id)
            .eq("user_id", user_id)
            .execute()
        )
        return result.data[0] if result.data else None


agent_planner = PlannerDal("agent_planner_conversations", "agent_planner_messages")
workflow_planner = PlannerDal("workflow_planner_conversations", "workflow_planner_messages")
