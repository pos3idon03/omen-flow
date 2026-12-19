"""Workflow compilation, execution, streaming, and thread management endpoints."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.dtos.execution_dto import (
    CompileWorkflowResponse,
    ResumeRunRequest,
    RunStatusResponse,
    StartRunRequest,
    StartRunResponse,
    ThreadHistoryResponse,
    TerminateResponse,
    WithdrawRequestResponse,
)
from app.features.workflow import dialog_runs, run_requests, workflow_executor
from app.features.workflow.agent_text import conversation, last_agent_text
from app.features.workflow.pause_gate import state_of
from app.features.workflow.workflow_compiler import compile_workflow
from app.routes.owned import may_follow, own_run, own_thread, sse_of_run
from app.routes.refusal import Refusal
from app.routes.start_run import start_run as queue_run
from app.utils.errors import WorkflowBuilderError, WorkflowNotAllowedError

router = APIRouter()


@router.post(
    "/workflows/{workflow_id}/compile", response_model=CompileWorkflowResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def compile_workflow_endpoint(workflow_id: str):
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


async def _ensure_of_job_position(workflow_id: str, job_position_id: str | None) -> None:
    from app.dal import job_position_dal

    if job_position_id and workflow_id not in await job_position_dal.get_workflow_ids(job_position_id):
        raise HTTPException(status_code=400, detail="Workflow not allocated to the selected job position")


@router.post("/runs/start", response_model=StartRunResponse)
async def start_run(
    request: StartRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a workflow execution. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_user_workflow

    async def own(thread_id: str, ctx: AuthContext) -> str:
        if not ctx.can_run_workflow(request.workflow_id):
            raise WorkflowNotAllowedError()
        await _ensure_of_job_position(request.workflow_id, request.job_position_id)
        return await ownership.claim(thread_id, ctx)

    thread_id = request.thread_id or workflow_executor.new_thread_id()

    async def enqueue(run_id: str, **job: Any) -> None:
        await enqueue_user_workflow(run_id=run_id, message=request.message, **job)
        if not request.conversation_id:
            await dialog_runs.note_started(ctx.user_id, request.workflow_id, run_id, thread_id, request.message)

    return await queue_run(
        request, ctx, thread_id, own, enqueue,
        text=request.message, target_type="workflow", target_id=request.workflow_id,
        attachments=[a.model_dump() for a in request.attachments] or None,
    )


@router.post("/runs/resume", response_model=StartRunResponse)
async def resume_run(
    request: ResumeRunRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a workflow resume. Returns immediately with a run_id."""
    from app.features.queue.queue_manager import enqueue_user_resume

    async def own(thread_id: str, ctx: AuthContext) -> str:
        if not ctx.can_run_workflow(request.workflow_id):
            raise WorkflowNotAllowedError()
        return await ownership.require(thread_id, ctx)

    async def enqueue(run_id: str, **job: Any) -> None:
        await enqueue_user_resume(run_id=run_id, human_input=request.input, **job)
        if not request.conversation_id:
            await dialog_runs.note_resumed(ctx.user_id, request.workflow_id, run_id, request.thread_id)

    return await queue_run(
        request, ctx, request.thread_id, own, enqueue,
        text=request.input, target_type="workflow", target_id=request.workflow_id,
        attachments=[a.model_dump() for a in request.attachments] or None,
    )


@router.post("/runs/requests/{request_id}/withdraw", response_model=WithdrawRequestResponse)
async def withdraw_request(request_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)):
    """Give up on a request to start a run. It never starts then, or the answer names the run that it has started."""
    return await run_requests.withdraw(ctx.user_id, str(request_id))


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
    if status and status.get("status") in ("done", "terminated", "error", "route_proposal"):
        return TerminateResponse(
            terminated=False, thread_id="", message="Run already finished", outcome=stop.Outcome.OVER.code,
        )

    outcome = await stop.stop_run(run_id)
    return TerminateResponse(
        terminated=outcome.stopped, thread_id="", message=outcome.message, outcome=outcome.code,
    )
