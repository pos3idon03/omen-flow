"""Data access layer for routing log persistence."""

from typing import Any

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "routing_logs"


async def create_log(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def list_logs(limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return result.data


async def count_logs() -> int:
    result = (
        db_manager.table(TABLE)
        .select("id", count="exact")
        .execute()
    )
    return result.count or 0
