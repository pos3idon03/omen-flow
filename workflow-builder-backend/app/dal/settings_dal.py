"""Data access layer for system-wide settings persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "system_settings"


async def get_settings() -> Optional[dict[str, Any]]:
    """Return the single system_settings row, or None if not yet created."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def upsert_settings(data: dict[str, Any]) -> dict[str, Any]:
    """Create or update the single system_settings row.

    If a row already exists its id is reused; otherwise a new row is inserted.
    The ``updated_at`` timestamp is refreshed automatically. None is written only over a value: the page
    sends all models, and a database made from ``schema_backend.sql`` alone lacks the columns of some.
    """
    existing = await get_settings()

    data = {k: v for k, v in data.items() if v is not None or (existing or {}).get(k) is not None}
    data["updated_at"] = "now()"

    if existing:
        result = (
            db_manager.table(TABLE)
            .update(data)
            .eq("id", existing["id"])
            .execute()
        )
    else:
        result = db_manager.table(TABLE).insert(data).execute()

    return result.data[0]
