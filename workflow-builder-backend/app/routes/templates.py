"""Document template CRUD endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile, File

from app.dtos.templates_dto import CreatePaletteRequest, TemplateResponse, TemplateUsesResponse, UpdateTemplateRequest
from app.features.auth.dependencies import require_builder_dep
from app.features.templates import template_manager
from app.models.template import MAX_TEMPLATE_SIZE
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

# Templates are used by everybody's agents, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]


@router.get("", response_model=list[TemplateResponse])
async def list_templates(category: Optional[str] = None):
    """Return all document templates, optionally filtered by category."""
    try:
        rows = await template_manager.list_templates(category)
        return [TemplateResponse(**r) for r in rows]
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{template_id}", response_model=TemplateResponse)
async def get_template(template_id: str):
    """Return a single document template with a fresh signed URL."""
    try:
        row = await template_manager.get_template(template_id)
        return TemplateResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{template_id}/uses", response_model=TemplateUsesResponse)
async def template_uses(template_id: str):
    """The names of the agents and workflows that use a template."""
    try:
        return await template_manager.uses_of(template_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/palettes", response_model=TemplateResponse, status_code=201, dependencies=_BUILDER)
async def create_palette(request: CreatePaletteRequest):
    """Store a color palette, which has no file."""
    return TemplateResponse(**await template_manager.create_palette(request.model_dump()))


@router.post("/upload", response_model=TemplateResponse, dependencies=_BUILDER)
async def upload_template(
    file: UploadFile = File(...),
    name: str = Form(...),
    category: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
):
    """Upload a template file and create a record."""
    filename = file.filename or "unnamed"
    content_type = file.content_type or "application/octet-stream"
    file_bytes = await file.read(MAX_TEMPLATE_SIZE + 1)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []

    try:
        row = await template_manager.upload_template(
            file_bytes=file_bytes,
            filename=filename,
            content_type=content_type,
            name=name,
            category=category,
            description=description,
            tags=tag_list,
        )
        return TemplateResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.error("Template upload failed: %s", e)
        raise HTTPException(status_code=500, detail="The file could not be stored.")


@router.patch("/{template_id}", response_model=TemplateResponse, dependencies=_BUILDER)
async def update_template(template_id: str, request: UpdateTemplateRequest):
    """Update template metadata."""
    try:
        updates = {k: v for k, v in request.model_dump().items() if v is not None}
        row = await template_manager.update_template(template_id, updates)
        return TemplateResponse(**row)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{template_id}", status_code=204, dependencies=_BUILDER)
async def delete_template(template_id: str):
    """Delete a template file and its database record."""
    try:
        await template_manager.delete_template(template_id)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
