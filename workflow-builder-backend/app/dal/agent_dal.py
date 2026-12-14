"""Data access layer for standalone agent persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "standalone_agents"


async def create_agent(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def create_agent_if_missing(data: dict[str, Any]) -> bool:
    """Insert an agent unless its id exists, in one step. False when it did, and then nothing changes."""
    result = db_manager.table(TABLE).upsert(data, on_conflict="id", ignore_duplicates=True).execute()
    return bool(result.data)


async def get_agent(agent_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", agent_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_agents() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


async def update_agent(
    agent_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    data["updated_at"] = "now()"
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", agent_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_agent(agent_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", agent_id)
        .execute()
    )
    return len(result.data) > 0
