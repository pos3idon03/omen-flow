"""Deep-agent orchestrator endpoints: plan, execute, and conversation persistence."""

from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.dal import deep_agent_conversation_dal as dal
from app.dtos.deep_agent_orchestrator_dto import (
    CreateDeepAgentConversationRequest,
    DeepAgentConversationListResponse,
    DeepAgentConversationResponse,
    DeepAgentMessageResponse,
    DeepAgentPlanRequest,
    DeepAgentRunStatusResponse,
    DeepAgentTerminateResponse,
    ResumeDeepAgentRunRequest,
    SaveDeepAgentMessageRequest,
    StartDeepAgentRunRequest,
    StartDeepAgentRunResponse,
    UpdateDeepAgentConversationRequest,
)
from app.features.agents import plan_conversation, planning_runs
from app.features.agents.agent_access_manager import ensure_may_use
from app.features.agents.step_tools import ensure_allowed
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.queue import queue_manager
from app.features.shared_files import whose
from app.routes.owned import may_follow, own_plan, own_run, sse_of_run
from app.routes.queue_once import queue_once, sent
from app.routes.refusal import Refusal
from app.utils.errors import ConversationNotFoundError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


async def _owner_of_plan_to_run(
    request: StartDeepAgentRunRequest | ResumeDeepAgentRunRequest, ctx: AuthContext, first_step: int = 1,
) -> str:
    """Whom the plan is run for. The client sends the plan, so it may name any agent and any tool.

    Steps before ``first_step`` are not run, so their tools may have been switched off since.
    """
    owner = await ownership.require_plan(request.conversation_id, ctx)
    await ensure_may_use([step.agent_id for step in request.plan.steps], ctx)
    await ensure_allowed(tool.id for step in request.plan.steps if step.step_number >= first_step for tool in step.tools)
    return owner


def _rights(ctx: AuthContext) -> dict[str, Any]:
    """Of the caller, who can be an administrator, for the worker to look at again."""
    return {"user_id": ctx.user_id, "may_use_all": ctx.has_full_agent_access()}


# ---------------------------------------------------------------------------
# Queue-based durable run endpoints
# ---------------------------------------------------------------------------


# What a client knows of a file is what its upload said. What the file holds the server reads itself.
_UPLOADED = {"file_url", "file_type", "mime_type", "original_name", "storage_path", "image_url"}


@router.post("/plan/start", response_model=StartDeepAgentRunResponse)
async def start_planning(
    request: DeepAgentPlanRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Save what the person wrote and enqueue the making of a plan. Its events come on ``/runs/{run_id}/events``."""
    attachments = [a.model_dump(include=_UPLOADED) for a in request.attachments]

    async def owner_of_files() -> str:
        owner = await ownership.require_plan(request.conversation_id, ctx)
        whose.check_read(attachments, owner)
        return owner

    async def queue(run_id: str, owner: str) -> StartDeepAgentRunResponse:
        async with plan_conversation.asked(
            run_id, request.conversation_id, owner, request.intent, request.message_type, attachments,
        ), plan_conversation.in_chat(
            run_id, request.chat_conversation_id and str(request.chat_conversation_id), ctx.user_id,
            request.intent, attachments, request.conversation_id,
        ) as message_id:
            await sent(run_id, queue_manager.enqueue_planning(
                "run_deep_agent_plan", run_id, request.conversation_id,
                owner=owner, user_id=ctx.user_id, has_full_agent_access=ctx.has_full_agent_access(),
                agent_ids=request.agent_ids, origin=request.origin,
            ))
        return StartDeepAgentRunResponse(
            run_id=run_id, conversation_id=request.conversation_id, message_id=message_id,
        )

    return await queue_once(StartDeepAgentRunResponse, request.request_id, ctx, owner_of_files, queue)


@router.post("/runs/start", response_model=StartDeepAgentRunResponse)
async def start_run(
    request: StartDeepAgentRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Approve the plan that waits and enqueue its execution. Returns immediately with a run_id."""
    async def queue(run_id: str, owner: str) -> StartDeepAgentRunResponse:
        async with plan_conversation.approved(run_id, request.conversation_id, request.plan):
            await sent(run_id, queue_manager.enqueue_deep_agent_execute(
                run_id=run_id,
                plan=request.plan.model_dump(),
                conversation_id=request.conversation_id,
                user_id=owner,
                original_intent=request.original_intent,
                origin=request.origin,
                rights=_rights(ctx),
            ))
        return StartDeepAgentRunResponse(run_id=run_id, conversation_id=request.conversation_id)

    return await queue_once(
        StartDeepAgentRunResponse, request.request_id, ctx, partial(_owner_of_plan_to_run, request, ctx), queue,
    )


@router.post("/runs/resume", response_model=StartDeepAgentRunResponse)
async def resume_run(
    request: ResumeDeepAgentRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Save the answer to a paused plan and enqueue what goes on. Returns immediately with a run_id."""
    async def queue(run_id: str, owner: str) -> StartDeepAgentRunResponse:
        async with plan_conversation.answered(
            run_id, request.conversation_id, request.plan, request.resume_from_step, request.user_answer, request.asked_by,
        ) as asker:
            await sent(run_id, queue_manager.enqueue_deep_agent_resume(
                run_id=run_id,
                plan=request.plan.model_dump(),
                conversation_id=request.conversation_id,
                user_id=owner,
                original_intent=request.original_intent,
                resume_from_step=request.resume_from_step,
                user_answer=request.user_answer,
                prior_context=request.prior_context,
                origin=request.origin,
                job_id=run_id,
                asker=asker,
                rights=_rights(ctx),
            ))
        return StartDeepAgentRunResponse(run_id=run_id, conversation_id=request.conversation_id)

    return await queue_once(
        StartDeepAgentRunResponse, request.request_id, ctx,
        partial(_owner_of_plan_to_run, request, ctx, request.resume_from_step), queue,
    )


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    followed: bool = Depends(may_follow),
):
    """SSE endpoint that streams events from a queued deep-agent run.

    Supports reconnection via the standard ``Last-Event-ID`` header.
    """
    return StreamingResponse(
        sse_of_run(run_id, request.headers.get("Last-Event-ID", "0"), followed),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/runs/{run_id}/status", response_model=DeepAgentRunStatusResponse)
async def get_run_status(
    run_id: str,
    followed: bool = Depends(may_follow),
):
    """Quick poll endpoint to check the current state of a queued deep-agent run."""
    from app.features.workflow.run_event_stream import (
        get_run_status as _get_status,
    )

    result = await _get_status(run_id) if followed else None
    if result is None:
        return DeepAgentRunStatusResponse(run_id=run_id, status="pending")
    return DeepAgentRunStatusResponse(**result)


@router.post(
    "/runs/{run_id}/terminate", response_model=DeepAgentTerminateResponse, dependencies=[Depends(own_run)],
)
async def terminate_run(run_id: str):
    """Stop a queued or running deep-agent run, or one that waits for a reviewer."""
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import get_run_status as _get_status

    status = await _get_status(run_id)
    if status and status.get("status") in ("done", "terminated", "error"):
        return DeepAgentTerminateResponse(
            terminated=False,
            run_id=run_id,
            message="Run already finished",
            outcome=stop.Outcome.OVER.code,
        )

    outcome = await stop.stop_plan(run_id)
    return DeepAgentTerminateResponse(
        terminated=outcome.stopped,
        run_id=run_id,
        message=outcome.message,
        outcome=outcome.code,
    )


# ---------------------------------------------------------------------------
# Conversation CRUD
# ---------------------------------------------------------------------------


@router.post("/conversations", response_model=DeepAgentConversationResponse, status_code=201)
async def create_conversation(
    body: CreateDeepAgentConversationRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Create a new deep-agent conversation."""
    try:
        data: dict = {
            "user_id": ctx.user_id,
            "title": body.title,
        }
        if body.initial_query:
            data["initial_query"] = body.initial_query[:120]
        conv = await dal.create_conversation(data)
        return _to_conv_response(conv)
    except Exception as exc:
        logger.error("Failed to create deep-agent conversation: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(exc))


@router.get("/conversations", response_model=DeepAgentConversationListResponse)
async def list_conversations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),
):
    """List deep-agent conversations for the current user."""
    convs = await dal.list_conversations(
        user_id=ctx.user_id, limit=limit, offset=offset,
    )
    running = await planning_runs.running([c["id"] for c in convs])
    return DeepAgentConversationListResponse(
        conversations=[_to_conv_response({**c, "running_run_id": running.get(c["id"])}) for c in convs],
        total=len(convs),
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=DeepAgentConversationResponse,
)
async def get_conversation(
    conversation_id: str,
    owner: str = Depends(own_plan),
):
    """Return a deep-agent conversation with its messages, and the run that works for it."""
    running = (await planning_runs.running([conversation_id])).get(conversation_id)  # first: see ``get_chat_history``
    messages = await plan_conversation.settled(conversation_id, owner)
    conv = await dal.get_conversation(conversation_id, user_id=owner)  # last: what is settled can change its status
    if not conv:
        raise Refusal(ConversationNotFoundError())
    return _to_conv_response({**conv, "messages": messages, "running_run_id": running})


@router.patch(
    "/conversations/{conversation_id}",
    response_model=DeepAgentConversationResponse,
)
async def update_conversation(
    conversation_id: str,
    body: UpdateDeepAgentConversationRequest,
    owner: str = Depends(own_plan),
):
    """Update a deep-agent conversation's title or status."""
    data = body.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    conv = await dal.update_conversation(conversation_id, user_id=owner, data=data)
    if not conv:
        raise Refusal(ConversationNotFoundError())
    return _to_conv_response(conv)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str,
    owner: str = Depends(own_plan),
):
    """Delete a deep-agent conversation, and stop what runs or waits for it."""
    deleted = await dal.delete_conversation(conversation_id, user_id=owner)
    if not deleted:
        raise Refusal(ConversationNotFoundError())
    await planning_runs.forget(conversation_id)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=DeepAgentMessageResponse,
    status_code=201,
)
async def save_message(
    conversation_id: str,
    body: SaveDeepAgentMessageRequest,
    owner: str = Depends(own_plan),
):
    """Persist a message in a deep-agent conversation."""
    conv = await dal.get_conversation(conversation_id, user_id=owner)
    if not conv:
        raise Refusal(ConversationNotFoundError())
    data = {
        "conversation_id": conversation_id,
        "role": body.role,
        "content": body.content,
        "message_type": body.message_type,
    }
    if body.metadata is not None:
        data["metadata"] = body.metadata
    msg = await dal.save_message(data)

    if body.role == "user" and not conv.get("initial_query"):
        await plan_conversation.note_first_query(conversation_id, owner, body.content)

    return DeepAgentMessageResponse(**msg)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_conv_response(row: dict) -> DeepAgentConversationResponse:
    messages_raw = row.get("messages", [])
    messages = [DeepAgentMessageResponse(**m) for m in messages_raw] if messages_raw else []
    return DeepAgentConversationResponse(
        id=row["id"],
        user_id=row.get("user_id"),
        title=row.get("title", ""),
        status=row.get("status", "planning"),
        created_at=row.get("created_at"),
        running_run_id=row.get("running_run_id"),
        messages=messages,
    )
