"""Data access layer for workflow approvals."""

from collections.abc import Callable
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "approvals"
MEMBERS_TABLE = "operational_role_members"
# How far the answer got (see ``approval_resume``). Each is written by another process.
_MARKS = ("resume_queued_at", "resume_started_at", "resume_given_up_at")
_TRIES = 5
_PAGE_SIZE = 1000  # PostgREST gives no more rows at once
_DONE = ["approved", "rejected", "superseded"]


async def create_approval(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def list_for_thread(workflow_id: str, thread_id: str) -> list[dict[str, Any]]:
    """Every approval of one run, oldest first."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .eq("thread_id", thread_id)
        .order("created_at", desc=False)
        .execute()
    )
    return result.data


async def list_on_thread(thread_id: str) -> list[dict[str, Any]]:
    """Every approval of one thread, for whatever runs on it."""
    return db_manager.table(TABLE).select("*").eq("thread_id", thread_id).execute().data


async def list_for_plan(plan_run_id: str) -> list[dict[str, Any]]:
    """Every approval that a run of a plan asked for (see ``waiting_steps.marks``)."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("metadata->>plan_run_id", plan_run_id)
        .execute()
    )
    return result.data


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
    """Make an approval pending again after its ``decision`` could not be acted on. None when it has begun after all."""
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
        .is_("metadata->>resume_started_at", "null")
        .execute()
    )
    return result.data[0] if result.data else None


async def change(
    approval_id: str, updates_for: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> Optional[dict[str, Any]]:
    """Write what ``updates_for`` says about the row, unless somebody has written meanwhile: then it is asked again.

    So of two writers none takes away a mark of the other. Returns the row as it was
    read, or None when there is none or ``updates_for`` returned None. Raises when it cannot be written.
    """
    for _ in range(_TRIES):
        approval = await get_approval(approval_id)
        updates = updates_for(approval) if approval else None
        if updates is None:
            return None
        query = db_manager.table(TABLE).update(updates).eq("id", approval_id).eq("status", approval["status"])
        for mark in _MARKS:
            value = (approval.get("metadata") or {}).get(mark)
            column = f"metadata->>{mark}"
            query = query.eq(column, value) if value else query.is_(column, "null")
        if query.execute().data:
            return approval
    raise RuntimeError("The approval is written all the time.")


async def list_due(now: str, limit: int, offset: int = 0) -> list[str]:
    """The ids of pending approvals whose deadline has passed, the oldest deadline first."""
    result = (
        db_manager.table(TABLE)
        .select("id")
        .eq("status", "pending")
        .lte("expires_at", now)
        .order("expires_at", desc=False)
        .order("id", desc=False)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return [row["id"] for row in result.data]


async def list_resumes_never_queued(
    resolved_after: str, resolved_before: str, limit: int,
) -> list[dict[str, Any]]:
    """Answered approvals with a known pause whose resume was neither queued nor begun."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("status", ["approved", "rejected"])
        .gt("resolved_at", resolved_after)
        .lt("resolved_at", resolved_before)
        .not_.is_("interrupt_data->>interrupt_id", "null")
        .is_("metadata->>resume_queued_at", "null")
        .is_("metadata->>resume_started_at", "null")
        .is_("metadata->>resume_given_up_at", "null")
        .order("resolved_at", desc=False)
        .limit(limit)
        .execute()
    )
    return result.data


async def list_resumes_never_started(
    resolved_after: str, resolved_before: str, limit: int, offset: int = 0,
) -> list[dict[str, Any]]:
    """Answered approvals with a known pause whose resume was queued but did not begin."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("status", ["approved", "rejected"])
        .gt("resolved_at", resolved_after)
        .lt("resolved_at", resolved_before)
        .not_.is_("interrupt_data->>interrupt_id", "null")
        .not_.is_("metadata->>resume_queued_at", "null")
        .is_("metadata->>resume_started_at", "null")
        .is_("metadata->>resume_given_up_at", "null")
        .order("resolved_at", desc=False)
        .order("id", desc=False)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def list_resumes_given_up(resolved_before: str, limit: int) -> list[dict[str, Any]]:
    """Answers that never began and are too old to queue again, if not yet reported."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("status", ["approved", "rejected"])
        .lt("resolved_at", resolved_before)
        .not_.is_("interrupt_data->>interrupt_id", "null")
        .is_("metadata->>resume_started_at", "null")
        .is_("metadata->>resume_given_up_at", "null")
        .order("resolved_at", desc=False)
        .limit(limit)
        .execute()
    )
    return result.data


async def list_resolved(resolved_after: str, limit: int) -> list[dict[str, Any]]:
    """When approvals were answered since a time, and on which threads, oldest first."""
    result = (
        db_manager.table(TABLE)
        .select("thread_id,resolved_at")
        .gte("resolved_at", resolved_after)
        .order("resolved_at", desc=False)
        .limit(limit)
        .execute()
    )
    return result.data


async def list_all_pending_thread_ids() -> set[str]:
    """Return thread_ids that have at least one pending approval."""
    threads: set[str] = set()
    last: str | None = None
    while True:  # one request gives at most ``_PAGE_SIZE`` of them
        query = db_manager.table(TABLE).select("id,thread_id").eq("status", "pending").order("id").limit(_PAGE_SIZE)
        page = (query.gt("id", last) if last else query).execute().data
        threads.update(str(row["thread_id"]) for row in page if row.get("thread_id"))
        if len(page) < _PAGE_SIZE:
            return threads
        last = page[-1]["id"]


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


async def list_pending_without_role() -> list[dict[str, Any]]:
    """Pending approvals that no operational role was chosen for."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .is_("operational_role_id", "null")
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


async def list_done_for_user(user_id: str | None, role_ids: list[str]) -> list[dict[str, Any]]:
    """Approvals relevant to the user that were answered, or closed without an answer (superseded)."""
    results: list[dict[str, Any]] = []

    if user_id:
        requested = (
            db_manager.table(TABLE)
            .select("*")
            .eq("requested_by", user_id)
            .in_("status", _DONE)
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
            .in_("status", _DONE)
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


async def get_member_contacts(user_ids: list[str]) -> dict[str, tuple[str, str]]:
    """``(username, email)`` by user id, of those who are members of an operational role and have a name there."""
    if not user_ids:
        return {}
    result = (
        db_manager.table(MEMBERS_TABLE)
        .select("user_id,username,email")
        .in_("user_id", user_ids)
        .execute()
    )
    return {
        str(row["user_id"]): (str(row["username"]), row.get("email") or "")
        for row in result.data if row.get("user_id") and row.get("username")
    }
