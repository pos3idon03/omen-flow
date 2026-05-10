"""Data access layer for prompt library persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "prompts"


async def create_prompt(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_prompt(prompt_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", prompt_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_prompts() -> list[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .order("name", desc=False)
        .execute()
    )
    return result.data


async def update_prompt(
    prompt_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", prompt_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_prompt(prompt_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", prompt_id)
        .execute()
    )
    return len(result.data) > 0


async def find_by_source(source: str) -> list[dict[str, Any]]:
    """List all prompts with a given source tag."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("source", source)
        .order("name", desc=False)
        .execute()
    )
    return result.data


async def find_by_name(name: str) -> Optional[dict[str, Any]]:
    """Look up a single prompt by its exact name."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("name", name)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None
