"""Prompt library management endpoints."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.dal import config_uses_dal, prompt_dal
from app.dtos.prompt_dto import (
    CreatePromptRequest,
    UpdatePromptRequest,
    PromptResponse,
    PromptListResponse,
)
from app.dtos.uses_dto import AgentUse, StepUse, UsesResponse
from app.features.auth import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.prompts.library_link import link_state
from app.features.versioning import version_service
from app.utils.errors import WorkflowBuilderError, PromptNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("", response_model=PromptResponse, status_code=201)
async def create_prompt(
    request: CreatePromptRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Create a new prompt template."""
    try:
        data = {
            "id": str(uuid.uuid4()),
            "name": request.name,
            "role": request.role,
            "task": request.task,
            "constraints": request.constraints,
            "structure": request.structure,
            "examples": request.examples,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        row = await prompt_dal.create_prompt(data)
        await version_service.snapshot_prompt(
            row["id"], row, ctx.user_id, "Initial version",
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("", response_model=PromptListResponse)
async def list_prompts():
    """List all prompt templates."""
    rows = await prompt_dal.list_prompts()
    return PromptListResponse(
        prompts=[_to_response(r) for r in rows],
        total=len(rows),
    )


@router.get("/{prompt_id}", response_model=PromptResponse)
async def get_prompt(prompt_id: str):
    """Return a single prompt template by ID."""
    row = await prompt_dal.get_prompt(prompt_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Prompt '{prompt_id}' not found")
    return _to_response(row)


@router.get("/{prompt_id}/uses", response_model=UsesResponse)
async def prompt_uses(prompt_id: str):
    """The agents and steps that are linked to a prompt, and whether each has its newest text."""
    row = await prompt_dal.get_prompt(prompt_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Prompt '{prompt_id}' not found")
    agents, steps = await config_uses_dal.agents_and_steps_with({"prompt_id": str(row["id"])})
    return UsesResponse(
        agents=[AgentUse(id=str(a["id"]), name=a["name"], state=link_state(a["config"], row)) for a in agents],
        steps=[StepUse(
            id=str(s["id"]), name=s["name"], state=link_state(s["config"], row),
            workflow_id=str(s["workflow_id"]), workflow_name=s["workflow_name"],
        ) for s in steps],
    )


@router.put("/{prompt_id}", response_model=PromptResponse)
async def update_prompt(
    prompt_id: str,
    request: UpdatePromptRequest,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Update a prompt template's content or metadata."""
    try:
        updates = {k: v for k, v in request.model_dump(exclude_none=True).items()}
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        row = await prompt_dal.update_prompt(prompt_id, updates)
        if not row:
            raise PromptNotFoundError(prompt_id)
        await version_service.snapshot_prompt(
            prompt_id, row, ctx.user_id, request.change_summary or "",
        )
        return _to_response(row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{prompt_id}", status_code=204)
async def delete_prompt(
    prompt_id: str,
    ctx: AuthContext = Depends(require_builder_dep),
):
    """Delete a prompt template."""
    try:
        deleted = await prompt_dal.delete_prompt(prompt_id)
        if not deleted:
            raise PromptNotFoundError(prompt_id)
        await version_service.delete_entity_history(
            version_service.ENTITY_PROMPT, prompt_id, ctx.user_id,
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


def _to_response(row: dict) -> PromptResponse:
    return PromptResponse(
        id=row["id"],
        name=row.get("name", ""),
        role=row.get("role", ""),
        task=row.get("task", ""),
        constraints=row.get("constraints", ""),
        structure=row.get("structure", ""),
        examples=row.get("examples", ""),
        source=row.get("source", "user"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )
