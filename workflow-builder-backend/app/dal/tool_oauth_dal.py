"""Data access for the OAuth connections of people to custom MCP tools: one row per tool and person, tokens encrypted."""

import json
import uuid
from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "tool_oauth_connections"


def is_account_id(value: str) -> bool:
    """Accounts in auth.users have one. The mock users and the dev user do not, and so have no connections."""
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


async def get_connection(tool_id: str, user_id: str) -> Optional[dict[str, Any]]:
    """The row with ``tokens`` decrypted. None without one, or when it cannot be read: then the person connects again."""
    if not (is_account_id(tool_id) and is_account_id(user_id)):
        return None
    result = db_manager.table(TABLE).select("*").eq("tool_id", tool_id).eq("user_id", user_id).execute()
    if not result.data:
        return None
    row = result.data[0]
    try:
        return {**row, "tokens": json.loads(decrypt_value(row["tokens"]))}
    except Exception:
        logger.warning("Cannot decrypt the tokens of a connection: tool=%s", tool_id)
        return None


async def save_connection(tool_id: str, user_id: str, tokens: dict[str, Any], expires_at: str | None) -> None:
    db_manager.table(TABLE).upsert({
        "tool_id": tool_id, "user_id": user_id, "tokens": encrypt_value(json.dumps(tokens)),
        "expires_at": expires_at, "updated_at": "now()",
    }, on_conflict="tool_id,user_id").execute()


async def list_for_user(user_id: str) -> list[dict[str, Any]]:
    """The tool ids and expiry of the connections of a person, without tokens."""
    if not is_account_id(user_id):
        return []
    return db_manager.table(TABLE).select("tool_id,expires_at").eq("user_id", user_id).execute().data


async def delete_connection(tool_id: str, user_id: str) -> None:
    if not (is_account_id(tool_id) and is_account_id(user_id)):
        return
    db_manager.table(TABLE).delete().eq("tool_id", tool_id).eq("user_id", user_id).execute()


async def delete_connections(tool_id: str) -> None:
    """Of everybody: the tool now leads elsewhere, or signs in another way."""
    if not is_account_id(tool_id):
        return
    db_manager.table(TABLE).delete().eq("tool_id", tool_id).execute()
