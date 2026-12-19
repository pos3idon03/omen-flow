"""Chat endpoints: start the search for the workflow of a message, list available workflows, and chat history CRUD."""

from functools import partial
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.dal import chat_dal, job_position_dal, workflow_dal
from app.dtos.chat_dto import (
    ChatRouteStartRequest,
    ChatWorkflowSummary,
    GenerateTitleRequest,
    GenerateTitleResponse,
)
from app.dtos.chat_history_dto import (
    CloseQuestionRequest,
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
from app.dtos.execution_dto import StartRunResponse
from app.features.auth import ownership
from app.features.queue.queue_manager import enqueue_user_workflow
from app.features.workflow import chat_history, chat_router, chat_title_generator, chat_turns
from app.features.workflow.workflow_executor import new_thread_id
from app.routes.refusal import Refusal
from app.routes.start_run import start_run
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


@router.post("/route/start", response_model=StartRunResponse)
async def start_route(body: ChatRouteStartRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Enqueue the search for the workflow that a message is for. What comes of it is on ``/runs/{run_id}/events``.

    Within a job position the matching workflow runs at once, as the same run. Otherwise it is proposed,
    and ``/runs/start`` with the ``message_id`` confirms it.
    """
    allowed = await _scope_to_job_position(_visible_workflow_ids(ctx), body.job_position_id)
    runnable = ctx.runnable_workflow_ids()
    route = {
        "conversation_id": str(body.conversation_id),
        "llm_config_id": body.llm_config_id,
        "runs_at_once": bool(body.job_position_id),
        "allowed_ids": None if allowed is None else sorted(allowed),
        "runnable_ids": None if runnable is None else sorted(runnable),
        "routing_context": body.routing_context.model_dump() if body.routing_context else None,
    }
    conversation = await chat_dal.get_conversation(route["conversation_id"], ctx.user_id) or {}  # without one it is refused
    return await start_run(
        body, ctx, conversation.get("thread_id") or new_thread_id(), ownership.claim,
        partial(enqueue_user_workflow, message=body.message, route=route),
        text=body.message, target_type="workflow", target_id=None,
        attachments=[a.model_dump() for a in body.attachments] or None,
        about={"llm_config_id": body.llm_config_id, "job_position_id": body.job_position_id},
    )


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
        logger.warning("Title generation endpoint error: %s", type(exc).__name__)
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
        raise Refusal(e)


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
        raise Refusal(e)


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
        raise Refusal(e)


@router.delete("/conversations/{chat_id}", status_code=204)
async def delete_conversation(
    chat_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Delete a chat conversation and its messages."""
    try:
        await chat_history.delete_conversation(chat_id, user_id=ctx.user_id)
    except WorkflowBuilderError as e:
        raise Refusal(e)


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
        raise Refusal(e)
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
        raise Refusal(e)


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
        raise Refusal(e)


@router.post("/conversations/{chat_id}/messages/{message_id}/close", response_model=MessageResponse)
async def close_question(
    chat_id: str,
    message_id: str,
    body: CloseQuestionRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Leave a question without an answer. One that is closed already keeps its first reason."""
    try:
        await chat_history.get_conversation(chat_id, user_id=ctx.user_id)
        await chat_turns.close_question(chat_id, message_id, body.reason)
        return MessageResponse(**await chat_history.get_message(chat_id, message_id))
    except WorkflowBuilderError as e:
        raise Refusal(e)
