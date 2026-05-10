"""Data access layer for tool persistence."""

from typing import Any, Optional

from cryptography.fernet import InvalidToken

from app.dal.database import db_manager
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "tools"


def _encrypt_api_key(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with api_key encrypted (if present and non-empty)."""
    if "api_key" in data and data["api_key"]:
        return {**data, "api_key": encrypt_value(data["api_key"])}
    return data


def _decrypt_api_key(
    row: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return a copy with api_key decrypted.

    Falls back to the raw value for legacy plain-text keys that
    have not been migrated yet.
    """
    if row and row.get("api_key"):
        try:
            return {**row, "api_key": decrypt_value(row["api_key"])}
        except (InvalidToken, Exception):
            return row
    return row


async def create_tool(data: dict[str, Any]) -> dict[str, Any]:
    secure_data = _encrypt_api_key(data)
    result = db_manager.table(TABLE).insert(secure_data).execute()
    return _decrypt_api_key(result.data[0])


async def get_tool(tool_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", tool_id)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def list_tools() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("name", desc=False)
        .execute()
    )
    return [_decrypt_api_key(r) for r in result.data]


async def update_tool(
    tool_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    secure_data = _encrypt_api_key(data)
    result = (
        db_manager.table(TABLE)
        .update(secure_data)
        .eq("id", tool_id)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def delete_tool(tool_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", tool_id)
        .execute()
    )
    return len(result.data) > 0


async def find_by_source_tool(source_tool: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("source_tool", source_tool)
        .limit(1)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def delete_duplicates_by_name(
    name_pattern: str,
    keep_source_tool: str,
) -> int:
    """Delete tool rows matching *name_pattern* (case-insensitive ILIKE)
    whose ``source_tool`` is NOT *keep_source_tool*.

    Returns the number of deleted rows.
    """
    result = (
        db_manager.table(TABLE)
        .delete()
        .ilike("name", name_pattern)
        .neq("source_tool", keep_source_tool)
        .execute()
    )
    return len(result.data)


async def get_tools_by_ids(tool_ids: list[str]) -> list[dict[str, Any]]:
    if not tool_ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("id", tool_ids)
        .execute()
    )
    return [_decrypt_api_key(r) for r in result.data]
