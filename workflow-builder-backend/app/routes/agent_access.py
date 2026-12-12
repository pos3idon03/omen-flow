"""Agent access management endpoints (per-user agent grants)."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.agent_access_dto import (
    AgentAccessListResponse,
    AgentAccessRow,
    GrantAgentAccessRequest,
    SyncAgentAccessRequest,
)
from app.features.agents import agent_access_manager
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("", response_model=AgentAccessListResponse)
async def list_all_access(ctx: AuthContext = Depends(get_auth_context)):
    """List every agent-access grant (admin view)."""
    rows = await agent_access_manager.list_all_access()
    return AgentAccessListResponse(
        accesses=[_to_row(r) for r in rows],
        total=len(rows),
    )


@router.get("/user/{user_id}", response_model=AgentAccessListResponse)
async def list_user_access(
    user_id: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """List agent grants for a specific user."""
    rows = await agent_access_manager.list_access_for_user(user_id)
    return AgentAccessListResponse(
        accesses=[_to_row(r) for r in rows],
        total=len(rows),
    )


@router.put(
    "/user/{user_id}", response_model=AgentAccessListResponse, dependencies=[Depends(require_builder_dep)],
)
async def sync_user_access(
    user_id: str,
    body: SyncAgentAccessRequest,
):
    """Bulk-replace agent access for a user."""
    agents = [{"agent_id": a.agent_id} for a in body.agents]
    rows = await agent_access_manager.sync_user_access(
        user_id=user_id,
        agents=agents,
        username=body.username,
        email=body.email,
    )
    return AgentAccessListResponse(
        accesses=[_to_row(r) for r in rows],
        total=len(rows),
    )


@router.post(
    "", response_model=AgentAccessRow, status_code=201, dependencies=[Depends(require_builder_dep)],
)
async def grant_access(
    body: GrantAgentAccessRequest,
):
    """Grant a single user access to one agent."""
    try:
        row = await agent_access_manager.grant_access(
            user_id=str(body.user_id),
            agent_id=str(body.agent_id),
            username=body.username,
            email=body.email,
        )
        return _to_row(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{access_id}", status_code=204, dependencies=[Depends(require_builder_dep)])
async def revoke_access(
    access_id: str,
):
    """Revoke a single agent-access grant."""
    try:
        await agent_access_manager.revoke_access(access_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_row(row: dict) -> AgentAccessRow:
    return AgentAccessRow(
        id=row["id"],
        user_id=row["user_id"],
        agent_id=row["agent_id"],
        username=row.get("username", ""),
        email=row.get("email", ""),
        created_at=row.get("created_at"),
    )
