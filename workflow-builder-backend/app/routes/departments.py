"""Department management endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.features.auth.dependencies import require_builder_dep
from app.features.departments import department_manager
from app.dtos.department_dto import (
    CreateDepartmentRequest,
    UpdateDepartmentRequest,
    DepartmentResponse,
    DepartmentListResponse,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

# Departments are the same for everybody, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]


@router.post("", response_model=DepartmentResponse, status_code=201, dependencies=_BUILDER)
async def create_department(request: CreateDepartmentRequest):
    """Create a new department."""
    try:
        row = await department_manager.create_department(
            name=request.name,
            description=request.description,
            color=request.color,
            icon=request.icon,
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=DepartmentListResponse)
async def list_departments():
    """List all departments."""
    rows = await department_manager.list_departments()
    return DepartmentListResponse(
        departments=[_to_response(r) for r in rows],
        total=len(rows),
    )


@router.get("/{department_id}", response_model=DepartmentResponse)
async def get_department(department_id: str):
    """Return a single department by ID."""
    try:
        row = await department_manager.get_department(department_id)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{department_id}", response_model=DepartmentResponse, dependencies=_BUILDER)
async def update_department(department_id: str, request: UpdateDepartmentRequest):
    """Update a department's name, description, color, or icon."""
    try:
        updates = {k: v for k, v in request.model_dump(exclude_none=True).items()}
        row = await department_manager.update_department(department_id, updates)
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{department_id}", status_code=204, dependencies=_BUILDER)
async def delete_department(department_id: str):
    """Delete a department."""
    try:
        await department_manager.delete_department(department_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_response(row: dict) -> DepartmentResponse:
    return DepartmentResponse(
        id=row["id"],
        name=row.get("name", ""),
        description=row.get("description", ""),
        color=row.get("color", "#4A90D9"),
        icon=row.get("icon", ""),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )
