"""Data access layer for per-user agent access grants."""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "agent_access"


async def list_all() -> list[dict[str, Any]]:
    """Return every agent-access grant (admin view)."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


async def list_access_for_user(user_id: str) -> list[dict[str, Any]]:
    """Return all grants for a specific user."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("user_id", user_id)
        .execute()
    )
    return result.data


async def list_access_for_agent(agent_id: str) -> list[dict[str, Any]]:
    """Return all users granted access to a specific agent."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("agent_id", agent_id)
        .execute()
    )
    return result.data


async def grant_access(data: dict[str, Any]) -> dict[str, Any]:
    """Insert a single agent-access grant."""
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def revoke_access(access_id: str) -> bool:
    """Delete a single grant by its primary key."""
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", access_id)
        .execute()
    )
    return len(result.data) > 0


async def revoke_all_for_user(user_id: str) -> int:
    """Remove every agent grant for a user. Returns count deleted."""
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("user_id", user_id)
        .execute()
    )
    return len(result.data)


async def sync_user_agent_access(
    user_id: str,
    agents: list[dict[str, str]],
    username: str = "",
    email: str = "",
) -> list[dict[str, Any]]:
    """Replace all agent grants for a user with the supplied list.

    ``agents`` is a list of dicts each containing at least ``agent_id``.
    """
    await revoke_all_for_user(user_id)
    if not agents:
        return []

    now = datetime.now(timezone.utc).isoformat()
    rows = [
        {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "agent_id": a["agent_id"],
            "username": username,
            "email": email,
            "created_at": now,
        }
        for a in agents
    ]
    result = db_manager.table(TABLE).insert(rows).execute()
    return result.data
