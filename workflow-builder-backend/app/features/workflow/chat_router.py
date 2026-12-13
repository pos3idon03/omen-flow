"""ChatRouter: routes web-chat messages via workflows_liaison_internal.

Used by the ``/chat`` REST endpoints. Execution paths pick one workflow via the
liaison LLM (no silent fallback when nothing matches).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from app.features.workflow import workflow_executor
from app.features.workflow.pause_gate import AppAnswer
from app.features.workflow.workflows_liaison_internal import (
    CHAT_CHANNEL,
    fetch_candidate_workflows,
    liaison_result_to_matches,
    list_all_workflow_summaries,
    merge_user_text_with_document_context,
    needs_attachment_summary,
    route_with_liaison_llm,
    to_liaison_refs,
)
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


def build_annotated_message(
    message: str,
    conversation_history: list[dict[str, str]] | None,
) -> str:
    """Wrap the current query with previous conversation context when available.

    Returns the raw *message* unchanged if there is no history.
    """
    if not conversation_history:
        return message

    parts: list[str] = ["[Previous Context]"]
    for entry in conversation_history:
        role = entry.get("role", "user").capitalize()
        content = entry.get("content", "")
        parts.append(f"{role}: {content}")
    parts.append("")
    parts.append("[Current Query]")
    parts.append(message)
    return "\n".join(parts)


async def list_all_workflows() -> list[dict[str, Any]]:
    """Return lightweight summaries of every workflow (builder / legacy listing)."""
    return await list_all_workflow_summaries()


async def list_chat_trigger_workflows(
    allowed_workflow_ids: set[str] | None,
) -> list[dict[str, Any]]:
    """Workflows that expose a Chat trigger, optional ACL intersection."""
    return await fetch_candidate_workflows(CHAT_CHANNEL, allowed_workflow_ids)


async def route_and_execute(
    message: str,
    llm_config_id: str | None = None,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    allowed_execute_workflow_ids: set[str] | None = None,
    requester_user_id: str | None = None,
    attachment_summaries: str | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    app: AppAnswer = AppAnswer(),
) -> dict[str, Any]:
    """Pick the best workflow via liaison LLM, then execute (non-streaming)."""
    gate = needs_attachment_summary(
        attachments, attachment_summaries, document_context=None,
    )
    if gate.needs_context:
        raise WorkflowBuilderError(
            gate.prompt_for_user,
            status_code=400,
        )

    workflows = await fetch_candidate_workflows(CHAT_CHANNEL, allowed_execute_workflow_ids)
    if not workflows:
        raise WorkflowBuilderError(
            "No workflows available for your account",
            status_code=403,
        )

    refs = to_liaison_refs(workflows)
    result = await route_with_liaison_llm(
        channel=CHAT_CHANNEL,
        user_message=message,
        workflows=refs,
        llm_config_id=llm_config_id,
        attachment_summaries=attachment_summaries,
        conversation_history=conversation_history,
        activity_source="chat_routing",
        activity_actor="chat_router",
    )
    if not result.primary_workflow_id:
        raise WorkflowBuilderError(
            "No workflow matched your request. Try rephrasing or pick a workflow manually.",
            status_code=404,
        )

    # An answer is passed on as it was typed: with more around it, a yes would be none.
    enriched_message = message if app.interrupt_id else build_annotated_message(message, conversation_history)

    return await workflow_executor.execute_workflow(
        workflow_id=result.primary_workflow_id,
        message=enriched_message,
        thread_id=thread_id,
        attachments=attachments,
        requester_user_id=requester_user_id,
        app=app,
    )


def _routing_step_event(
    step: str,
    detail: str,
    step_number: int,
    total_steps: int,
) -> str:
    """Build an SSE line for a routing progress step."""
    return (
        f"data: {json.dumps({'type': 'routing_step', 'step': step, 'detail': detail, 'step_number': step_number, 'total_steps': total_steps})}\n\n"
    )


async def route_and_execute_stream(
    message: str,
    llm_config_id: str | None = None,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    allowed_execute_workflow_ids: set[str] | None = None,
    requester_user_id: str | None = None,
    attachment_summaries: str | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    app: AppAnswer = AppAnswer(),
) -> AsyncIterator[str]:
    """Pick the best workflow via liaison LLM, then stream execution via SSE."""
    gate = needs_attachment_summary(
        attachments, attachment_summaries, document_context=None,
    )
    if gate.needs_context:
        raise WorkflowBuilderError(
            gate.prompt_for_user,
            status_code=400,
        )

    yield _routing_step_event("analyzing", "Analyzing your request…", 1, 3)

    workflows = await fetch_candidate_workflows(CHAT_CHANNEL, allowed_execute_workflow_ids)
    if not workflows:
        raise WorkflowBuilderError(
            "No workflows available for your account",
            status_code=403,
        )

    yield _routing_step_event(
        "evaluating",
        f"Evaluating {len(workflows)} available workflow{'s' if len(workflows) != 1 else ''}…",
        2,
        3,
    )

    refs = to_liaison_refs(workflows)
    result = await route_with_liaison_llm(
        channel=CHAT_CHANNEL,
        user_message=message,
        workflows=refs,
        llm_config_id=llm_config_id,
        attachment_summaries=attachment_summaries,
        conversation_history=conversation_history,
        activity_source="chat_routing",
        activity_actor="chat_router",
    )
    if not result.primary_workflow_id:
        raise WorkflowBuilderError(
            "No workflow matched your request. Try rephrasing or pick a workflow manually.",
            status_code=404,
        )

    matched_id = result.primary_workflow_id
    matched_name = next(
        (wf["name"] for wf in workflows if str(wf["id"]) == matched_id),
        "Unknown",
    )

    yield _routing_step_event("matched", f"Selected workflow: {matched_name}", 3, 3)
    yield f"data: {json.dumps({'type': 'routed', 'workflow_id': matched_id, 'workflow_name': matched_name})}\n\n"

    # An answer is passed on as it was typed: with more around it, a yes would be none.
    enriched_message = message if app.interrupt_id else build_annotated_message(message, conversation_history)

    try:
        async for chunk in workflow_executor.execute_workflow_stream(
            workflow_id=matched_id,
            message=enriched_message,
            thread_id=thread_id,
            attachments=attachments,
            requester_user_id=requester_user_id,
            app=app,
        ):
            yield chunk
    except asyncio.CancelledError:
        logger.info("Chat stream cancelled (client disconnected)")
        return


async def resume_and_stream(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    app: AppAnswer = AppAnswer(),
) -> AsyncIterator[str]:
    """Resume an interrupted workflow in the chat context with SSE streaming."""
    try:
        async for chunk in workflow_executor.resume_workflow_stream(
            workflow_id=workflow_id,
            thread_id=thread_id,
            human_input=human_input,
            attachments=attachments,
            requester_user_id=requester_user_id,
            app=app,
        ):
            yield chunk
    except asyncio.CancelledError:
        logger.info("Chat resume stream cancelled (client disconnected)")
        return


async def route_match(
    message: str,
    llm_config_id: str | None = None,
    document_context: str | None = None,
    attachment_summaries: str | None = None,
    allowed_workflow_ids: set[str] | None = None,
    routing_context: RoutingContextInput | None = None,
    conversation_history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Find the best-matching workflow and alternatives without executing."""
    combined_summary = (attachment_summaries or document_context or "").strip() or None
    user_message = merge_user_text_with_document_context(message, document_context)

    workflows = await fetch_candidate_workflows(CHAT_CHANNEL, allowed_workflow_ids)
    if not workflows:
        return {"matched_workflow": None, "alternatives": [], "available_workflows": []}

    refs = to_liaison_refs(workflows)
    result = await route_with_liaison_llm(
        channel=CHAT_CHANNEL,
        user_message=user_message,
        workflows=refs,
        llm_config_id=llm_config_id,
        attachment_summaries=combined_summary,
        routing_context=routing_context,
        conversation_history=conversation_history,
        activity_source="chat_routing",
        activity_actor="chat_router",
    )
    matched, alts = liaison_result_to_matches(workflows, result)
    available = [
        {"id": str(w["id"]), "name": w["name"], "description": w.get("description", "") or ""}
        for w in workflows
    ]
    return {
        "matched_workflow": matched,
        "alternatives": alts,
        "available_workflows": available,
    }
