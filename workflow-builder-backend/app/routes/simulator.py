"""Simulator V2 API routes.

Provides endpoints for managing test suites, running simulations,
static analysis, and health scores.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.dal import simulator_dal as dal
from app.dtos.simulator_dto import (
    CreateSuiteDTO,
    RunSuiteDTO,
    UpdateSuiteDTO,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.simulator.phoenix_evaluator import (
    export_run_to_phoenix,
    get_health_score_from_phoenix,
)
from app.features.simulator.static_analyzer import analyze_agent, analyze_workflow
from app.features.simulator.suite_runner import run_suite_stream
from app.features.workflow.agent_tester import sse_with_keepalive
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/simulator", tags=["simulator"])
_builder = [Depends(require_builder_dep)]


# ---------------------------------------------------------------------------
# Test Suites CRUD
# ---------------------------------------------------------------------------


@router.post("/suites", status_code=201, dependencies=_builder)
async def create_suite(body: CreateSuiteDTO) -> dict[str, Any]:
    """Create a new test suite for a workflow or agent."""
    count = await dal.count_suites(body.entity_id)
    if count >= dal.MAX_SUITES_PER_ENTITY:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {dal.MAX_SUITES_PER_ENTITY} suites per entity reached.",
        )

    if len(body.scenarios) > dal.MAX_SCENARIOS_PER_SUITE:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {dal.MAX_SCENARIOS_PER_SUITE} scenarios per suite.",
        )

    data = {
        "entity_type": body.entity_type,
        "entity_id": body.entity_id,
        "name": body.name,
        "description": body.description,
        "scenarios": [s.model_dump() for s in body.scenarios],
        "evaluators": [e.model_dump(exclude_none=True) for e in body.evaluators],
        "settings": body.settings.model_dump(),
    }
    suite = await dal.create_suite(data)
    return suite


@router.get("/suites")
async def list_suites(
    entity_type: str | None = Query(None),
    entity_id: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    """List test suites, optionally filtered by entity."""
    return await dal.list_suites(
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
        offset=offset,
    )


@router.get("/suites/{suite_id}")
async def get_suite(suite_id: str) -> dict[str, Any]:
    """Get a specific test suite."""
    suite = await dal.get_suite(suite_id)
    if not suite:
        raise HTTPException(status_code=404, detail="Suite not found")
    return suite


@router.put("/suites/{suite_id}", dependencies=_builder)
async def update_suite(suite_id: str, body: UpdateSuiteDTO) -> dict[str, Any]:
    """Update a test suite."""
    existing = await dal.get_suite(suite_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Suite not found")

    update_data: dict[str, Any] = {}
    if body.name is not None:
        update_data["name"] = body.name
    if body.description is not None:
        update_data["description"] = body.description
    if body.scenarios is not None:
        if len(body.scenarios) > dal.MAX_SCENARIOS_PER_SUITE:
            raise HTTPException(
                status_code=400,
                detail=f"Maximum {dal.MAX_SCENARIOS_PER_SUITE} scenarios per suite.",
            )
        update_data["scenarios"] = [s.model_dump() for s in body.scenarios]
    if body.evaluators is not None:
        update_data["evaluators"] = [e.model_dump(exclude_none=True) for e in body.evaluators]
    if body.settings is not None:
        update_data["settings"] = body.settings.model_dump()

    if not update_data:
        return existing

    result = await dal.update_suite(suite_id, update_data)
    if not result:
        raise HTTPException(status_code=500, detail="Update failed")
    return result


@router.delete("/suites/{suite_id}", status_code=204, dependencies=_builder)
async def delete_suite(suite_id: str) -> None:
    """Delete a test suite."""
    deleted = await dal.delete_suite(suite_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Suite not found")


# ---------------------------------------------------------------------------
# Run Execution
# ---------------------------------------------------------------------------


@router.post("/suites/{suite_id}/run")
async def run_suite(
    suite_id: str, body: RunSuiteDTO | None = None, ctx: AuthContext = Depends(require_builder_dep),
) -> StreamingResponse:
    """Execute a test suite and stream progress via SSE."""
    suite = await dal.get_suite(suite_id)
    if not suite:
        raise HTTPException(status_code=404, detail="Suite not found")

    run_label = body.run_label if body else None

    return StreamingResponse(
        sse_with_keepalive(run_suite_stream(suite_id, run_label, ctx.user_id)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


@router.get("/runs")
async def list_runs(
    entity_id: str | None = Query(None),
    suite_id: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    """List simulator runs, filtered by entity or suite."""
    return await dal.list_runs(
        entity_id=entity_id,
        suite_id=suite_id,
        limit=limit,
        offset=offset,
    )


@router.get("/runs/{run_id}")
async def get_run(run_id: str) -> dict[str, Any]:
    """Get a specific run with full trace data."""
    run = await dal.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post("/runs/{run_id}/baseline", dependencies=_builder)
async def set_baseline(run_id: str) -> dict[str, Any]:
    """Mark a run as the baseline for its entity."""
    run = await dal.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    success = await dal.set_baseline(run_id, run["entity_id"])
    if not success:
        raise HTTPException(status_code=500, detail="Failed to set baseline")
    return {"status": "ok", "run_id": run_id, "is_baseline": True}


@router.post("/runs/{run_id}/export-phoenix", dependencies=_builder)
async def export_to_phoenix(run_id: str) -> dict[str, Any]:
    """Export a run's trace data to Phoenix for deep analysis."""
    run = await dal.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    entity_name = run.get("entity_id", "unknown")[:20]
    project = await export_run_to_phoenix(
        run, entity_name=entity_name, entity_id=run["entity_id"],
    )

    if project:
        return {"status": "exported", "phoenix_project": project}
    return {"status": "skipped", "message": "Phoenix is disabled or export failed"}


# ---------------------------------------------------------------------------
# Static Analysis
# ---------------------------------------------------------------------------


@router.post("/analyze/{entity_type}/{entity_id}", dependencies=_builder)
async def run_static_analysis(entity_type: str, entity_id: str) -> dict[str, Any]:
    """Run static analysis on a workflow or agent."""
    if entity_type not in ("workflow", "agent"):
        raise HTTPException(status_code=400, detail="entity_type must be 'workflow' or 'agent'")

    try:
        if entity_type == "workflow":
            from app.features.workflow.workflow_manager import get_manifest
            manifest = await get_manifest(entity_id)
            result = await analyze_workflow(manifest)
        else:
            from app.dal import agent_dal
            agent_row = await agent_dal.get_agent(entity_id)
            if not agent_row:
                raise HTTPException(status_code=404, detail="Agent not found")
            agent_config = agent_row.get("config", {}) or {}
            agent_config["name"] = agent_row.get("name", "")
            result = await analyze_agent(agent_config)

        return result.to_dict()
    except HTTPException:
        raise
    except WorkflowBuilderError as exc:
        raise Refusal(exc)
    except Exception as exc:
        logger.error("Static analysis failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=text_for_people(exc))


# ---------------------------------------------------------------------------
# Health Score
# ---------------------------------------------------------------------------


@router.get("/health/{entity_type}/{entity_id}")
async def get_health_score(entity_type: str, entity_id: str) -> dict[str, Any]:
    """Get the latest health score for an entity."""
    if entity_type not in ("workflow", "agent"):
        raise HTTPException(status_code=400, detail="entity_type must be 'workflow' or 'agent'")

    latest_run = await dal.get_latest_run(entity_id)

    response: dict[str, Any] = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "health_score": None,
        "last_run": None,
        "phoenix": None,
    }

    if latest_run:
        response["health_score"] = latest_run.get("health_score")
        response["last_run"] = {
            "id": latest_run["id"],
            "overall_score": latest_run.get("overall_score"),
            "passed": latest_run.get("passed"),
            "failed": latest_run.get("failed"),
            "total_scenarios": latest_run.get("total_scenarios"),
            "completed_at": latest_run.get("completed_at"),
        }

    entity_name = entity_id[:20]
    if entity_type == "workflow":
        try:
            from app.features.workflow.workflow_manager import get_manifest
            manifest = await get_manifest(entity_id)
            entity_name = manifest.get("name", entity_id[:20])
        except Exception:
            pass
    else:
        try:
            from app.dal import agent_dal
            agent_row = await agent_dal.get_agent(entity_id)
            if agent_row:
                entity_name = agent_row.get("name", entity_id[:20])
        except Exception:
            pass

    phoenix_data = await get_health_score_from_phoenix(entity_name, entity_id)
    response["phoenix"] = phoenix_data

    return response
