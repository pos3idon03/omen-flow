"""Data access layer for per-user Nango connection ID persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "user_nango_connections"


async def get_connection(user_id: str, source_tool: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("user_id", user_id)
        .eq("source_tool", source_tool)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_user_connections(user_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("id, user_id, source_tool, integration_id, provider_config_key, connection_id, created_at, updated_at, last_token_refresh_at, last_token_refresh_error")
        .eq("user_id", user_id)
        .execute()
    )
    return result.data


async def upsert_connection(
    user_id: str,
    source_tool: str,
    integration_id: str,
    provider_config_key: str,
    connection_id: str,
) -> dict[str, Any]:
    row = {
        "user_id": user_id,
        "source_tool": source_tool,
        "integration_id": integration_id,
        "provider_config_key": provider_config_key,
        "connection_id": connection_id,
        "updated_at": "now()",
    }
    result = (
        db_manager.table(TABLE)
        .upsert(row, on_conflict="user_id,source_tool")
        .execute()
    )
    return result.data[0]


async def get_any_connection(source_tool: str) -> Optional[dict[str, Any]]:
    """Return the first available connection for a given source_tool (any user)."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("source_tool", source_tool)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_all_connections() -> list[dict[str, Any]]:
    """Return all stored Nango connections across all users."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .execute()
    )
    return result.data


async def update_connection_health(
    row_id: str,
    error: str | None = None,
) -> None:
    """Record the result of a proactive token refresh attempt."""
    update: dict[str, Any] = {"last_token_refresh_at": "now()"}
    if error:
        update["last_token_refresh_error"] = error
    else:
        update["last_token_refresh_error"] = None
    (
        db_manager.table(TABLE)
        .update(update)
        .eq("id", row_id)
        .execute()
    )


async def delete_connection(user_id: str, source_tool: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("user_id", user_id)
        .eq("source_tool", source_tool)
        .execute()
    )
    return len(result.data) > 0
