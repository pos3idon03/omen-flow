"""Data access layer for tool persistence."""

import json
from typing import Any, Optional

from cryptography.fernet import InvalidToken

from app.dal.database import db_manager
from app.models.enums import AuthMethod, TransportType
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "tools"

_SECRET_DICTS = ("env", "headers")  # a JSON object of texts, encrypted as a whole
_SECRET_TEXTS = ("oauth_client_secret", "oauth_client")  # the client of an OAuth tool, the second as JSON
_TRANSPORTS = frozenset(kind.value for kind in TransportType)


def _encrypt_secrets(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with api_key, env, headers and the OAuth client encrypted (those that are present and not empty)."""
    secure = dict(data)
    for field in ("api_key", *_SECRET_TEXTS):
        if secure.get(field):
            secure[field] = encrypt_value(secure[field])
    for field in _SECRET_DICTS:
        if field in secure:
            secure[field] = encrypt_value(json.dumps(secure[field])) if secure[field] else ""
    return secure


def _read_dict(row: dict[str, Any], field: str) -> dict[str, str] | None:
    """None for what cannot be decrypted. The log says only which field of which tool it is."""
    if not row.get(field):
        return {}
    try:
        value = json.loads(decrypt_value(row[field]))
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    logger.warning("Cannot decrypt a field of a tool: tool=%s field=%s", row.get("id"), field)
    return None


def _read_text(row: dict[str, Any], field: str) -> str:
    """Empty for what cannot be decrypted: the builder enters the secret again, or the client is registered again."""
    try:
        return decrypt_value(row.get(field) or "")
    except Exception:
        logger.warning("Cannot decrypt a field of a tool: tool=%s field=%s", row.get("id"), field)
        return ""


def _readable(row: dict[str, Any]) -> dict[str, Any]:
    """A row as the app uses it: secrets decrypted, and a transport that exists (rows once said 'grpc' and used http).

    ``unreadable`` names the fields that hold values which cannot be decrypted. They are empty here.
    """
    values = {field: _read_dict(row, field) for field in _SECRET_DICTS}
    return {
        **_decrypt_api_key(row),
        **{field: _read_text(row, field) for field in _SECRET_TEXTS},
        **{field: value or {} for field, value in values.items()},
        "unreadable": [field for field, value in values.items() if value is None],
        "args": row.get("args") or [],
        "transport": row.get("transport") if row.get("transport") in _TRANSPORTS else TransportType.HTTP.value,
    }


def _decrypt_api_key(row: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with api_key decrypted.

    Falls back to the raw value for legacy plain-text keys that
    have not been migrated yet.
    """
    if row.get("api_key"):
        try:
            return {**row, "api_key": decrypt_value(row["api_key"])}
        except (InvalidToken, Exception):
            return row
    return row


async def create_tool(data: dict[str, Any]) -> dict[str, Any]:
    secure_data = _encrypt_secrets(data)
    result = db_manager.table(TABLE).insert(secure_data).execute()
    return _readable(result.data[0])


async def get_tool(tool_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", tool_id)
        .execute()
    )
    return _readable(result.data[0]) if result.data else None


async def list_tools() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("name", desc=False)
        .execute()
    )
    return [_readable(r) for r in result.data]


async def connected_apps() -> list[dict[str, Any]]:
    """The tools of the apps that are on, by name."""
    rows = db_manager.table(TABLE).select("*").eq("auth_method", AuthMethod.COMPOSIO.value).order("name").execute().data
    return [_readable(row) for row in rows]


async def update_tool(
    tool_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    secure_data = _encrypt_secrets(data)
    result = (
        db_manager.table(TABLE)
        .update(secure_data)
        .eq("id", tool_id)
        .execute()
    )
    return _readable(result.data[0]) if result.data else None


async def delete_tool(tool_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", tool_id)
        .execute()
    )
    return len(result.data) > 0


async def delete_app(tool_id: str, auth_config_id: str) -> None:
    """The tool of a connected app, only with these sign-in settings: not one that somebody else has just turned on."""
    db_manager.table(TABLE).delete().eq("id", tool_id).eq("composio_auth_config_id", auth_config_id).execute()


async def find_by_source_tool(source_tool: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("source_tool", source_tool)
        .limit(1)
        .execute()
    )
    return _readable(result.data[0]) if result.data else None


async def get_tools_by_ids(tool_ids: list[str]) -> list[dict[str, Any]]:
    if not tool_ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("id", tool_ids)
        .execute()
    )
    return [_readable(r) for r in result.data]
