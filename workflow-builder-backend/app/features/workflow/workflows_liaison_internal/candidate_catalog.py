"""Resolve candidate workflows for a channel type and optional ACL."""

from __future__ import annotations

from typing import Any

from app.dal import node_dal
from app.dal.database import db_manager
from app.features.workflow.workflows_liaison_internal.types import LiaisonWorkflowRef

CHAT_CHANNEL = "chat"


def filter_workflows_by_allowed_ids(
    workflows: list[dict[str, Any]],
    allowed_workflow_ids: set[str] | None,
) -> list[dict[str, Any]]:
    """If allowed_workflow_ids is set, keep only those IDs."""
    if allowed_workflow_ids is None:
        return workflows
    allowed = {str(x) for x in allowed_workflow_ids}
    return [w for w in workflows if str(w["id"]) in allowed]


async def list_all_workflow_summaries() -> list[dict[str, Any]]:
    """Return id, name, description for every workflow."""
    result = (
        db_manager.table("workflows")
        .select("id, name, description")
        .execute()
    )
    return result.data


async def find_candidate_workflow_ids_for_channel(channel_type: str) -> list[str]:
    """Workflow IDs that may receive traffic from this channel (trigger-based).

    Requires a trigger node whose ``trigger_service`` matches the channel
    (including ``chat`` for in-app chat).
    """
    return await node_dal.list_workflow_ids_by_trigger_service(channel_type)


async def fetch_candidate_workflows(
    channel_type: str,
    allowed_workflow_ids: set[str] | None,
) -> list[dict[str, Any]]:
    """Lightweight workflow rows for liaison routing."""
    ids = await find_candidate_workflow_ids_for_channel(channel_type)
    if allowed_workflow_ids is not None:
        allowed = {str(x) for x in allowed_workflow_ids}
        ids = [i for i in ids if str(i) in allowed]
    if not ids:
        return []

    result = (
        db_manager.table("workflows")
        .select("id, name, description")
        .in_("id", ids)
        .execute()
    )
    return result.data


def to_liaison_refs(workflows: list[dict[str, Any]]) -> list[LiaisonWorkflowRef]:
    return [
        LiaisonWorkflowRef(
            id=str(w["id"]),
            name=str(w.get("name", "")),
            description=str(w.get("description", "") or ""),
        )
        for w in workflows
    ]
