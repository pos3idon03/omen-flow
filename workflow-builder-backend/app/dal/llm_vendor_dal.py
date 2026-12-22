"""Data access layer for LLM vendor pricing persistence."""

import asyncio
from typing import Any

from app.dal.database import db_manager

TABLE = "llm_vendors"


async def create_llm_vendor(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_llm_vendor(vendor_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", vendor_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_llm_vendor_by_name(vendor_name: str, model_name: str) -> dict[str, Any] | None:
    # Each model call asks for its price, so not in the event loop.
    result = await asyncio.to_thread(lambda: (
        db_manager.table(TABLE)
        .select("*")
        .ilike("vendor_name", vendor_name)
        .ilike("model_name", model_name)
        .limit(1)
        .execute()
    ))
    return result.data[0] if result.data else None


async def list_llm_vendors() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("vendor_name")
        .order("model_name")
        .execute()
    )
    return result.data


async def update_llm_vendor(vendor_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", vendor_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_llm_vendor(vendor_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", vendor_id)
        .execute()
    )
    return len(result.data) > 0
