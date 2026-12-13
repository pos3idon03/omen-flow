"""Deep-agent orchestrator endpoints: plan, execute, and conversation persistence."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.dal import deep_agent_conversation_dal as dal
from app.dtos.deep_agent_orchestrator_dto import (
    CreateDeepAgentConversationRequest,
    DeepAgentConversationListResponse,
    DeepAgentConversationResponse,
    DeepAgentExecuteRequest,
    DeepAgentMessageResponse,
    DeepAgentPlanRequest,
    DeepAgentResumeRequest,
    DeepAgentRunStatusResponse,
    DeepAgentTerminateResponse,
    ResumeDeepAgentRunRequest,
    SaveDeepAgentMessageRequest,
    StartDeepAgentRunRequest,
    StartDeepAgentRunResponse,
    UpdateDeepAgentConversationRequest,
)
from app.features.agents.agent_access_manager import ensure_may_use
from app.features.agents.deep_agent_orchestrator import (
    stream_execute,
    stream_plan,
    stream_resume_execute,
)
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.workflow.run_event_stream import set_run_owner
from app.routes.owned import may_follow, own_plan, own_run, sse_of_run
from app.routes.refusal import Refusal
from app.utils.errors import ConversationRefusedError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

NOT_QUEUED = "This cannot be started right now. Please try again in a moment."


async def _owner_of_plan_to_run(
    request: DeepAgentExecuteRequest | DeepAgentResumeRequest | StartDeepAgentRunRequest | ResumeDeepAgentRunRequest,
    ctx: AuthContext,
) -> str:
    """Whom the plan is run for. The client sends the plan, so it may name any agent."""
    owner = await ownership.require_plan(request.conversation_id, ctx)
    await ensure_may_use([step.agent_id for step in request.plan.steps], ctx)
    return owner


# ---------------------------------------------------------------------------
# Plan / Execute streaming
# ---------------------------------------------------------------------------


@router.post("/plan/stream")
async def plan_stream(
    request: DeepAgentPlanRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """SSE endpoint: generate an execution plan from user intent."""
    try:
        if request.conversation_id:
            await ownership.require_plan(request.conversation_id, ctx)
        history = [m.model_dump() for m in request.conversation_history]
        stream = stream_plan(
            intent=request.intent,
            conversation_history=history,
            user_id=ctx.user_id,
            has_full_agent_access=ctx.has_full_agent_access(),
            conversation_id=request.conversation_id,
            agent_ids=request.agent_ids,
            origin=request.origin,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Deep agent plan stream error: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(exc))


@router.post("/execute/stream")
async def execute_stream(
    request: DeepAgentExecuteRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """SSE endpoint: execute an approved plan step-by-step."""
    try:
        owner = await _owner_of_plan_to_run(request, ctx)
        stream = stream_execute(
            plan=request.plan.model_dump(),
            conversation_id=request.conversation_id,
            user_id=owner,
            original_intent=request.original_intent,
            origin=request.origin,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Deep agent execute stream error: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(exc))


@router.post("/execute/resume/stream")
async def resume_execute_stream(
    request: DeepAgentResumeRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """SSE endpoint: resume plan execution after a step clarification."""
    try:
        owner = await _owner_of_plan_to_run(request, ctx)
        stream = stream_resume_execute(
            plan=request.plan.model_dump(),
            conversation_id=request.conversation_id,
            user_id=owner,
            original_intent=request.original_intent,
            resume_from_step=request.resume_from_step,
            user_answer=request.user_answer,
            prior_context=request.prior_context,
            origin=request.origin,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Deep agent resume stream error: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(exc))


# ---------------------------------------------------------------------------
# Queue-based durable run endpoints
# ---------------------------------------------------------------------------


@router.post("/runs/start", response_model=StartDeepAgentRunResponse)
async def start_run(
    request: StartDeepAgentRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a deep-agent plan execution. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_deep_agent_execute

    run_id = uuid.uuid4().hex

    try:
        owner = await _owner_of_plan_to_run(request, ctx)
        await set_run_owner(run_id, owner)
        await enqueue_deep_agent_execute(
            run_id=run_id,
            plan=request.plan.model_dump(),
            conversation_id=request.conversation_id,
            user_id=owner,
            original_intent=request.original_intent,
            origin=request.origin,
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Failed to enqueue deep agent run: %s", exc, exc_info=True)
        raise HTTPException(status_code=503, detail=NOT_QUEUED)

    return StartDeepAgentRunResponse(run_id=run_id, status="queued")


@router.post("/runs/resume", response_model=StartDeepAgentRunResponse)
async def resume_run(
    request: ResumeDeepAgentRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a deep-agent plan resume. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_deep_agent_resume

    run_id = uuid.uuid4().hex

    try:
        owner = await _owner_of_plan_to_run(request, ctx)
        await set_run_owner(run_id, owner)
        await enqueue_deep_agent_resume(
            run_id=run_id,
            plan=request.plan.model_dump(),
            conversation_id=request.conversation_id,
            user_id=owner,
            original_intent=request.original_intent,
            resume_from_step=request.resume_from_step,
            user_answer=request.user_answer,
            prior_context=request.prior_context,
            origin=request.origin,
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Failed to enqueue deep agent resume: %s", exc, exc_info=True)
        raise HTTPException(status_code=503, detail=NOT_QUEUED)

    return StartDeepAgentRunResponse(run_id=run_id, status="queued")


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
    return DeepAgentConversationListResponse(
        conversations=[_to_conv_response(c) for c in convs],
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
    """Return a deep-agent conversation with its messages."""
    conv = await dal.get_conversation(conversation_id, user_id=owner)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = await dal.list_messages(conversation_id)
    conv["messages"] = messages
    return _to_conv_response(conv)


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
        raise HTTPException(status_code=404, detail="Conversation not found")
    return _to_conv_response(conv)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str,
    owner: str = Depends(own_plan),
):
    """Delete a deep-agent conversation."""
    deleted = await dal.delete_conversation(conversation_id, user_id=owner)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")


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
        raise HTTPException(status_code=404, detail="Conversation not found")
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
        try:
            await dal.update_conversation(
                conversation_id, user_id=owner,
                data={"initial_query": body.content[:120]},
            )
        except Exception:
            pass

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
        messages=messages,
    )
