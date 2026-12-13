"""Data access layer for LLM configuration persistence."""

from typing import Any, Optional

from cryptography.fernet import InvalidToken

from app.dal.database import db_manager
from app.utils.encryption import decrypt_value, encrypt_value
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "llm_configs"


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
        except InvalidToken:
            logger.warning(
                "Failed to decrypt api_key for config %s — "
                "ENCRYPTION_KEY may have changed since the key was stored. "
                "Re-save the API key to fix this.",
                row.get("id", "?"),
            )
            return row
        except Exception as exc:
            logger.warning(
                "Unexpected error decrypting api_key for config %s: %s",
                row.get("id", "?"),
                exc,
            )
            return row
    return row


async def create_llm_config(data: dict[str, Any]) -> dict[str, Any]:
    secure_data = _encrypt_api_key(data)
    result = db_manager.table(TABLE).insert(secure_data).execute()
    return _decrypt_api_key(result.data[0])


async def get_llm_config(config_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", config_id)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def list_llm_configs() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("created_at", desc=True)
        .execute()
    )
    return [_decrypt_api_key(r) for r in result.data]


async def update_llm_config(
    config_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    secure_data = _encrypt_api_key(data)
    result = (
        db_manager.table(TABLE)
        .update(secure_data)
        .eq("id", config_id)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def get_llm_config_by_model(
    vendor_name: str,
    name: str,
) -> Optional[dict[str, Any]]:
    """Look up an LLM config by vendor and model name."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("vendor_name", vendor_name)
        .eq("name", name)
        .limit(1)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def list_llm_configs_by_model(vendor_name: str, name: str) -> list[dict[str, Any]]:
    """Every LLM config of one model. They can have different addresses and keys."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("vendor_name", vendor_name)
        .eq("name", name)
        .execute()
    )
    return [_decrypt_api_key(r) for r in result.data]


async def get_llm_config_by_name(
    name: str,
) -> Optional[dict[str, Any]]:
    """Look up an LLM config by model name only (ignoring vendor)."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("name", name)
        .limit(1)
        .execute()
    )
    return _decrypt_api_key(result.data[0]) if result.data else None


async def delete_llm_config(config_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", config_id)
        .execute()
    )
    return len(result.data) > 0
