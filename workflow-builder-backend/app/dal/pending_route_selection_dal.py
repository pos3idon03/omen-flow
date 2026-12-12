"""DAL for pending channel route confirmations and attachment-summary gates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "pending_route_selections"

_DEFAULT_TTL_HOURS = 24


async def create_pending(data: dict[str, Any]) -> dict[str, Any]:
    """Insert a pending row. Sets expires_at if omitted."""
    row = {**data}
    if not row.get("expires_at"):
        row["expires_at"] = (
            datetime.now(UTC) + timedelta(hours=_DEFAULT_TTL_HOURS)
        ).isoformat()
    result = db_manager.table(TABLE).insert(row).execute()
    return result.data[0]


async def get_active_for_sender(
    channel_id: str,
    sender_key: str,
) -> Optional[dict[str, Any]]:
    """Oldest unresolved, non-expired pending row for this sender."""
    now = datetime.now(UTC)
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("channel_id", channel_id)
        .eq("sender_key", sender_key)
        .eq("resolved", False)
        .order("created_at", desc=False)
        .limit(10)
        .execute()
    )
    for row in result.data or []:
        exp = row.get("expires_at")
        if not exp:
            return row
        try:
            exp_dt = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
            if exp_dt > now:
                return row
        except (TypeError, ValueError):
            return row
    return None


async def resolve_pending(pending_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update({"resolved": True})
        .eq("id", pending_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def update_pending(
    pending_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", pending_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def claim_pending(pending_id: str) -> bool:
    """Resolve the row only if it is still open; True for the one caller that did."""
    result = (
        db_manager.table(TABLE)
        .update({"resolved": True})
        .eq("id", pending_id)
        .eq("resolved", False)
        .execute()
    )
    return bool(result.data)


async def update_pending_if_open(
    pending_id: str, expected_state: str, data: dict[str, Any],
) -> bool:
    """Update the row only if it is still unresolved and in ``expected_state``."""
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", pending_id)
        .eq("resolved", False)
        .eq("state", expected_state)
        .execute()
    )
    return bool(result.data)
