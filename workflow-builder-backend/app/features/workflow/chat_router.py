"""ChatRouter: routes web-chat messages via workflows_liaison_internal.

Used by the ``/chat`` REST endpoints. The app starts the run itself (``/runs/start``).
"""

from __future__ import annotations

from typing import Any

from app.features.workflow.workflows_liaison_internal import (
    CHAT_CHANNEL,
    fetch_candidate_workflows,
    liaison_result_to_matches,
    list_all_workflow_summaries,
    merge_user_text_with_document_context,
    route_with_liaison_llm,
    to_liaison_refs,
)
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput


async def list_all_workflows() -> list[dict[str, Any]]:
    """Return lightweight summaries of every workflow (builder / legacy listing)."""
    return await list_all_workflow_summaries()


async def list_chat_trigger_workflows(
    allowed_workflow_ids: set[str] | None,
) -> list[dict[str, Any]]:
    """Workflows that expose a Chat trigger, optional ACL intersection."""
    return await fetch_candidate_workflows(CHAT_CHANNEL, allowed_workflow_ids)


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
