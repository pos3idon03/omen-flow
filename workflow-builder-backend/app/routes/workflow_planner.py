"""The conversations with the workflow planner. Each person has only their own, and only a Builder has any."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.dal.agent_planner_dal import workflow_planner
from app.dtos.agent_dto import (
    ChangedCopyRequest,
    ChangedCopyResponse,
    StartAgentPlannerResponse,
    WorkflowPlannerConversationListResponse,
    WorkflowPlannerConversationResponse,
    WorkflowPlannerRequest,
    WorkflowFingerprintResponse,
)
from app.features.agents import agent_planner_history, planning_runs
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.features.queue import queue_manager
from app.features.workflow_planner import changed_copy, saved_workflow, turns
from app.routes.queue_once import queue_once, sent
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError

router = APIRouter(dependencies=[Depends(require_builder_dep)])
Caller = Annotated[AuthContext, Depends(get_auth_context)]


@router.post("/start", response_model=StartAgentPlannerResponse)
async def start_workflow_planner(request: WorkflowPlannerRequest, ctx: Caller):
    """Save the message and enqueue the planner. Its events come on ``/runs/{run_id}/events``."""
    async def caller() -> str:
        return ctx.user_id

    async def queue(run_id: str, user_id: str) -> StartAgentPlannerResponse:
        workflow_id = str(request.workflow_id) if request.workflow_id else None
        async with turns.asked(run_id, user_id, request.conversation_id, request.intent, workflow_id) as conversation_id:
            await sent(run_id, queue_manager.enqueue_planning("run_workflow_planner", run_id, conversation_id))
        return StartAgentPlannerResponse(run_id=run_id, conversation_id=conversation_id)

    return await queue_once(StartAgentPlannerResponse, request.request_id, ctx, caller, queue)


@router.get("/conversations", response_model=WorkflowPlannerConversationListResponse)
async def list_workflow_planner_conversations(
    ctx: Caller, limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
    workflow_id: str | None = None,
):
    """List the caller's conversations about this workflow, or without one those about new workflows. The newest first, without
    their messages."""
    rows = await agent_planner_history.list_conversations(ctx.user_id, limit, offset, dal=workflow_planner, only={"workflow_id": workflow_id or None})
    running = await planning_runs.running([row["id"] for row in rows])
    return {"conversations": [{**row, "running_run_id": running.get(row["id"])} for row in rows], "total": len(rows)}


@router.get("/conversations/{conversation_id}", response_model=WorkflowPlannerConversationResponse)
async def get_workflow_planner_conversation(conversation_id: str, ctx: Caller):
    """Return a conversation with its messages, and the run that it waits for."""
    row = await _own(agent_planner_history.get_conversation, conversation_id, ctx)
    running = (await planning_runs.running([conversation_id])).get(conversation_id)  # first: see ``get_chat_history``
    return {**row, "running_run_id": running, "messages": await turns.settled(conversation_id)}


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_workflow_planner_conversation(conversation_id: str, ctx: Caller):
    """Delete a conversation, and stop what runs for it."""
    await _own(agent_planner_history.delete_conversation, conversation_id, ctx)
    await planning_runs.forget(conversation_id)


@router.post("/conversations/{conversation_id}/messages/{message_id}/copy", status_code=201, response_model=ChangedCopyResponse)
async def copy_workflow_with_changes(conversation_id: str, message_id: str, request: ChangedCopyRequest, ctx: Caller):
    """Make a new workflow from the saved one with the changes in this message. The saved one is not written."""
    await _own(agent_planner_history.get_conversation, conversation_id, ctx)
    try:
        return await changed_copy.make_copy(conversation_id, message_id, request.name)
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


@router.get("/fingerprint/{workflow_id}", response_model=WorkflowFingerprintResponse)
async def get_workflow_fingerprint(workflow_id: str):
    """Tell whether a workflow is still the one that changes were proposed for."""
    try:
        return {"fingerprint": await saved_workflow.fingerprint_of(workflow_id)}
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


async def _own(do: Any, conversation_id: str, ctx: AuthContext) -> Any:
    try:
        return await do(conversation_id, ctx.user_id, dal=workflow_planner)
    except WorkflowBuilderError as exc:
        raise Refusal(exc)
