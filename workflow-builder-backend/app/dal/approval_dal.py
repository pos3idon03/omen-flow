"""Data access layer for workflow approvals."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "approvals"
MEMBERS_TABLE = "operational_role_members"


async def create_approval(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_pending_approval_for_context(
    workflow_id: str,
    thread_id: str,
    node_name: str,
) -> Optional[dict[str, Any]]:
    """Return an existing pending approval for the same workflow/thread/node context."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .eq("thread_id", thread_id)
        .eq("node_name", node_name)
        .eq("status", "pending")
        .order("created_at", desc=False)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_approval(approval_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", approval_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def resolve_if_pending(
    approval_id: str, updates: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Apply ``updates`` only while the approval is pending; None when it no longer is.

    One conditional update, so of several answers at once exactly one gets the row.
    """
    result = (
        db_manager.table(TABLE)
        .update(updates)
        .eq("id", approval_id)
        .eq("status", "pending")
        .execute()
    )
    return result.data[0] if result.data else None


async def reopen(
    approval_id: str, decision: str, metadata: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Make an approval pending again after its ``decision`` could not be acted on."""
    result = (
        db_manager.table(TABLE)
        .update({
            "status": "pending",
            "resolved_at": None,
            "resolved_by": None,
            "feedback": None,
            "metadata": metadata,
        })
        .eq("id", approval_id)
        .eq("status", decision)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_all_pending_thread_ids() -> set[str]:
    """Return thread_ids that have at least one pending approval."""
    result = (
        db_manager.table(TABLE)
        .select("thread_id")
        .eq("status", "pending")
        .execute()
    )
    return {str(row["thread_id"]) for row in result.data if row.get("thread_id")}


async def list_pending_for_roles(role_ids: list[str]) -> list[dict[str, Any]]:
    """Approvals the user can act on (To Give) -- pending items for their operational roles."""
    if not role_ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("operational_role_id", role_ids)
        .eq("status", "pending")
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def list_requested_by(user_id: str) -> list[dict[str, Any]]:
    """Approvals the user requested (To Receive) -- pending items they are waiting on."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("requested_by", user_id)
        .eq("status", "pending")
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def list_done_for_user(user_id: str, role_ids: list[str]) -> list[dict[str, Any]]:
    """Resolved approvals relevant to the user (approved or rejected)."""
    results: list[dict[str, Any]] = []

    requested = (
        db_manager.table(TABLE)
        .select("*")
        .eq("requested_by", user_id)
        .in_("status", ["approved", "rejected"])
        .order("resolved_at", desc=True)
        .limit(50)
        .execute()
    )
    results.extend(requested.data)

    if role_ids:
        acted = (
            db_manager.table(TABLE)
            .select("*")
            .in_("operational_role_id", role_ids)
            .in_("status", ["approved", "rejected"])
            .order("resolved_at", desc=True)
            .limit(50)
            .execute()
        )
        seen = {r["id"] for r in results}
        for row in acted.data:
            if row["id"] not in seen:
                results.append(row)

    results.sort(key=lambda r: r.get("resolved_at") or r.get("created_at") or "", reverse=True)
    return results[:50]


async def get_usernames_for_user_ids(user_ids: list[str]) -> dict[str, str]:
    """Return a mapping of user_id to username for the provided IDs."""
    if not user_ids:
        return {}

    result = (
        db_manager.table(MEMBERS_TABLE)
        .select("user_id,username")
        .in_("user_id", user_ids)
        .execute()
    )

    mapping: dict[str, str] = {}
    for row in result.data:
        user_id = row.get("user_id")
        username = row.get("username")
        if not user_id or not username:
            continue
        mapping[str(user_id)] = str(username)
    return mapping
