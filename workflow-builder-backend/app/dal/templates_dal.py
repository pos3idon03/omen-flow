"""Data access layer for document templates."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "document_templates"


async def list_templates(category: Optional[str] = None) -> list[dict[str, Any]]:
    """Return all templates, optionally filtered by category."""
    query = db_manager.table(TABLE).select("*").order("created_at", desc=True)
    if category:
        query = query.eq("category", category)
    result = query.execute()
    return result.data or []


async def get_template(template_id: str) -> Optional[dict[str, Any]]:
    """Return a single template by ID, or None."""
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", template_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_templates_by_ids(ids: list[str]) -> list[dict[str, Any]]:
    """Return templates matching any of the given IDs."""
    if not ids:
        return []
    result = (
        db_manager.table(TABLE)
        .select("*")
        .in_("id", ids)
        .execute()
    )
    return result.data or []


async def insert_template(data: dict[str, Any]) -> dict[str, Any]:
    """Insert a new template row and return it."""
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def update_template(template_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Update an existing template row and return it."""
    data["updated_at"] = "now()"
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", template_id)
        .execute()
    )
    return result.data[0]


async def delete_template(template_id: str) -> None:
    """Delete a template row by ID."""
    db_manager.table(TABLE).delete().eq("id", template_id).execute()
