"""Data access layer for per-user OAuth token persistence."""

from typing import Any, Optional

from cryptography.fernet import InvalidToken

from app.dal.database import db_manager
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "user_oauth_tokens"


def _encrypt_token(data: dict[str, Any]) -> dict[str, Any]:
    if "token_data" in data and data["token_data"]:
        return {**data, "token_data": encrypt_value(data["token_data"])}
    return data


def _decrypt_token(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row and row.get("token_data"):
        try:
            return {**row, "token_data": decrypt_value(row["token_data"])}
        except (InvalidToken, Exception):
            return row
    return row


async def get_user_token(user_id: str, source_tool: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("user_id", user_id)
        .eq("source_tool", source_tool)
        .execute()
    )
    return _decrypt_token(result.data[0]) if result.data else None


async def get_user_tokens(user_id: str) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("id, user_id, source_tool, created_at, updated_at")
        .eq("user_id", user_id)
        .execute()
    )
    return result.data


async def upsert_user_token(
    user_id: str,
    source_tool: str,
    token_data: str,
) -> dict[str, Any]:
    row = _encrypt_token({
        "user_id": user_id,
        "source_tool": source_tool,
        "token_data": token_data,
        "updated_at": "now()",
    })
    result = (
        db_manager.table(TABLE)
        .upsert(row, on_conflict="user_id,source_tool")
        .execute()
    )
    return _decrypt_token(result.data[0])


async def delete_user_token(user_id: str, source_tool: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("user_id", user_id)
        .eq("source_tool", source_tool)
        .execute()
    )
    return len(result.data) > 0
