"""Business logic for job position management."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.dal import job_position_dal, department_dal, workflow_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class JobPositionNotFoundError(WorkflowBuilderError):
    def __init__(self, position_id: str):
        super().__init__(f"Job position '{position_id}' not found", status_code=404)


# ── CRUD ──────────────────────────────────────────────────────────────


async def create_job_position(
    name: str,
    description: str = "",
    department_id: str | None = None,
    icon: str = "Briefcase",
    icon_color: str = "bg-slate-500",
) -> dict[str, Any]:
    data = {
        "id": str(uuid.uuid4()),
        "name": name,
        "description": description,
        "department_id": department_id,
        "icon": icon,
        "icon_color": icon_color,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return await job_position_dal.create_job_position(data)


async def get_job_position(position_id: str) -> dict[str, Any]:
    row = await job_position_dal.get_job_position(position_id)
    if not row:
        raise JobPositionNotFoundError(position_id)
    return row


async def list_job_positions(
    department_id: str | None = None,
) -> list[dict[str, Any]]:
    return await job_position_dal.list_job_positions(department_id=department_id)


async def update_job_position(
    position_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    row = await job_position_dal.update_job_position(position_id, updates)
    if not row:
        raise JobPositionNotFoundError(position_id)
    return row


async def delete_job_position(position_id: str) -> None:
    deleted = await job_position_dal.delete_job_position(position_id)
    if not deleted:
        raise JobPositionNotFoundError(position_id)


# ── Allocation ────────────────────────────────────────────────────────


async def set_workflows(
    position_id: str,
    workflow_ids: list[str],
) -> list[dict[str, Any]]:
    """Replace workflow allocations and return summaries."""
    await get_job_position(position_id)
    await job_position_dal.set_workflows(position_id, workflow_ids)
    return await _fetch_workflow_summaries(workflow_ids)


async def set_agents(
    position_id: str,
    agent_ids: list[str],
) -> list[dict[str, Any]]:
    """Replace agent allocations and return summaries."""
    await get_job_position(position_id)
    await job_position_dal.set_agents(position_id, agent_ids)
    return await _fetch_agent_summaries(agent_ids)


# ── Enrichment ────────────────────────────────────────────────────────


async def get_job_position_enriched(position_id: str) -> dict[str, Any]:
    """Return a single job position with related department, workflows, agents."""
    row = await get_job_position(position_id)
    return await _enrich_single(row)


async def list_job_positions_enriched(
    department_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return all positions enriched with relations."""
    positions = await list_job_positions(department_id=department_id)
    if not positions:
        return []

    pids = [p["id"] for p in positions]
    wf_map = await job_position_dal.get_workflow_ids_for_positions(pids)
    ag_map = await job_position_dal.get_agent_ids_for_positions(pids)

    dept_ids = list({p["department_id"] for p in positions if p.get("department_id")})
    dept_names = await _fetch_department_names(dept_ids)

    all_wf_ids = list({wid for ids in wf_map.values() for wid in ids})
    wf_summaries = await _fetch_workflow_summaries(all_wf_ids)
    wf_by_id = {w["id"]: w for w in wf_summaries}

    all_ag_ids = list({aid for ids in ag_map.values() for aid in ids})
    ag_summaries = await _fetch_agent_summaries(all_ag_ids)
    ag_by_id = {a["id"]: a for a in ag_summaries}

    enriched = []
    for p in positions:
        pid = p["id"]
        p["department_name"] = dept_names.get(p.get("department_id", ""))
        p["workflows"] = [wf_by_id[wid] for wid in wf_map.get(pid, []) if wid in wf_by_id]
        p["agents"] = [ag_by_id[aid] for aid in ag_map.get(pid, []) if aid in ag_by_id]
        enriched.append(p)

    return enriched


async def _enrich_single(row: dict[str, Any]) -> dict[str, Any]:
    pid = row["id"]
    dept_name = None
    if row.get("department_id"):
        dept = await department_dal.get_department(row["department_id"])
        dept_name = dept["name"] if dept else None

    wf_ids = await job_position_dal.get_workflow_ids(pid)
    ag_ids = await job_position_dal.get_agent_ids(pid)

    row["department_name"] = dept_name
    row["workflows"] = await _fetch_workflow_summaries(wf_ids)
    row["agents"] = await _fetch_agent_summaries(ag_ids)
    return row


# ── Internal helpers ──────────────────────────────────────────────────


async def _fetch_department_names(dept_ids: list[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    for did in dept_ids:
        dept = await department_dal.get_department(did)
        if dept:
            names[did] = dept["name"]
    return names


async def _fetch_workflow_summaries(wf_ids: list[str]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for wid in wf_ids:
        wf = await workflow_dal.get_workflow(wid)
        if wf:
            summaries.append({
                "id": str(wf["id"]),
                "name": wf.get("name", ""),
                "description": wf.get("description", ""),
            })
    return summaries


async def _fetch_agent_summaries(ag_ids: list[str]) -> list[dict[str, Any]]:
    from app.dal.database import db_manager

    if not ag_ids:
        return []
    result = (
        db_manager.table("standalone_agents")
        .select("id, name, description")
        .in_("id", ag_ids)
        .execute()
    )
    return [
        {"id": str(r["id"]), "name": r.get("name", ""), "description": r.get("description", "")}
        for r in result.data
    ]
