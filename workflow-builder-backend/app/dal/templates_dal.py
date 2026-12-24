"""Data access layer for document templates."""

from typing import Any, Optional

from app.dal import agent_dal, node_dal, workflow_dal
from app.dal.database import db_manager
from app.dal.many_rows import all_pages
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


async def list_for_planners() -> list[dict[str, Any]]:
    """What each template is for, the newest first, without its content or where its file is."""
    return all_pages(lambda: (
        db_manager.table(TABLE).select("id,name,category,description,tags,colors").order("created_at", desc=True).order("id")
    ))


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


async def names_of_users(template_id: str) -> dict[str, list[str]]:
    """The names of the agents and of the workflows with this template in a config."""
    def rows_with_it(table: str, column: str) -> list[dict[str, Any]]:
        return all_pages(lambda: (
            db_manager.table(table).select(column).contains("config", {"template_ids": [template_id]}).order(column).order("id")
        ))

    workflow_ids = list(dict.fromkeys(row["workflow_id"] for row in rows_with_it(node_dal.TABLE, "workflow_id")))
    return {
        "agents": [row["name"] for row in rows_with_it(agent_dal.TABLE, "name")],
        "workflows": [row["name"] for row in await workflow_dal.list_workflows_by_ids(workflow_ids)],
    }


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
