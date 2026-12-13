"""Standalone agent CRUD and chat endpoints."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.dal import agent_dal, agent_chat_dal
from app.dtos.agent_dto import (
    AgentPlannerRequest,
    AgentChatHistoryResponse,
    AgentChatMessage,
    AgentChatRequest,
    AgentListResponse,
    AgentResumeRequest,
    AgentResponse,
    AgentThreadListResponse,
    AgentThreadSummary,
    CreateAgentRequest,
    CreatePlannerConversationRequest,
    PlannerConversationListResponse,
    PlannerConversationResponse,
    PlannerMessageResponse,
    SavePlannerMessageRequest,
    UpdateAgentRequest,
    UpdatePlannerConversationRequest,
)
from app.features.agents.agent_planner_manager import stream_agent_planner
from app.features.agents import agent_planner_history
from app.features.agents.agent_access_manager import ensure_may_use
from app.features.approvals.approval_settings import validate_approval_settings
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.features.rag.conversation_stores import check_connection
from app.features.workflow import deleted_conversations
from app.features.workflow.agent_tester import (
    new_chat_id,
    run_standalone_agent_stream,
    resume_standalone_agent_stream,
)
from app.features.workflow.llm_provider import validate_model_address
from app.features.workflow.pause_gate import AppAnswer
from app.routes.owned import own_thread
from app.routes.refusal import Refusal
from app.models.prompt import prompt_of
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.post("/planner/stream")
async def planner_stream(request: AgentPlannerRequest):
    """SSE endpoint for standalone agent planner.

    When include_tool_recommendations is True (default), uses the enhanced
    two-phase planner that analyzes intent and recommends tools.
    """
    try:
        history = [m.model_dump() for m in request.conversation_history]
        stream = stream_agent_planner(
            intent=request.intent,
            conversation_history=history,
            include_tool_recommendations=request.include_tool_recommendations,
            skip_tool_selection=request.skip_tool_selection,
            planner_analysis=request.planner_analysis,
            selected_tool_names=request.selected_tool_names,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except Exception as exc:
        logger.error("Agent planner stream error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Planner conversation persistence
# ---------------------------------------------------------------------------


@router.post(
    "/planner/conversations",
    response_model=PlannerConversationResponse,
    status_code=201,
)
async def create_planner_conversation(
    body: CreatePlannerConversationRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Create a new agent planner conversation."""
    try:
        conv = await agent_planner_history.create_conversation(
            user_id=ctx.user_id,
            title=body.title,
        )
        return _to_planner_conv_response(conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get(
    "/planner/conversations",
    response_model=PlannerConversationListResponse,
)
async def list_planner_conversations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
):
    """List planner conversations for the current user."""
    convs = await agent_planner_history.list_conversations(
        user_id=ctx.user_id, limit=limit, offset=offset,
    )
    return PlannerConversationListResponse(
        conversations=[_to_planner_conv_response(c) for c in convs],
        total=len(convs),
    )


@router.get(
    "/planner/conversations/{conversation_id}",
    response_model=PlannerConversationResponse,
)
async def get_planner_conversation(
    conversation_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return a planner conversation with its messages."""
    try:
        conv = await agent_planner_history.get_conversation_with_messages(
            conversation_id, user_id=ctx.user_id,
        )
        return _to_planner_conv_response(conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.patch(
    "/planner/conversations/{conversation_id}",
    response_model=PlannerConversationResponse,
)
async def update_planner_conversation(
    conversation_id: str,
    body: UpdatePlannerConversationRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Update a planner conversation's title."""
    try:
        data = body.model_dump(exclude_none=True)
        conv = await agent_planner_history.update_conversation(
            conversation_id, user_id=ctx.user_id, data=data,
        )
        return _to_planner_conv_response(conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/planner/conversations/{conversation_id}", status_code=204)
async def delete_planner_conversation(
    conversation_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Delete a planner conversation."""
    try:
        await agent_planner_history.delete_conversation(
            conversation_id, user_id=ctx.user_id,
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post(
    "/planner/conversations/{conversation_id}/messages",
    response_model=PlannerMessageResponse,
    status_code=201,
)
async def save_planner_message(
    conversation_id: str,
    body: SavePlannerMessageRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Persist a message in a planner conversation."""
    try:
        msg = await agent_planner_history.save_message(
            conversation_id=conversation_id,
            user_id=ctx.user_id,
            role=body.role,
            content=body.content,
            message_type=body.message_type,
            metadata=body.metadata,
        )
        return PlannerMessageResponse(**msg)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ---------------------------------------------------------------------------
# Agent CRUD
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=AgentResponse,
    status_code=201,
    dependencies=[Depends(require_builder_dep)],
)
async def create_agent(request: CreateAgentRequest):
    """Create a new standalone agent."""
    data: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "name": request.name,
        "description": request.description,
        "config": request.config,
    }
    if request.department_id:
        data["department_id"] = request.department_id
    try:
        prompt_of(request.config)
        await validate_approval_settings(request.config)
        await check_connection(request.config)
        await validate_model_address(request.config)
        row = await agent_dal.create_agent(data)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as exc:
        logger.error("Failed to create standalone agent: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("", response_model=AgentListResponse)
async def list_agents():
    """List all standalone agents."""
    rows = await agent_dal.list_agents()
    return AgentListResponse(
        agents=[_to_response(r) for r in rows],
        total=len(rows),
    )


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: str):
    """Return a standalone agent by ID."""
    row = await agent_dal.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    return _to_response(row)


@router.put(
    "/{agent_id}",
    response_model=AgentResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def update_agent(agent_id: str, request: UpdateAgentRequest):
    """Update a standalone agent's name, description, or configuration."""
    updates = request.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        config = updates.get("config") or {}
        prompt_of(config)
        await validate_approval_settings(config)
        await check_connection(config)
        await validate_model_address(config)
        row = await agent_dal.update_agent(agent_id, updates)
        if not row:
            raise HTTPException(status_code=404, detail="Agent not found")
        return _to_response(row)
    except HTTPException:
        raise
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as exc:
        logger.error("Failed to update standalone agent: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{agent_id}", status_code=204, dependencies=[Depends(require_builder_dep)])
async def delete_agent(agent_id: str):
    """Delete a standalone agent."""
    deleted = await agent_dal.delete_agent(agent_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Agent not found")


# ---------------------------------------------------------------------------
# Chat / streaming execution
# ---------------------------------------------------------------------------

@router.post("/{agent_id}/chat/stream")
async def chat_stream(
    agent_id: str,
    request: AgentChatRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Stream standalone agent chat responses as server-sent events."""
    try:
        attachments = (
            [a.model_dump() for a in request.attachments]
            if request.attachments
            else None
        )
        await ensure_may_use([agent_id], ctx)
        thread_id = request.thread_id or new_chat_id(agent_id)
        await ownership.claim(thread_id, ctx)
        stream = run_standalone_agent_stream(
            agent_id=agent_id,
            message=request.message,
            thread_id=thread_id,
            attachments=attachments,
            requester_user_id=ctx.user_id,
            app=AppAnswer(request.interrupt_id, ctx.can_manage_roles()),
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


@router.post("/{agent_id}/chat/{thread_id}/resume", dependencies=[Depends(own_thread)])
async def resume_chat_stream(
    agent_id: str,
    thread_id: str,
    request: AgentResumeRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Resume a paused agent after a guard (tool-approval) interrupt."""
    try:
        await ensure_may_use([agent_id], ctx)
        stream = resume_standalone_agent_stream(
            agent_id=agent_id,
            thread_id=thread_id,
            decision=request.decision,
            feedback=request.feedback,
            requester_user_id=ctx.user_id,
            app=AppAnswer(request.interrupt_id, ctx.can_manage_roles()),
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


@router.get("/{agent_id}/chat/threads", response_model=AgentThreadListResponse)
async def list_chat_threads(agent_id: str, ctx: AuthContext = Depends(get_auth_context)):
    """List the caller's chat threads with a standalone agent. Administrators see those of everybody."""
    row = await agent_dal.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    threads = await agent_chat_dal.list_threads(agent_id)
    try:
        shown = await ownership.only_usable([t["thread_id"] for t in threads], ctx)
    except WorkflowBuilderError as exc:
        raise Refusal(exc)
    return AgentThreadListResponse(
        threads=[AgentThreadSummary(**t) for t in threads if t["thread_id"] in shown],
    )


@router.get(
    "/{agent_id}/chat/{thread_id}/history",
    response_model=AgentChatHistoryResponse,
    dependencies=[Depends(own_thread)],
)
async def get_chat_history(agent_id: str, thread_id: str):
    """Return message history for an agent chat thread."""
    messages = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    return AgentChatHistoryResponse(
        thread_id=thread_id,
        messages=[
            AgentChatMessage(
                id=m["id"],
                role=m["role"],
                content=m["content"],
                tool_calls=m.get("tool_calls", []),
                attachments=m.get("attachments", []),
                created_at=m.get("created_at"),
            )
            for m in messages
        ],
    )


@router.delete("/{agent_id}/chat/{thread_id}", status_code=204, dependencies=[Depends(own_thread)])
async def delete_chat_thread(agent_id: str, thread_id: str):
    """Delete an agent chat thread."""
    await agent_chat_dal.delete_thread(agent_id, thread_id)
    await deleted_conversations.forget(thread_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_response(row: dict[str, Any]) -> AgentResponse:
    return AgentResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        config=row.get("config", {}),
        department_id=row.get("department_id"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _to_planner_conv_response(row: dict[str, Any]) -> PlannerConversationResponse:
    messages_raw = row.get("messages", [])
    messages = [PlannerMessageResponse(**m) for m in messages_raw] if messages_raw else []
    return PlannerConversationResponse(
        id=row["id"],
        user_id=row.get("user_id"),
        title=row.get("title", ""),
        created_at=row.get("created_at"),
        messages=messages,
    )
