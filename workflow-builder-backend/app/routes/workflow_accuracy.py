"""Workflow accuracy simulator endpoints — golden scenarios & accuracy runs."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.dtos.workflow_accuracy_dto import (
    AccuracyBaselineResponse,
    AccuracyRunListItem,
    AccuracyRunResponse,
    CreateScenarioRequest,
    ScenarioResponse,
    StartAccuracyRunRequest,
    UpdateScenarioRequest,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.workflow_accuracy import scenario_manager
from app.features.workflow_accuracy.accuracy_runner import run_accuracy_stream
from app.dal import workflow_accuracy_dal as dal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Golden scenarios
# ---------------------------------------------------------------------------


@router.get("/{workflow_id}/scenarios", response_model=list[ScenarioResponse])
async def list_scenarios(
    workflow_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """List golden test scenarios for a workflow."""
    rows = await scenario_manager.list_scenarios(workflow_id)
    return rows


@router.post("/{workflow_id}/scenarios", response_model=ScenarioResponse, status_code=201)
async def add_scenario(
    workflow_id: str,
    body: CreateScenarioRequest,
    _: AuthContext = Depends(get_auth_context),
):
    """Add a golden test scenario with expected output."""
    try:
        row = await scenario_manager.add_scenario(
            workflow_id,
            body.input_message,
            body.expected_output,
            tags=body.tags,
            input_attachments=body.input_attachments,
            expected_output_attachments=body.expected_output_attachments,
        )
        return row
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{workflow_id}/scenarios/{scenario_id}", response_model=ScenarioResponse)
async def update_scenario(
    workflow_id: str,
    scenario_id: str,
    body: UpdateScenarioRequest,
    _: AuthContext = Depends(get_auth_context),
):
    """Update a golden test scenario."""
    data = body.model_dump(exclude_none=True)
    row = await scenario_manager.update_scenario(scenario_id, data)
    if row is None:
        raise HTTPException(status_code=404, detail="Scenario not found")
    return row


@router.delete("/{workflow_id}/scenarios/{scenario_id}", status_code=204)
async def delete_scenario(
    workflow_id: str,
    scenario_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """Delete a golden test scenario."""
    deleted = await scenario_manager.delete_scenario(scenario_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Scenario not found")


# ---------------------------------------------------------------------------
# Accuracy runs
# ---------------------------------------------------------------------------


@router.post("/{workflow_id}/accuracy/run")
async def start_accuracy_run(
    workflow_id: str,
    body: StartAccuracyRunRequest | None = None,
    _: AuthContext = Depends(get_auth_context),
):
    """Stream accuracy simulation results for golden scenarios."""
    run_label = body.run_label if body else None
    scenario_ids = body.scenario_ids if body else None

    stream = run_accuracy_stream(
        workflow_id,
        run_label=run_label,
        scenario_ids=scenario_ids,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/{workflow_id}/accuracy/runs", response_model=list[AccuracyRunListItem])
async def list_accuracy_runs(
    workflow_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """List past accuracy test runs for a workflow."""
    return await dal.list_runs(workflow_id)


@router.get("/{workflow_id}/accuracy/runs/{run_id}", response_model=AccuracyRunResponse)
async def get_accuracy_run(
    workflow_id: str,
    run_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """Return a single accuracy run with detailed results."""
    row = await dal.get_run(run_id)
    if not row or str(row.get("workflow_id")) != workflow_id:
        raise HTTPException(status_code=404, detail="Accuracy run not found")
    return row


@router.post(
    "/{workflow_id}/accuracy/runs/{run_id}/baseline",
    response_model=AccuracyBaselineResponse,
    status_code=200,
)
async def set_baseline(
    workflow_id: str,
    run_id: str,
    _: AuthContext = Depends(get_auth_context),
):
    """Mark an accuracy run as the comparison baseline."""
    ok = await dal.set_baseline(run_id, workflow_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Run not found")
    return AccuracyBaselineResponse(status="ok", baseline_run_id=run_id)
