"""Feature layer for chat history: orchestrates DAL calls for conversations and messages."""

from typing import Any, Optional

from app.dal import chat_dal
from app.features.workflow import deleted_conversations
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_conversation(
    user_id: str,
    title: str = "New Chat",
    mode: str = "manual",
    workflow_id: Optional[str] = None,
    job_position_id: Optional[str] = None,
    conversation_type: Optional[str] = None,
    initial_query: Optional[str] = None,
    agent_id: Optional[str] = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {"title": title, "mode": mode, "user_id": user_id}
    if workflow_id:
        data["workflow_id"] = workflow_id
    if job_position_id:
        data["job_position_id"] = job_position_id
    if conversation_type:
        data["conversation_type"] = conversation_type
    if initial_query:
        data["initial_query"] = initial_query
    if agent_id:
        data["agent_id"] = agent_id
    return await chat_dal.create_conversation(data)


async def get_conversation(chat_id: str, user_id: str) -> dict[str, Any]:
    conv = await chat_dal.get_conversation(chat_id, user_id)
    if not conv:
        raise WorkflowBuilderError(f"Conversation '{chat_id}' not found", status_code=404)
    return conv


async def list_conversations(user_id: str, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    return await chat_dal.list_conversations(user_id, limit=limit, offset=offset)


async def update_conversation(chat_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    updated = await chat_dal.update_conversation(chat_id, user_id, data)
    if not updated:
        raise WorkflowBuilderError(f"Conversation '{chat_id}' not found", status_code=404)
    return updated


async def delete_conversation(chat_id: str, user_id: str) -> bool:
    conversation = await get_conversation(chat_id, user_id)
    await chat_dal.delete_conversation(chat_id, user_id)
    await deleted_conversations.forget_own(conversation.get("thread_id"), user_id)
    return True


async def save_message(
    chat_id: str,
    query: str,
    response: str,
    workflow_name: Optional[str] = None,
    message_type: str = "exchange",
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    order_number = await chat_dal.get_next_order_number(chat_id)
    data: dict[str, Any] = {
        "chat_id": chat_id,
        "query": query,
        "response": response,
        "order_number": order_number,
        "message_type": message_type,
    }
    if workflow_name:
        data["workflow_name"] = workflow_name
    if metadata is not None:
        data["metadata"] = metadata
    return await chat_dal.create_message(data)


async def update_message(
    chat_id: str,
    message_id: str,
    response: Optional[str] = None,
    workflow_name: Optional[str] = None,
    message_type: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if response is not None:
        data["response"] = response
    if workflow_name is not None:
        data["workflow_name"] = workflow_name
    if message_type is not None:
        data["message_type"] = message_type
    if metadata is not None:
        data["metadata"] = metadata
    if not data:
        raise WorkflowBuilderError("No fields to update", status_code=400)
    updated = await chat_dal.update_message(message_id, chat_id, data)
    if not updated:
        raise WorkflowBuilderError(f"Message '{message_id}' not found", status_code=404)
    return updated


async def list_messages(
    chat_id: str,
    limit: int = 5,
    offset: int = 0,
) -> dict[str, Any]:
    rows = await chat_dal.list_messages(chat_id, limit=limit, offset=offset)
    total = await chat_dal.count_messages(chat_id)
    has_more = (offset + limit) < total
    messages = list(reversed(rows))
    return {"messages": messages, "has_more": has_more}


async def list_unified_threads(
    user_id: str,
    limit: int = 20,
    offset: int = 0,
    conversation_type: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Return paginated unified threads using DB-level UNION with JOINs."""
    return await chat_dal.list_unified_threads_paginated(
        user_id=user_id,
        limit=limit,
        offset=offset,
        conversation_type=conversation_type,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )
