"""Data access layer for standalone agent persistence."""

import re
from typing import Any, Optional

from app.dal.database import db_manager
from app.dal.many_rows import rows_for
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


DRAFT_CHAT = "draft-"  # begins the last part of the id of a conversation with the draft of an agent


def is_draft_chat(thread_id: str) -> bool:
    """Not compared with the agent: Postgres accepts several spellings of its id."""
    return re.match(rf"ag-.{{8}}-{DRAFT_CHAT}", thread_id) is not None


async def get_agent_of_chat(agent_id: str, thread_id: str | None) -> Optional[dict[str, Any]]:
    """The agent as it answers in this conversation: as its draft in one that tests it, while there is a draft."""
    row = await get_agent(agent_id)
    if row and row.get("draft") and is_draft_chat(thread_id or ""):
        return {**row, **{key: row["draft"][key] for key in ("name", "description", "config")}}
    return row


async def change_draft(agent_id: str, data: dict[str, Any], revision: str | None = None) -> Optional[dict[str, Any]]:
    """Write these columns. With a ``revision`` only while the draft is that one, in one step."""
    query = db_manager.table(TABLE).update(data).eq("id", agent_id)
    result = (query.eq("draft_revision", revision) if revision is not None else query).execute()
    return result.data[0] if result.data else None


async def configs_of(agent_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The configs of these agents by their ids. One that does not exist is left out."""
    rows = rows_for(agent_ids, lambda ids: db_manager.table(TABLE).select("id, config").in_("id", ids))
    return {str(row["id"]): row.get("config") or {} for row in rows}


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
