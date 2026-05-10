"""Internal workflows liaison: unified routing for chat and trigger channels."""

from app.features.workflow.workflows_liaison_internal.attachment_gate import (
    needs_attachment_summary,
)
from app.features.workflow.workflows_liaison_internal.candidate_catalog import (
    CHAT_CHANNEL,
    fetch_candidate_workflows,
    filter_workflows_by_allowed_ids,
    list_all_workflow_summaries,
    to_liaison_refs,
)
from app.features.workflow.workflows_liaison_internal.liaison_llm import (
    liaison_result_to_matches,
    route_with_liaison_llm,
)
from app.features.workflow.workflows_liaison_internal.routing_payload import (
    build_routing_payload_dict,
    merge_user_text_with_document_context,
    routing_payload_to_llm_user_content,
)
from app.features.workflow.workflows_liaison_internal.types import (
    AttachmentGateResult,
    LiaisonRouteResult,
    LiaisonWorkflowRef,
    MatchPresentation,
    RoutingContextInput,
)

__all__ = [
    "CHAT_CHANNEL",
    "AttachmentGateResult",
    "LiaisonRouteResult",
    "LiaisonWorkflowRef",
    "MatchPresentation",
    "RoutingContextInput",
    "build_routing_payload_dict",
    "fetch_candidate_workflows",
    "filter_workflows_by_allowed_ids",
    "liaison_result_to_matches",
    "list_all_workflow_summaries",
    "merge_user_text_with_document_context",
    "needs_attachment_summary",
    "route_with_liaison_llm",
    "routing_payload_to_llm_user_content",
    "to_liaison_refs",
]
