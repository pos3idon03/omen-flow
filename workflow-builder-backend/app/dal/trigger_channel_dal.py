"""Data access layer for trigger channel persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "trigger_channels"


async def create_channel(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_channel(channel_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", channel_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_channels() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


async def list_active_channels() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("is_active", True)
        .execute()
    )
    return result.data


async def get_by_event_key(
    channel_type: str, event_key: str,
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("channel_type", channel_type)
        .eq("event_key", event_key)
        .eq("is_active", True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def update_channel(
    channel_id: str, data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", channel_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_channel(channel_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", channel_id)
        .execute()
    )
    return len(result.data) > 0


async def list_by_user(user_id: str) -> list[dict[str, Any]]:
    """Return all channels owned by a specific user."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


async def get_by_user_and_type(
    user_id: str, channel_type: str,
) -> Optional[dict[str, Any]]:
    """Return the channel for a specific user and channel type."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("user_id", user_id)
        .eq("channel_type", channel_type)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_expiring(before_iso: str) -> list[dict[str, Any]]:
    """Return active channels whose watch expires before the given ISO timestamp."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("is_active", True)
        .lt("watch_expiration", before_iso)
        .execute()
    )
    return result.data
