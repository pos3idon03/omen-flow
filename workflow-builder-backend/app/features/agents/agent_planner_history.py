"""Feature layer for agent planner conversation history."""

from typing import Any

from app.dal import agent_planner_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def get_conversation(conversation_id: str, user_id: str) -> dict[str, Any]:
    conv = await agent_planner_dal.get_conversation(conversation_id, user_id)
    if not conv:
        raise WorkflowBuilderError(
            f"Planner conversation '{conversation_id}' not found",
            status_code=404,
        )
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
