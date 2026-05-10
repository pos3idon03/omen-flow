"""Data access for workflow golden scenarios and accuracy evaluation runs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.dal.database import db_manager

SCENARIOS_TABLE = "workflow_golden_scenarios"
RUNS_TABLE = "workflow_accuracy_runs"

MAX_SCENARIOS_PER_WORKFLOW = 50


# ---------------------------------------------------------------------------
# Golden scenarios
# ---------------------------------------------------------------------------


async def create_scenario(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(SCENARIOS_TABLE).insert(data).execute()
    return result.data[0]


async def list_scenarios(
    workflow_id: str,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    q = (
        db_manager.table(SCENARIOS_TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
    )
    if status is not None:
        q = q.eq("status", status)
    result = q.order("created_at", desc=False).execute()
    return list(result.data or [])


async def count_scenarios(workflow_id: str) -> int:
    rows = (
        db_manager.table(SCENARIOS_TABLE)
        .select("id", count="exact")
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return rows.count or 0


async def get_scenario(scenario_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(SCENARIOS_TABLE)
        .select("*")
        .eq("id", scenario_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def update_scenario(
    scenario_id: str,
    data: dict[str, Any],
) -> dict[str, Any] | None:
    result = (
        db_manager.table(SCENARIOS_TABLE)
        .update(data)
        .eq("id", scenario_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_scenario(scenario_id: str) -> bool:
    result = (
        db_manager.table(SCENARIOS_TABLE)
        .delete()
        .eq("id", scenario_id)
        .select("id")
        .execute()
    )
    return bool(result.data)


# ---------------------------------------------------------------------------
# Accuracy runs
# ---------------------------------------------------------------------------


async def create_run(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(RUNS_TABLE).insert(data).execute()
    return result.data[0]


async def update_run(
    run_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    result = (
        db_manager.table(RUNS_TABLE)
        .update(data)
        .eq("id", run_id)
        .execute()
    )
    return result.data[0] if result.data else {}


async def get_run(run_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RUNS_TABLE)
        .select("*")
        .eq("id", run_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def get_latest_run(workflow_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RUNS_TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_runs(
    workflow_id: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    end = offset + max(limit, 1) - 1
    result = (
        db_manager.table(RUNS_TABLE)
        .select("*")
        .eq("workflow_id", workflow_id)
        .order("created_at", desc=True)
        .range(offset, end)
        .execute()
    )
    return list(result.data or [])


async def set_baseline(run_id: str, workflow_id: str) -> bool:
    db_manager.table(RUNS_TABLE).update({"is_baseline": False}).eq(
        "workflow_id", workflow_id,
    ).execute()
    result = (
        db_manager.table(RUNS_TABLE)
        .update({"is_baseline": True})
        .eq("id", run_id)
        .eq("workflow_id", workflow_id)
        .execute()
    )
    return bool(result.data)
