"""Chat endpoints: auto-route messages to workflows, list available workflows, and chat history CRUD."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.dal import job_position_dal, workflow_dal
from app.dtos.chat_dto import (
    ChatRouteMatchRequest,
    ChatRouteMatchResponse,
    ChatRouteRequest,
    ChatWorkflowSummary,
    GenerateTitleRequest,
    GenerateTitleResponse,
    WorkflowMatch,
)
from app.dtos.chat_history_dto import (
    ConversationResponse,
    CreateConversationRequest,
    CreateMessageRequest,
    MessageResponse,
    PaginatedMessagesResponse,
    PaginatedThreadsResponse,
    UnifiedThreadResponse,
    UpdateConversationRequest,
    UpdateMessageRequest,
)
from app.dtos.execution_dto import ExecuteWorkflowResponse, ResumeWorkflowRequest
from app.features.workflow import chat_router
from app.features.workflow import chat_history
from app.features.workflow import chat_title_generator
from app.features.workflow.workflow_executor import new_thread_id
from app.features.workflow.pause_gate import AppAnswer
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput
from app.routes.owned import own_thread
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


def _visible_workflow_ids(ctx: AuthContext) -> set[str] | None:
    """Workflows the user may see in chat (Executor or Monitor).

    Builder/Admin/SuperAdmin see all workflows (no filter).
    """
    if ctx.unrestricted or ctx._has_full_workflow_access():
        return None
    return {
        str(x["workflow_id"])
        for x in ctx.workflow_access
        if str(x.get("access_level")) in ("Executor", "Monitor")
    }


def _executor_workflow_ids(ctx: AuthContext) -> set[str] | None:
    """Workflows the user may execute from chat.

    Builder/Admin/SuperAdmin can execute any workflow.
    """
    if ctx.unrestricted or ctx._has_full_workflow_access():
        return None
    return {
        str(x["workflow_id"])
        for x in ctx.workflow_access
        if str(x.get("access_level")) == "Executor"
    }


async def _scope_to_job_position(
    acl_ids: set[str] | None,
    job_position_id: str | None,
) -> set[str] | None:
    """Intersect ACL workflow IDs with those allocated to the job position."""
    if not job_position_id:
        return acl_ids
    jp_wf_ids = set(await job_position_dal.get_workflow_ids(job_position_id))
    if acl_ids is None:
        return jp_wf_ids
    return acl_ids & jp_wf_ids


# ── Workflow listing & routing ──────────────────────────────────────


@router.get("/workflows", response_model=list[ChatWorkflowSummary])
async def list_chat_workflows(
    job_position_id: Optional[str] = Query(None),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return workflows available for the chat UI.

    When *job_position_id* is provided the response contains every workflow
    allocated to that position that the user can see, regardless of whether
    they have a Chat trigger node.  Without a position the original
    chat-trigger filter applies.
    """
    if job_position_id:
        scoped_ids = await _scope_to_job_position(
            _visible_workflow_ids(ctx), job_position_id,
        )
        id_list = list(scoped_ids) if scoped_ids is not None else []
        workflows = await workflow_dal.list_workflows_by_ids(id_list)
    else:
        visible = _visible_workflow_ids(ctx)
        workflows = await chat_router.list_chat_trigger_workflows(visible)

    return [
        ChatWorkflowSummary(
            id=str(wf["id"]),
            name=wf["name"],
            description=wf.get("description", ""),
        )
        for wf in workflows
    ]


@router.post("/route/match", response_model=ChatRouteMatchResponse)
async def match_chat_workflow(
    body: ChatRouteMatchRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Find the best-matching workflow for a message without executing it."""
    try:
        rc = None
        if body.routing_context:
            r = body.routing_context
            rc = RoutingContextInput(
                user_message=body.message,
                prior_suggested_workflow_id=r.prior_suggested_workflow_id,
                prior_suggested_workflow_name=r.prior_suggested_workflow_name,
                rejection_reason=r.rejection_reason,
                clarification_notes=r.clarification_notes,
            )
        summaries = body.attachment_summaries or body.document_context
        conv_history = (
            [h.model_dump() for h in body.conversation_history]
            if body.conversation_history
            else None
        )
        scoped_ids = await _scope_to_job_position(
            _visible_workflow_ids(ctx), body.job_position_id,
        )
        result = await chat_router.route_match(
            message=body.message,
            llm_config_id=body.llm_config_id,
            document_context=body.document_context,
            attachment_summaries=summaries,
            allowed_workflow_ids=scoped_ids,
            routing_context=rc,
            conversation_history=conv_history,
        )
        matched = result.get("matched_workflow")
        return ChatRouteMatchResponse(
            matched_workflow=WorkflowMatch(**matched) if matched else None,
            alternatives=[WorkflowMatch(**a) for a in result.get("alternatives", [])],
            available_workflows=[WorkflowMatch(**w) for w in result.get("available_workflows", [])],
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/route", response_model=ExecuteWorkflowResponse)
async def route_chat_message(
    body: ChatRouteRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Auto-route a message to the best workflow and execute it."""
    try:
        attachments = [a.model_dump() for a in body.attachments] if body.attachments else None
        summaries = body.attachment_summaries
        conv_history = [h.model_dump() for h in body.conversation_history] if body.conversation_history else None
        thread_id = body.thread_id or new_thread_id()
        await ownership.claim(thread_id, ctx)
        result = await chat_router.route_and_execute(
            message=body.message,
            llm_config_id=body.llm_config_id,
            thread_id=thread_id,
            attachments=attachments,
            allowed_execute_workflow_ids=_executor_workflow_ids(ctx),
            requester_user_id=ctx.user_id,
            app=AppAnswer(body.interrupt_id, ctx.can_manage_roles()),
            attachment_summaries=summaries,
            conversation_history=conv_history,
        )
        return ExecuteWorkflowResponse(**result)
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post("/route/stream")
async def route_chat_message_stream(
    body: ChatRouteRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Auto-route a message and stream the workflow execution via SSE."""
    try:
        attachments = [a.model_dump() for a in body.attachments] if body.attachments else None
        conv_history = [h.model_dump() for h in body.conversation_history] if body.conversation_history else None
        thread_id = body.thread_id or new_thread_id()
        await ownership.claim(thread_id, ctx)
        stream = chat_router.route_and_execute_stream(
            message=body.message,
            llm_config_id=body.llm_config_id,
            thread_id=thread_id,
            attachments=attachments,
            allowed_execute_workflow_ids=_executor_workflow_ids(ctx),
            requester_user_id=ctx.user_id,
            app=AppAnswer(body.interrupt_id, ctx.can_manage_roles()),
            attachment_summaries=body.attachment_summaries,
            conversation_history=conv_history,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/threads/{thread_id}/resume/stream", dependencies=[Depends(own_thread)])
async def resume_chat_stream(
    thread_id: str,
    body: ResumeWorkflowRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Resume an interrupted workflow from the chat UI with SSE streaming."""
    try:
        if not ctx.can_run_workflow(body.workflow_id):
            raise HTTPException(
                status_code=403,
                detail="Not allowed to interact with this workflow",
            )
        attachments = [a.model_dump() for a in body.attachments] if body.attachments else None
        stream = chat_router.resume_and_stream(
            workflow_id=body.workflow_id,
            thread_id=thread_id,
            human_input=body.input,
            attachments=attachments,
            requester_user_id=ctx.user_id,
            app=AppAnswer(body.interrupt_id, ctx.can_manage_roles()),
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ── Title generation ────────────────────────────────────────────────


@router.post("/generate-title", response_model=GenerateTitleResponse)
async def generate_title(
    body: GenerateTitleRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Generate a concise chat title (max 5 words) using the primary system LLM."""
    try:
        title = await chat_title_generator.generate_chat_title(
            query=body.query,
            job_position_id=body.job_position_id,
            workflow_id=body.workflow_id,
        )
        return GenerateTitleResponse(title=title)
    except Exception as exc:
        logger.warning("Title generation endpoint error: %s", exc)
        raise HTTPException(status_code=500, detail="Title generation failed")


# ── Conversation CRUD ───────────────────────────────────────────────


@router.post("/conversations", response_model=ConversationResponse, status_code=201)
async def create_conversation(
    body: CreateConversationRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Create a new chat conversation."""
    try:
        conv = await chat_history.create_conversation(
            user_id=ctx.user_id,
            title=body.title,
            mode=body.mode,
            workflow_id=body.workflow_id,
            job_position_id=body.job_position_id,
            conversation_type=body.conversation_type,
            initial_query=body.initial_query,
            agent_id=body.agent_id,
        )
        return ConversationResponse(**conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/conversations", response_model=list[ConversationResponse])
async def list_conversations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
):
    """List chat conversations for the current user."""
    convs = await chat_history.list_conversations(user_id=ctx.user_id, limit=limit, offset=offset)
    return [ConversationResponse(**c) for c in convs]


@router.get("/threads", response_model=PaginatedThreadsResponse)
async def list_threads(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    conversation_type: Optional[str] = Query(None, description="Filter by type: workflow, agent, free_planning, deep_agent"),
    search: Optional[str] = Query(None, description="Search across title, query, entity name, job role"),
    date_from: Optional[str] = Query(None, description="ISO-8601 start date filter"),
    date_to: Optional[str] = Query(None, description="ISO-8601 end date filter"),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return a paginated unified list of all chat and deep-agent threads."""
    result = await chat_history.list_unified_threads(
        user_id=ctx.user_id,
        limit=limit,
        offset=offset,
        conversation_type=conversation_type,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )
    return PaginatedThreadsResponse(
        threads=[UnifiedThreadResponse(**t) for t in result["threads"]],
        total=result["total"],
        has_more=result["has_more"],
    )


@router.get("/conversations/{chat_id}", response_model=ConversationResponse)
async def get_conversation(
    chat_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return a single conversation by ID."""
    try:
        conv = await chat_history.get_conversation(chat_id, user_id=ctx.user_id)
        return ConversationResponse(**conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.patch("/conversations/{chat_id}", response_model=ConversationResponse)
async def update_conversation(
    chat_id: str,
    body: UpdateConversationRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Update conversation title, thread, or workflow."""
    try:
        data = body.model_dump(exclude_none=True)
        conv = await chat_history.update_conversation(chat_id, user_id=ctx.user_id, data=data)
        return ConversationResponse(**conv)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/conversations/{chat_id}", status_code=204)
async def delete_conversation(
    chat_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Delete a chat conversation and its messages."""
    try:
        await chat_history.delete_conversation(chat_id, user_id=ctx.user_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ── Message CRUD ────────────────────────────────────────────────────


@router.get(
    "/conversations/{chat_id}/messages",
    response_model=PaginatedMessagesResponse,
)
async def list_messages(
    chat_id: str,
    limit: int = Query(5, ge=1, le=50),
    offset: int = Query(0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
):
    """List messages in a conversation with pagination."""
    try:
        await chat_history.get_conversation(chat_id, user_id=ctx.user_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    result = await chat_history.list_messages(chat_id, limit=limit, offset=offset)
    return PaginatedMessagesResponse(
        messages=[MessageResponse(**m) for m in result["messages"]],
        has_more=result["has_more"],
    )


@router.post(
    "/conversations/{chat_id}/messages",
    response_model=MessageResponse,
    status_code=201,
)
async def create_message(
    chat_id: str,
    body: CreateMessageRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Persist a message exchange in a conversation."""
    try:
        await chat_history.get_conversation(chat_id, user_id=ctx.user_id)
        msg = await chat_history.save_message(
            chat_id=chat_id,
            query=body.query,
            response=body.response,
            workflow_name=body.workflow_name,
            message_type=body.message_type,
            metadata=body.metadata,
        )
        return MessageResponse(**msg)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.patch(
    "/conversations/{chat_id}/messages/{message_id}",
    response_model=MessageResponse,
)
async def update_message(
    chat_id: str,
    message_id: str,
    body: UpdateMessageRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Update an existing message's response or metadata."""
    try:
        await chat_history.get_conversation(chat_id, user_id=ctx.user_id)
        msg = await chat_history.update_message(
            chat_id=chat_id,
            message_id=message_id,
            response=body.response,
            workflow_name=body.workflow_name,
            message_type=body.message_type,
            metadata=body.metadata,
        )
        return MessageResponse(**msg)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
