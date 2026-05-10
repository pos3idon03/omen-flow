"""Office visualization endpoints: job position listing, agent listing, and real-time status stream."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.dal import node_dal, workflow_dal
from app.features.job_positions import job_position_manager
from app.utils.agent_status_bus import get_status_bus
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


class OfficeAgentResponse(BaseModel):
    node_id: str
    node_name: str
    node_type: str
    workflow_id: str
    workflow_name: str
    department_id: str
    description: str


class OfficeAgentsListResponse(BaseModel):
    agents: list[OfficeAgentResponse]
    total: int


class OfficeJobPositionResponse(BaseModel):
    id: str
    name: str
    description: str
    icon: str = "Briefcase"
    icon_color: str = "bg-slate-500"
    department_id: str | None = None
    department_name: str | None = None
    workflow_count: int = 0
    agent_count: int = 0


class OfficeJobPositionsListResponse(BaseModel):
    job_positions: list[OfficeJobPositionResponse]
    total: int


@router.get("/job-positions", response_model=OfficeJobPositionsListResponse)
async def list_office_job_positions():
    """Return all job positions with workflow/agent counts for the office visualization."""
    rows = await job_position_manager.list_job_positions_enriched()
    positions = [
        OfficeJobPositionResponse(
            id=str(r["id"]),
            name=r.get("name", ""),
            description=r.get("description", ""),
            icon=r.get("icon", "Briefcase"),
            icon_color=r.get("icon_color", "bg-slate-500"),
            department_id=r.get("department_id"),
            department_name=r.get("department_name"),
            workflow_count=len(r.get("workflows", [])),
            agent_count=len(r.get("agents", [])),
        )
        for r in rows
    ]
    return OfficeJobPositionsListResponse(
        job_positions=positions, total=len(positions),
    )


@router.get("/agents", response_model=OfficeAgentsListResponse)
async def list_office_agents():
    """Return all agent/supervisor nodes that have a department assigned."""
    nodes = await node_dal.list_agent_nodes_with_departments()

    workflow_ids = list({n["workflow_id"] for n in nodes})
    workflow_names: dict[str, str] = {}
    for wf_id in workflow_ids:
        wf = await workflow_dal.get_workflow(wf_id)
        if wf:
            workflow_names[wf_id] = wf.get("name", "")

    agents = [
        OfficeAgentResponse(
            node_id=n["id"],
            node_name=n.get("name", ""),
            node_type=n.get("node_type", "agent"),
            workflow_id=n["workflow_id"],
            workflow_name=workflow_names.get(n["workflow_id"], ""),
            department_id=n.get("department_id", ""),
            description=n.get("description", ""),
        )
        for n in nodes
    ]
    return OfficeAgentsListResponse(agents=agents, total=len(agents))


@router.get("/status/stream")
async def stream_agent_status():
    """SSE endpoint streaming real-time agent status events."""
    bus = get_status_bus()

    async def _event_generator():
        sub_id, stream = await bus.subscribe()
        try:
            async for event in stream:
                data = json.dumps(event.model_dump())
                yield f"data: {data}\n\n"
        except asyncio.CancelledError:
            logger.info("Office status stream cancelled (client disconnected)")
        finally:
            bus.unsubscribe(sub_id)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
