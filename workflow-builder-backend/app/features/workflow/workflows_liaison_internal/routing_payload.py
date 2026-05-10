"""Build structured JSON payloads for the liaison routing LLM."""

from __future__ import annotations

import json
from typing import Any

from app.features.workflow.workflows_liaison_internal.types import (
    LiaisonWorkflowRef,
    RoutingContextInput,
)


def build_routing_payload_dict(
    *,
    channel: str,
    user_message: str,
    workflows: list[LiaisonWorkflowRef],
    attachment_summaries: str | None = None,
    routing_context: RoutingContextInput | None = None,
    conversation_history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Assemble the JSON object consumed by the liaison LLM (also serializable for logs)."""
    payload: dict[str, Any] = {
        "channel": channel,
        "user_message": user_message,
        "attachment_summaries": (attachment_summaries or "").strip() or None,
        "workflows": [w.to_dict() for w in workflows],
    }
    if conversation_history:
        payload["conversation_history"] = conversation_history
    if routing_context:
        rc: dict[str, Any] = {"follow_up_message": routing_context.user_message}
        if routing_context.prior_suggested_workflow_id:
            rc["prior_suggested_workflow_id"] = routing_context.prior_suggested_workflow_id
        if routing_context.prior_suggested_workflow_name:
            rc["prior_suggested_workflow_name"] = routing_context.prior_suggested_workflow_name
        if routing_context.rejection_reason:
            rc["rejection_reason"] = routing_context.rejection_reason
        if routing_context.clarification_notes:
            rc["clarification_notes"] = routing_context.clarification_notes
        payload["routing_context"] = rc
    return payload


def routing_payload_to_llm_user_content(payload: dict[str, Any]) -> str:
    """Serialize payload for the HumanMessage (compact JSON)."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def merge_user_text_with_document_context(
    message: str,
    document_context: str | None,
) -> str:
    """Legacy chat shape: prepend free text with an optional document summary block."""
    context = (document_context or "").strip()
    if not context:
        return message
    return f"{message}\n\nDocument summary from user:\n{context}"
