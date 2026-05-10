"""Feature layer for agent planner conversation history."""

from typing import Any, Optional

from app.dal import agent_planner_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_conversation(
    user_id: str,
    title: str = "New Planner Chat",
) -> dict[str, Any]:
    data: dict[str, Any] = {"title": title, "user_id": user_id}
    return await agent_planner_dal.create_conversation(data)


async def get_conversation(conversation_id: str, user_id: str) -> dict[str, Any]:
    conv = await agent_planner_dal.get_conversation(conversation_id, user_id)
    if not conv:
        raise WorkflowBuilderError(
            f"Planner conversation '{conversation_id}' not found",
            status_code=404,
        )
    return conv


async def get_conversation_with_messages(conversation_id: str, user_id: str) -> dict[str, Any]:
    conv = await get_conversation(conversation_id, user_id)
    messages = await agent_planner_dal.list_messages(conversation_id)
    conv["messages"] = messages
    return conv


async def list_conversations(
    user_id: str,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    return await agent_planner_dal.list_conversations(user_id, limit=limit, offset=offset)


async def delete_conversation(conversation_id: str, user_id: str) -> bool:
    deleted = await agent_planner_dal.delete_conversation(conversation_id, user_id)
    if not deleted:
        raise WorkflowBuilderError(
            f"Planner conversation '{conversation_id}' not found",
            status_code=404,
        )
    return True


async def save_message(
    conversation_id: str,
    user_id: str,
    role: str,
    content: str,
    message_type: str = "message",
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    await get_conversation(conversation_id, user_id)
    data: dict[str, Any] = {
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "message_type": message_type,
    }
    if metadata is not None:
        data["metadata"] = metadata
    return await agent_planner_dal.save_message(data)


async def update_conversation(
    conversation_id: str,
    user_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    updated = await agent_planner_dal.update_conversation(conversation_id, user_id, data)
    if not updated:
        raise WorkflowBuilderError(
            f"Planner conversation '{conversation_id}' not found",
            status_code=404,
        )
    return updated
