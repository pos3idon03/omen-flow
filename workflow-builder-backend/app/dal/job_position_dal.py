"""Data access layer for job position persistence."""

from typing import Any, Optional

from app.dal.database import db_manager
from app.dal.many_rows import all_pages, in_parts
from app.utils.logger import get_logger

logger = get_logger(__name__)

TABLE = "job_positions"
WORKFLOWS_TABLE = "job_position_workflows"
AGENTS_TABLE = "job_position_agents"


# ── CRUD ──────────────────────────────────────────────────────────────


async def create_job_position(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(TABLE).insert(data).execute()
    return result.data[0]


async def get_job_position(position_id: str) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .select("*")
        .eq("id", position_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_job_positions(
    department_id: str | None = None,
) -> list[dict[str, Any]]:
    query = db_manager.table(TABLE).select("*")
    if department_id:
        query = query.eq("department_id", department_id)
    result = query.order("name", desc=False).execute()
    return result.data


async def update_job_position(
    position_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    result = (
        db_manager.table(TABLE)
        .update(data)
        .eq("id", position_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_job_position(position_id: str) -> bool:
    result = (
        db_manager.table(TABLE)
        .delete()
        .eq("id", position_id)
        .execute()
    )
    return len(result.data) > 0


def _by_position(table: str, column: str, position_ids: list[str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {pid: [] for pid in position_ids}
    for ids in in_parts(position_ids):
        for row in all_pages(lambda: (
            db_manager.table(table).select(f"job_position_id, {column}").in_("job_position_id", ids)
            .order("job_position_id").order(column)
        )):
            grouped[row["job_position_id"]].append(row[column])
    return grouped


# ── Workflow allocation ───────────────────────────────────────────────


async def set_workflows(
    position_id: str,
    workflow_ids: list[str],
) -> None:
    """Replace all workflow allocations for a position."""
    db_manager.table(WORKFLOWS_TABLE).delete().eq(
        "job_position_id", position_id
    ).execute()

    if workflow_ids:
        rows = [
            {"job_position_id": position_id, "workflow_id": wid}
            for wid in workflow_ids
        ]
        db_manager.table(WORKFLOWS_TABLE).insert(rows).execute()


async def get_workflow_ids(position_id: str) -> list[str]:
    rows = all_pages(lambda: (
        db_manager.table(WORKFLOWS_TABLE).select("workflow_id").eq("job_position_id", position_id).order("workflow_id")
    ))
    return [r["workflow_id"] for r in rows]


async def get_workflow_ids_for_positions(
    position_ids: list[str],
) -> dict[str, list[str]]:
    """Return workflow IDs grouped by position ID."""
    return _by_position(WORKFLOWS_TABLE, "workflow_id", position_ids)


# ── Agent allocation ──────────────────────────────────────────────────


async def set_agents(
    position_id: str,
    agent_ids: list[str],
) -> None:
    """Replace all agent allocations for a position."""
    db_manager.table(AGENTS_TABLE).delete().eq(
        "job_position_id", position_id
    ).execute()

    if agent_ids:
        rows = [
            {"job_position_id": position_id, "agent_id": aid}
            for aid in agent_ids
        ]
        db_manager.table(AGENTS_TABLE).insert(rows).execute()


async def get_agent_ids(position_id: str) -> list[str]:
    rows = all_pages(lambda: (
        db_manager.table(AGENTS_TABLE).select("agent_id").eq("job_position_id", position_id).order("agent_id")
    ))
    return [r["agent_id"] for r in rows]


async def get_agent_ids_for_positions(
    position_ids: list[str],
) -> dict[str, list[str]]:
    """Return agent IDs grouped by position ID."""
    return _by_position(AGENTS_TABLE, "agent_id", position_ids)
