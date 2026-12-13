"""Database-backed workflow observability endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.observability_dto import (
    AgentDetailResponse,
    AgentListResponse,
    AgentTraceListResponse,
    ForceStopResponse,
    LiveRunsResponse,
    TokenUsageOverTimeResponse,
    TraceListResponse,
    UsageByAgentResponse,
    UsageByModelResponse,
    UsageByWorkflowResponse,
    UsageOtherResponse,
    UsageSummaryResponse,
    WorkflowAvgDurationResponse,
    WorkflowDetailResponse,
    WorkflowListResponse,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.observability import activity_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/summary", response_model=UsageSummaryResponse)
async def get_observability_summary(
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return aggregate usage summary for the selected period."""
    try:
        return await activity_manager.get_usage_summary(
            start_date=start_date, end_date=end_date,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability summary: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability summary")


@router.get("/token-usage", response_model=TokenUsageOverTimeResponse)
async def get_observability_token_usage(
    start_date: str | None = None,
    end_date: str | None = None,
    granularity: str = "day",
):
    """Return token usage over time as a time series."""
    try:
        return await activity_manager.get_token_usage_over_time(
            start_date=start_date, end_date=end_date, granularity=granularity,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability token usage: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability token usage")


@router.get("/usage-by-model", response_model=UsageByModelResponse)
async def get_observability_usage_by_model(
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return token usage grouped by LLM model."""
    try:
        return await activity_manager.get_usage_by_model(
            start_date=start_date, end_date=end_date,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability usage by model: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability model usage")


@router.get("/usage-by-workflow", response_model=UsageByWorkflowResponse)
async def get_observability_usage_by_workflow(
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return token usage grouped by workflow."""
    try:
        return await activity_manager.get_usage_by_workflow(
            start_date=start_date, end_date=end_date,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability usage by workflow: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability workflow usage")


@router.get("/usage-by-agent", response_model=UsageByAgentResponse)
async def get_observability_usage_by_agent(
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return token usage grouped by agent node."""
    try:
        return await activity_manager.get_usage_by_agent(
            start_date=start_date, end_date=end_date,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability usage by agent: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability agent usage")


@router.get("/usage-other", response_model=UsageOtherResponse)
async def get_observability_usage_other(
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return token usage from non-workflow sources."""
    try:
        return await activity_manager.get_usage_other(
            start_date=start_date, end_date=end_date,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability other usage: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch observability other usage")


@router.get("/live-runs", response_model=LiveRunsResponse)
async def get_live_runs():
    """List currently active workflow runs."""
    try:
        return await activity_manager.get_live_runs()
    except Exception as exc:
        logger.error("Failed to fetch live runs: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch live runs")


@router.post(
    "/live-runs/{thread_id}/force-stop",
    response_model=ForceStopResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def force_stop_live_run(thread_id: str):
    """Force-stop a workflow run that appears stuck or interrupted."""
    try:
        return await activity_manager.force_stop_run(thread_id)
    except Exception as exc:
        logger.error("Failed to force-stop run %s: %s", thread_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to force-stop workflow run")


@router.get("/workflows", response_model=WorkflowListResponse)
async def get_observability_workflows(
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List workflows with aggregate run and cost metrics."""
    try:
        return await activity_manager.list_workflows(
            start_date=start_date, end_date=end_date,
            limit=limit, offset=offset,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability workflows: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch workflows")


@router.get("/workflows/{workflow_id}/avg-duration", response_model=WorkflowAvgDurationResponse)
async def get_workflow_avg_duration(
    workflow_id: str,
    days: int = 7,
):
    """Return the average execution duration for a workflow over the last N days."""
    try:
        return await activity_manager.get_avg_workflow_duration(
            workflow_id, days=days,
        )
    except Exception as exc:
        logger.error("Failed to fetch avg duration: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch avg duration")


@router.get("/workflows/{workflow_id}", response_model=WorkflowDetailResponse)
async def get_observability_workflow_detail(
    workflow_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return detailed metrics and evaluation scores for a workflow."""
    try:
        detail = await activity_manager.get_workflow_detail(
            workflow_id, start_date=start_date, end_date=end_date,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail="Workflow not found")
        return detail
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to fetch workflow detail: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch workflow detail")


@router.get("/workflows/{workflow_id}/traces", response_model=TraceListResponse)
async def get_observability_workflow_traces(
    workflow_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 10,
    offset: int = 0,
):
    """List execution traces for a workflow."""
    try:
        return await activity_manager.list_workflow_traces(
            workflow_id,
            start_date=start_date, end_date=end_date,
            limit=limit, offset=offset,
        )
    except Exception as exc:
        logger.error("Failed to fetch workflow traces: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch workflow traces")


@router.get("/agents", response_model=AgentListResponse)
async def get_observability_agents(
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List agents with aggregate run and cost metrics."""
    try:
        return await activity_manager.list_agents(
            start_date=start_date, end_date=end_date,
            limit=limit, offset=offset,
        )
    except Exception as exc:
        logger.error("Failed to fetch observability agents: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch agents")


@router.get("/agents/{agent_name}", response_model=AgentDetailResponse)
async def get_observability_agent_detail(
    agent_name: str,
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Return detailed metrics for a single agent."""
    try:
        detail = await activity_manager.get_agent_detail(
            agent_name, start_date=start_date, end_date=end_date,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return detail
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to fetch agent detail: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch agent detail")


@router.get("/agents/{agent_name}/traces", response_model=AgentTraceListResponse)
async def get_observability_agent_traces(
    agent_name: str,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 10,
    offset: int = 0,
):
    """List execution traces for an agent."""
    try:
        return await activity_manager.list_agent_traces(
            agent_name,
            start_date=start_date, end_date=end_date,
            limit=limit, offset=offset,
        )
    except Exception as exc:
        logger.error("Failed to fetch agent traces: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch agent traces")
