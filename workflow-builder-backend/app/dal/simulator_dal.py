"""Data access for simulator test suites and runs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.dal.database import db_manager

SUITES_TABLE = "simulator_test_suites"
RUNS_TABLE = "simulator_runs"

MAX_SCENARIOS_PER_SUITE = 50
MAX_SUITES_PER_ENTITY = 20


# ---------------------------------------------------------------------------
# Test Suites
# ---------------------------------------------------------------------------


async def create_suite(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(SUITES_TABLE).insert(data).execute()
    return result.data[0]


async def get_suite(suite_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(SUITES_TABLE)
        .select("*")
        .eq("id", suite_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_suites(
    entity_type: str | None = None,
    entity_id: str | None = None,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    q = db_manager.table(SUITES_TABLE).select("*")
    if entity_type:
        q = q.eq("entity_type", entity_type)
    if entity_id:
        q = q.eq("entity_id", entity_id)
    end = offset + max(limit, 1) - 1
    result = q.order("created_at", desc=True).range(offset, end).execute()
    return list(result.data or [])


async def update_suite(suite_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = (
        db_manager.table(SUITES_TABLE)
        .update(data)
        .eq("id", suite_id)
        .execute()
    )
    return result.data[0] if result.data else None


async def delete_suite(suite_id: str) -> bool:
    result = (
        db_manager.table(SUITES_TABLE)
        .delete()
        .eq("id", suite_id)
        .select("id")
        .execute()
    )
    return bool(result.data)


async def count_suites(entity_id: str) -> int:
    rows = (
        db_manager.table(SUITES_TABLE)
        .select("id", count="exact")
        .eq("entity_id", entity_id)
        .execute()
    )
    return rows.count or 0


# ---------------------------------------------------------------------------
# Simulator Runs
# ---------------------------------------------------------------------------


async def create_run(data: dict[str, Any]) -> dict[str, Any]:
    result = db_manager.table(RUNS_TABLE).insert(data).execute()
    return result.data[0]


async def get_run(run_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RUNS_TABLE)
        .select("*")
        .eq("id", run_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def list_runs(
    entity_id: str | None = None,
    suite_id: str | None = None,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    q = db_manager.table(RUNS_TABLE).select("*")
    if entity_id:
        q = q.eq("entity_id", entity_id)
    if suite_id:
        q = q.eq("suite_id", suite_id)
    end = offset + max(limit, 1) - 1
    result = q.order("created_at", desc=True).range(offset, end).execute()
    return list(result.data or [])


async def update_run(run_id: str, data: dict[str, Any]) -> dict[str, Any]:
    result = (
        db_manager.table(RUNS_TABLE)
        .update(data)
        .eq("id", run_id)
        .execute()
    )
    return result.data[0] if result.data else {}


async def get_latest_run(entity_id: str) -> dict[str, Any] | None:
    result = (
        db_manager.table(RUNS_TABLE)
        .select("*")
        .eq("entity_id", entity_id)
        .eq("status", "completed")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


async def set_baseline(run_id: str, entity_id: str) -> bool:
    db_manager.table(RUNS_TABLE).update({"is_baseline": False}).eq(
        "entity_id", entity_id,
    ).execute()
    result = (
        db_manager.table(RUNS_TABLE)
        .update({"is_baseline": True})
        .eq("id", run_id)
        .eq("entity_id", entity_id)
        .execute()
    )
    return bool(result.data)
