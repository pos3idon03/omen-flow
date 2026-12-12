"""Operational role management endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.features.auth.dependencies import require_admin_dep
from app.features.operational_roles import operational_role_manager
from app.dtos.operational_role_dto import (
    CreateOperationalRoleRequest,
    UpdateOperationalRoleRequest,
    AddMemberRequest,
    MemberResponse,
    OperationalRoleResponse,
    OperationalRoleListResponse,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

# The members of a role are the reviewers, so only an admin changes them.
_ADMIN = [Depends(require_admin_dep)]


@router.post("", response_model=OperationalRoleResponse, status_code=201, dependencies=_ADMIN)
async def create_role(request: CreateOperationalRoleRequest):
    """Create a new operational role."""
    try:
        row = await operational_role_manager.create_role(
            name=request.name,
            description=request.description,
        )
        return _to_role_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=OperationalRoleListResponse)
async def list_roles():
    """List all operational roles with their members."""
    rows = await operational_role_manager.list_roles()
    return OperationalRoleListResponse(
        roles=[_to_role_response(r) for r in rows],
        total=len(rows),
    )


@router.get("/{role_id}", response_model=OperationalRoleResponse)
async def get_role(role_id: str):
    """Return a single operational role by ID."""
    try:
        row = await operational_role_manager.get_role(role_id)
        return _to_role_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{role_id}", response_model=OperationalRoleResponse, dependencies=_ADMIN)
async def update_role(role_id: str, request: UpdateOperationalRoleRequest):
    """Update an operational role's name or description."""
    try:
        updates = {k: v for k, v in request.model_dump(exclude_none=True).items()}
        row = await operational_role_manager.update_role(role_id, updates)
        return _to_role_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{role_id}", status_code=204, dependencies=_ADMIN)
async def delete_role(role_id: str):
    """Delete an operational role."""
    try:
        await operational_role_manager.delete_role(role_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{role_id}/members", response_model=MemberResponse, status_code=201, dependencies=_ADMIN)
async def add_member(role_id: str, request: AddMemberRequest):
    """Add a user to an operational role."""
    try:
        row = await operational_role_manager.add_member(
            role_id=role_id,
            user_id=str(request.user_id),
            username=request.username,
            email=request.email,
        )
        return _to_member_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{role_id}/members/{member_id}", status_code=204, dependencies=_ADMIN)
async def remove_member(role_id: str, member_id: str):
    """Remove a member from an operational role."""
    try:
        await operational_role_manager.remove_member(role_id, member_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/members/by-user/{user_id}", status_code=204, dependencies=_ADMIN)
async def remove_user_from_all_roles(user_id: str):
    """Remove a user from all operational roles."""
    try:
        await operational_role_manager.remove_user_from_all_roles(user_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_role_response(row: dict) -> OperationalRoleResponse:
    members = [_to_member_response(m) for m in row.get("members", [])]
    return OperationalRoleResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        members=members,
        created_at=row.get("created_at"),
    )


def _to_member_response(row: dict) -> MemberResponse:
    return MemberResponse(
        id=row["id"],
        role_id=row["role_id"],
        user_id=row["user_id"],
        username=row.get("username", ""),
        email=row.get("email", ""),
        created_at=row.get("created_at"),
    )
