"""Workflow compilation, execution, streaming, and thread management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.dtos.execution_dto import (
    CompileWorkflowResponse,
    ExecuteWorkflowRequest,
    ExecuteWorkflowResponse,
    ResumeWorkflowRequest,
    ResumeRunRequest,
    RunStatusResponse,
    StartRunRequest,
    StartRunResponse,
    ThreadHistoryResponse,
    TerminateResponse,
)
from app.features.workflow import workflow_executor
from app.features.workflow.agent_text import conversation, last_agent_text
from app.features.workflow.pause_gate import AppAnswer, state_of
from app.features.workflow.run_event_stream import set_run_owner
from app.features.workflow.workflow_compiler import compile_workflow
from app.routes.owned import may_follow, own_run, own_thread, sse_of_run
from app.routes.refusal import NOT_QUEUED, Refusal
from app.utils.errors import ConversationRefusedError, WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/workflows/{workflow_id}/compile", response_model=CompileWorkflowResponse)
async def compile_workflow_endpoint(
    workflow_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """Compile the workflow graph and return node/edge counts."""
    try:
        _, manifest = await compile_workflow(workflow_id)
        return CompileWorkflowResponse(
            workflow_id=workflow_id,
            status="compiled",
            node_count=len(manifest.get("nodes", [])),
            edge_count=len(manifest.get("edges", [])),
        )
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post("/workflows/{workflow_id}/execute", response_model=ExecuteWorkflowResponse)
async def execute_workflow(
    workflow_id: str,
    request: ExecuteWorkflowRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Run a workflow synchronously with a user message."""
    try:
        if not ctx.can_run_workflow(workflow_id):
            raise HTTPException(
                status_code=403,
                detail="Not allowed to run this workflow",
            )
        attachments = [a.model_dump() for a in request.attachments] if request.attachments else None
        thread_id = request.thread_id or workflow_executor.new_thread_id()
        await ownership.claim(thread_id, ctx)
        result = await workflow_executor.execute_workflow(
            workflow_id=workflow_id,
            message=request.message,
            thread_id=thread_id,
            attachments=attachments,
            requester_user_id=ctx.user_id,
            app=AppAnswer(request.interrupt_id, ctx.can_manage_roles()),
        )
        return ExecuteWorkflowResponse(**result)
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post("/workflows/{workflow_id}/execute/stream")
async def execute_workflow_stream(
    workflow_id: str,
    request: ExecuteWorkflowRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Stream workflow execution results as server-sent events."""
    try:
        if not ctx.can_run_workflow(workflow_id):
            raise HTTPException(
                status_code=403,
                detail="Not allowed to run this workflow",
            )
        attachments = [a.model_dump() for a in request.attachments] if request.attachments else None
        thread_id = request.thread_id or workflow_executor.new_thread_id()
        await ownership.claim(thread_id, ctx)
        stream = workflow_executor.execute_workflow_stream(
            workflow_id=workflow_id,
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
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post(
    "/threads/{thread_id}/resume", response_model=ExecuteWorkflowResponse, dependencies=[Depends(own_thread)],
)
async def resume_workflow(
    thread_id: str,
    request: ResumeWorkflowRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Resume an interrupted workflow with the human's response."""
    try:
        if not ctx.can_run_workflow(request.workflow_id):
            raise HTTPException(
                status_code=403,
                detail="Not allowed to run this workflow",
            )
        attachments = [a.model_dump() for a in request.attachments] if request.attachments else None
        result = await workflow_executor.resume_workflow(
            workflow_id=request.workflow_id,
            thread_id=thread_id,
            human_input=request.input,
            attachments=attachments,
            requester_user_id=ctx.user_id,
            app=AppAnswer(request.interrupt_id, ctx.can_manage_roles()),
        )
        return ExecuteWorkflowResponse(**result)
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post("/threads/{thread_id}/resume/stream", dependencies=[Depends(own_thread)])
async def resume_workflow_stream(
    thread_id: str,
    request: ResumeWorkflowRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Resume an interrupted workflow with SSE streaming."""
    try:
        if not ctx.can_run_workflow(request.workflow_id):
            raise HTTPException(
                status_code=403,
                detail="Not allowed to run this workflow",
            )
        attachments = [a.model_dump() for a in request.attachments] if request.attachments else None
        stream = workflow_executor.resume_workflow_stream(
            workflow_id=request.workflow_id,
            thread_id=thread_id,
            human_input=request.input,
            attachments=attachments,
            requester_user_id=ctx.user_id,
            app=AppAnswer(request.interrupt_id, ctx.can_manage_roles()),
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post(
    "/threads/{thread_id}/terminate", response_model=TerminateResponse, dependencies=[Depends(own_thread)],
)
async def terminate_thread(thread_id: str):
    """Terminate an in-flight thread and its workflow run."""
    result = await workflow_executor.terminate_workflow(thread_id)
    return TerminateResponse(**result)


@router.get(
    "/threads/{thread_id}/history", response_model=ThreadHistoryResponse, dependencies=[Depends(own_thread)],
)
async def get_thread_history(thread_id: str):
    """Return conversation history for a thread."""
    messages = (await state_of(thread_id)).get("messages") or []
    return ThreadHistoryResponse(
        thread_id=thread_id,
        messages=conversation(messages),
        response=last_agent_text(messages, with_questions=True),
    )


# ---------------------------------------------------------------------------
# Queue-based durable run endpoints
# ---------------------------------------------------------------------------


@router.post("/runs/start", response_model=StartRunResponse)
async def start_run(
    request: StartRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a workflow execution. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_user_workflow

    if not ctx.can_run_workflow(request.workflow_id):
        raise HTTPException(status_code=403, detail="Not allowed to run this workflow")

    if request.job_position_id:
        from app.dal import job_position_dal

        jp_wf_ids = await job_position_dal.get_workflow_ids(request.job_position_id)
        if request.workflow_id not in jp_wf_ids:
            raise HTTPException(
                status_code=400,
                detail="Workflow not allocated to the selected job position",
            )

    run_id = uuid.uuid4().hex
    thread_id = request.thread_id or workflow_executor.new_thread_id()
    attachments = [a.model_dump() for a in request.attachments] if request.attachments else None

    try:
        await set_run_owner(run_id, await ownership.claim(thread_id, ctx))
        await enqueue_user_workflow(
            run_id=run_id,
            workflow_id=request.workflow_id,
            message=request.message,
            thread_id=thread_id,
            attachments=attachments,
            user_id=ctx.user_id,
            interrupt_id=request.interrupt_id,
            is_admin=ctx.can_manage_roles(),
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Run not queued: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=NOT_QUEUED)

    return StartRunResponse(run_id=run_id, thread_id=thread_id, status="queued")


@router.post("/runs/resume", response_model=StartRunResponse)
async def resume_run(
    request: ResumeRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a workflow resume. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_user_resume

    if not ctx.can_run_workflow(request.workflow_id):
        raise HTTPException(status_code=403, detail="Not allowed to run this workflow")

    run_id = uuid.uuid4().hex
    attachments = [a.model_dump() for a in request.attachments] if request.attachments else None

    try:
        await set_run_owner(run_id, await ownership.require(request.thread_id, ctx))
        await enqueue_user_resume(
            run_id=run_id,
            workflow_id=request.workflow_id,
            thread_id=request.thread_id,
            human_input=request.input,
            attachments=attachments,
            user_id=ctx.user_id,
            interrupt_id=request.interrupt_id,
            is_admin=ctx.can_manage_roles(),
        )
    except ConversationRefusedError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Run not queued: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=NOT_QUEUED)

    return StartRunResponse(run_id=run_id, thread_id=request.thread_id, status="queued")


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    followed: bool = Depends(may_follow),
):
    """SSE endpoint that streams events from a queued run. Supports reconnection
    via the standard ``Last-Event-ID`` header."""
    return StreamingResponse(
        sse_of_run(run_id, request.headers.get("Last-Event-ID", "0"), followed),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/runs/{run_id}/status", response_model=RunStatusResponse)
async def get_run_status(
    run_id: str,
    followed: bool = Depends(may_follow),
):
    """Quick poll endpoint to check the current state of a queued run."""
    from app.features.workflow.run_event_stream import get_run_status as _get_status

    result = await _get_status(run_id) if followed else None
    if result is None:
        return RunStatusResponse(run_id=run_id, status="pending")
    return RunStatusResponse(**result)


@router.post("/runs/{run_id}/terminate", response_model=TerminateResponse, dependencies=[Depends(own_run)])
async def terminate_run(run_id: str):
    """Stop a queued or running run, or one that waits for an answer, which then counts no more."""
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import get_run_status as _get_status

    status = await _get_status(run_id)
    if status and status.get("status") in ("done", "terminated", "error"):
        return TerminateResponse(
            terminated=False, thread_id="", message="Run already finished", outcome=stop.Outcome.OVER.code,
        )

    outcome = await stop.stop_run(run_id)
    return TerminateResponse(
        terminated=outcome.stopped, thread_id="", message=outcome.message, outcome=outcome.code,
    )
