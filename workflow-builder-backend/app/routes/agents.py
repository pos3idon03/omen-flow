"""Standalone agent CRUD and chat endpoints."""

import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dal import agent_dal, agent_chat_dal
from app.dtos.agent_dto import (
    AgentApprovalRequest,
    AgentChatHistoryResponse,
    AgentChatMessage,
    AgentChatRequest,
    AgentDraftResponse,
    AgentListResponse,
    AgentPlannerRequest,
    AgentResponse,
    AgentResumeRequest,
    AgentThreadListResponse,
    AgentThreadSummary,
    AskForApprovalRequest,
    CreateAgentRequest,
    DraftRequest,
    PlannerConversationListResponse,
    PlannerConversationResponse,
    PlannerMessageResponse,
    SendBackRequest,
    SimilarAgent,
    SimilarAgentsRequest,
    SimilarAgentsResponse,
    StartAgentPlannerResponse,
    UpdateAgentRequest,
    UpdatePlannerConversationRequest,
)
from app.dtos.execution_dto import StartRunResponse
from app.dtos.uses_dto import StepUse, UsesResponse
from app.features.agents import agent_planner_history, agent_planner_turns, planning_runs, publishing, similar_agents
from app.features.agents.agent_access_manager import ensure_may_use
from app.features.agents.config_checks import check_agent_config
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.agents.linked_agents import check_unused, steps_of
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.features.queue import queue_manager
from app.features.versioning import version_service
from app.features.versioning.secrets import without_secrets
from app.features.workflow import chat_turns, deleted_conversations, reviewer_questions
from app.features.workflow.agent_tester import new_chat_id, save_question
from app.models.agent_link import follows, of_the_agent
from app.routes.owned import own_thread
from app.routes.queue_once import queue_once, sent
from app.routes.refusal import Refusal
from app.routes.start_run import start_run
from app.utils.answer_words import rejection
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.post("/planner/start", response_model=StartAgentPlannerResponse)
async def start_planner(request: AgentPlannerRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Save the request, or the chosen tools, and enqueue the planner. Its events come on ``/runs/{run_id}/events``."""
    async def caller() -> str:
        return ctx.user_id

    async def queue(run_id: str, user_id: str) -> StartAgentPlannerResponse:
        async with agent_planner_turns.asked(
            run_id, user_id, request.conversation_id, request.intent, request.selected_tool_names,
        ) as conversation_id:
            await sent(run_id, queue_manager.enqueue_planning(
                "run_agent_planner", run_id, conversation_id,
                include_tool_recommendations=request.include_tool_recommendations,
            ))
        return StartAgentPlannerResponse(run_id=run_id, conversation_id=conversation_id)

    return await queue_once(StartAgentPlannerResponse, request.request_id, ctx, caller, queue)


# ---------------------------------------------------------------------------
# Planner conversation persistence
# ---------------------------------------------------------------------------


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
    running = await planning_runs.running([c["id"] for c in convs])
    return PlannerConversationListResponse(
        conversations=[_to_planner_conv_response({**c, "running_run_id": running.get(c["id"])}) for c in convs],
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
    """Return a planner conversation with its messages, and the run or the choice of tools that it waits for."""
    try:
        conv = await agent_planner_history.get_conversation(conversation_id, user_id=ctx.user_id)
        running = (await planning_runs.running([conversation_id])).get(conversation_id)  # first: see ``get_chat_history``
        messages = await agent_planner_turns.settled(conversation_id)
        return _to_planner_conv_response({
            **conv, "messages": messages, "running_run_id": running,
            "tool_selection": None if running else agent_planner_turns.open_selection(messages, conversation_id),
        })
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
    """Delete a planner conversation, and stop what runs for it."""
    try:
        await agent_planner_history.delete_conversation(
            conversation_id, user_id=ctx.user_id,
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    await planning_runs.forget(conversation_id)


# ---------------------------------------------------------------------------
# Agent CRUD
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=AgentResponse,
    status_code=201,
)
async def create_agent(request: CreateAgentRequest, ctx: AuthContext = Depends(require_builder_dep)):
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
        await check_agent_config(request.config)
        row = await agent_dal.create_agent(data)
        await version_service.record(version_service.ENTITY_AGENT, row, ctx.author)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/similar", response_model=SimilarAgentsResponse, dependencies=[Depends(require_builder_dep)])
async def find_similar_agents(request: SimilarAgentsRequest):
    """Name the agents that may already do this, before somebody builds another one."""
    return SimilarAgentsResponse(agents=[SimilarAgent(**one) for one in await similar_agents.find(request.text)])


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


@router.get("/{agent_id}/uses", response_model=UsesResponse)
async def agent_uses(agent_id: str):
    """The steps of workflows that are linked to an agent, and whether each has its newest version."""
    row = await agent_dal.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    now = without_secrets(row.get("config") or {})
    return UsesResponse(agents=[], steps=[
        StepUse(
            id=str(step["id"]), name=step["name"], workflow_id=str(step["workflow_id"]), workflow_name=step["workflow_name"],
            state="follows" if follows(step["config"]) else "current" if without_secrets(of_the_agent(step["config"])) == now else "behind",
        ) for step in await steps_of(str(row["id"]))
    ])


@router.put("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    agent_id: str, request: UpdateAgentRequest, ctx: AuthContext = Depends(require_builder_dep),
):
    """Update a standalone agent's name, description, or configuration.

    When its changes need approval, they go to its draft: the answer has the agent as it runs, and ``draft_state``.
    """
    updates = request.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        return _to_response(await publishing.save(await _agent(agent_id), updates, ctx))
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, ctx: AuthContext = Depends(require_builder_dep)):
    """Delete a standalone agent. The general agent stays: everybody's chat needs it."""
    row = await agent_dal.get_agent(agent_id)  # its id, because Postgres also accepts other spellings of a UUID
    if row and row["id"] == GENERAL_AGENT_ID:
        raise HTTPException(
            status_code=409,
            detail="The General Assistant is built in and cannot be deleted. You can change it instead.",
        )
    if row:
        try:
            await check_unused(str(row["id"]))
        except WorkflowBuilderError as e:
            raise HTTPException(status_code=e.status_code, detail=e.message)
        if row.get("needs_approval") and not ctx.can_manage_roles():
            raise HTTPException(status_code=403, detail="Changes of this agent need approval, so only an Admin can delete it.")
    deleted = await agent_dal.delete_agent(agent_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Agent not found")
    await version_service.delete_entity_history(version_service.ENTITY_AGENT, row["id"] if row else agent_id, ctx.author)


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------


@router.put("/{agent_id}/approval", response_model=AgentResponse)
async def set_approval(agent_id: str, request: AgentApprovalRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """Say whether changes of an agent need approval. Only an Admin can turn it off."""
    return await _published(publishing.set_needs_approval(await _agent(agent_id), request.needs_approval, ctx))


@router.get("/{agent_id}/draft", response_model=AgentDraftResponse)
async def get_draft(agent_id: str, ctx: AuthContext = Depends(require_builder_dep)):
    """Return the saved change that no run uses yet, and how it differs from the agent."""
    row = await _agent(agent_id)
    try:
        return AgentDraftResponse(**publishing.details(row, ctx))
    except WorkflowBuilderError as e:
        raise Refusal(e)


@router.post("/{agent_id}/draft/ask", response_model=AgentResponse)
async def ask_for_approval(agent_id: str, request: AskForApprovalRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """Ask for the approval of the draft."""
    return await _published(publishing.ask(await _agent(agent_id), request.note, ctx))


@router.post("/{agent_id}/draft/publish", response_model=AgentResponse)
async def publish_draft(agent_id: str, request: DraftRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """Make the draft the agent. When that needs approval, this is it: not for those who changed the draft."""
    return await _published(publishing.publish(await _agent(agent_id), request.revision, ctx))


@router.post("/{agent_id}/draft/send-back", response_model=AgentResponse)
async def send_draft_back(agent_id: str, request: SendBackRequest, ctx: AuthContext = Depends(require_builder_dep)):
    """Do not approve the draft, and say why."""
    return await _published(publishing.send_back(await _agent(agent_id), request.revision, request.note, ctx))


@router.post("/{agent_id}/draft/discard", response_model=AgentResponse, dependencies=[Depends(require_builder_dep)])
async def discard_draft(agent_id: str, request: DraftRequest):
    """Delete the draft. The agent stays as it is."""
    return await _published(publishing.discard(await _agent(agent_id), request.revision))


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

async def _own(agent_id: str, own: Callable[[str, AuthContext], Awaitable[str]], thread_id: str, ctx: AuthContext) -> str:
    """``own`` the thread, for who may use the agent."""
    await ensure_may_use([agent_id], ctx)
    if not await agent_dal.get_agent(agent_id):
        raise HTTPException(status_code=404, detail="Agent not found")
    return await own(thread_id, ctx)


@router.post("/{agent_id}/chat/start", response_model=StartRunResponse)
async def start_chat(
    agent_id: str,
    request: AgentChatRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue a message to a standalone agent. Its answer comes on ``/runs/{run_id}/events``."""
    thread_id = request.thread_id or new_chat_id(agent_id, with_draft=request.with_draft)
    if agent_dal.is_draft_chat(thread_id) and not ctx.can_mutate_workflows():
        raise HTTPException(status_code=403, detail="Builder role or higher required")
    attachments = [a.model_dump() for a in request.attachments] or None

    async def enqueue(run_id: str, **job: Any) -> None:
        if not request.conversation_id:  # only this history shows the message then, so it is there from now on
            await save_question(agent_id, thread_id, request.message, attachments, run_id)
        await queue_manager.enqueue_user_workflow(run_id=run_id, message=request.message, **job)

    return await start_run(
        request, ctx, thread_id, partial(_own, agent_id, ownership.claim),
        enqueue,
        text=request.message, target_type="agent", target_id=agent_id, attachments=attachments,
    )


@router.post("/{agent_id}/chat/{thread_id}/resume", response_model=StartRunResponse, dependencies=[Depends(own_thread)])
async def resume_chat(
    agent_id: str,
    thread_id: str,
    request: AgentResumeRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Enqueue the answer to a question of a standalone agent that needs no reviewer."""
    answer = "approved" if request.decision == "approved" else rejection(request.feedback)
    return await start_run(
        request, ctx, thread_id, partial(_own, agent_id, ownership.require),
        partial(queue_manager.enqueue_user_resume, human_input=answer),
        text=answer, target_type="agent", target_id=agent_id,
    )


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
    running = await chat_turns.running_on(list(shown))
    return AgentThreadListResponse(
        threads=[
            AgentThreadSummary(**t, running_run_id=running.get(t["thread_id"])) for t in threads if t["thread_id"] in shown
        ],
    )


@router.get(
    "/{agent_id}/chat/{thread_id}/history",
    response_model=AgentChatHistoryResponse,
    dependencies=[Depends(own_thread)],
)
async def get_chat_history(agent_id: str, thread_id: str):
    """Return message history for an agent chat thread, and the run or the question that it waits for."""
    running = (await chat_turns.running_on([thread_id])).get(thread_id)  # first: what it says is among the messages then
    question = None if running else await reviewer_questions.open_question(thread_id, agent_id)
    messages = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    return AgentChatHistoryResponse(
        thread_id=thread_id,
        running_run_id=running,
        open_question=question,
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

async def _agent(agent_id: str) -> dict[str, Any]:
    row = await agent_dal.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    return row


async def _published(change: Awaitable[dict[str, Any]]) -> AgentResponse:
    try:
        return _to_response(await change)
    except WorkflowBuilderError as e:
        raise Refusal(e)


def _to_response(row: dict[str, Any]) -> AgentResponse:
    return AgentResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        config=row.get("config", {}),
        department_id=row.get("department_id"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
        needs_approval=bool(row.get("needs_approval")),
        draft_state=(row.get("draft") or {}).get("state"),
    )


def _to_planner_conv_response(row: dict[str, Any]) -> PlannerConversationResponse:
    messages_raw = row.get("messages", [])
    messages = [PlannerMessageResponse(**m) for m in messages_raw] if messages_raw else []
    return PlannerConversationResponse(
        id=row["id"],
        user_id=row.get("user_id"),
        title=row.get("title", ""),
        created_at=row.get("created_at"),
        running_run_id=row.get("running_run_id"),
        tool_selection=row.get("tool_selection"),
        messages=messages,
    )
