"""Feature layer for the conversation history of the agent planner, and of the workflow planner with its own ``dal``."""

from typing import Any

from app.dal.agent_planner_dal import PlannerDal, agent_planner
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def get_conversation(conversation_id: str, user_id: str, *, dal: PlannerDal = agent_planner) -> dict[str, Any]:
    conv = await dal.get_conversation(conversation_id, user_id)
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
    *,
    dal: PlannerDal = agent_planner,
    only: dict[str, str | None] | None = None,
) -> list[dict[str, Any]]:
    return await dal.list_conversations(user_id, limit=limit, offset=offset, only=only)


async def delete_conversation(conversation_id: str, user_id: str, *, dal: PlannerDal = agent_planner) -> bool:
    deleted = await dal.delete_conversation(conversation_id, user_id)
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
    updated = await agent_planner.update_conversation(conversation_id, user_id, data)
    if not updated:
        raise WorkflowBuilderError(
            f"Planner conversation '{conversation_id}' not found",
            status_code=404,
        )
    return updated
