"""The library of skills: added from the editor, an uploaded .zip/.skill/SKILL.md, or a GitHub folder."""

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.dal import config_uses_dal, skill_dal, tool_dal
from app.dtos.skill_dto import (
    CreateSkillRequest,
    DraftSkillRequest,
    DraftSkillResponse,
    ImportSkillRequest,
    SkillListResponse,
    SkillResponse,
    SkillSummary,
    UpdateSkillRequest,
)
from app.dtos.uses_dto import AgentUse, StepUse, UsesResponse
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.skills import drafting, github, package
from app.features.skills.for_agents import CONFIG_KEY
from app.features.skills.package import SkillPackage
from app.features.versioning import version_service
from app.routes.refusal import Refusal
from app.utils.errors import SkillNotFoundError, WorkflowBuilderError

router = APIRouter()
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # packed; unpacked, package.MAX_UNPACKED_BYTES holds
_BUILDER = [Depends(require_builder_dep)]


@router.get("", response_model=SkillListResponse)
async def list_skills():
    rows = await skill_dal.list_skills()
    return SkillListResponse(skills=[_summary(r) for r in rows], total=len(rows))


@router.get("/{skill_id}", response_model=SkillResponse)
async def get_skill(skill_id: str):
    return _response(await _row(skill_id))


@router.get("/{skill_id}/export")
async def export_skill(skill_id: str):
    """The skill as a .zip of its folder, which this library, Claude and other agents take back."""
    skill = _package(await _row(skill_id))
    return Response(
        content=package.to_zip(skill), media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{skill.name}.zip"'},  # a name holds [a-z0-9-] only
    )


@router.get("/{skill_id}/uses", response_model=UsesResponse)
async def skill_uses(skill_id: str):
    """The agents and steps that have a skill. They read it as it is now: a change reaches all of them."""
    row = await _row(skill_id)
    agents, steps = await config_uses_dal.agents_and_steps_with({CONFIG_KEY: [str(row["id"])]})
    return UsesResponse(
        agents=[AgentUse(id=str(a["id"]), name=a["name"]) for a in agents],
        steps=[StepUse(
            id=str(s["id"]), name=s["name"], workflow_id=str(s["workflow_id"]), workflow_name=s["workflow_name"],
        ) for s in steps],
    )


@router.post("", response_model=SkillResponse, status_code=201)
async def create_skill(request: CreateSkillRequest, ctx: AuthContext = Depends(require_builder_dep)):
    skill = _checked(lambda: package.from_parts(**request.model_dump()))
    return await _save(skill, ctx, "editor")


@router.post("/upload", response_model=SkillResponse, status_code=201)
async def upload_skill(file: UploadFile = File(...), ctx: AuthContext = Depends(require_builder_dep)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"The file may be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    skill = _checked(lambda: package.from_upload(file.filename or "", data))
    return await _save(skill, ctx, "upload")


@router.post("/import", response_model=SkillResponse, status_code=201)
async def import_skill(request: ImportSkillRequest, ctx: AuthContext = Depends(require_builder_dep)):
    try:
        skill = await github.fetch_skill(request.url)
    except WorkflowBuilderError as e:
        raise Refusal(e) from None
    return await _save(skill, ctx, "github", request.url.strip())


@router.post("/draft", response_model=DraftSkillResponse, dependencies=_BUILDER)
async def draft_skill(request: DraftSkillRequest):
    """A skill drafted by the primary model, for the builder to review and then save. Nothing is saved here."""
    try:
        skill = await drafting.draft_skill(request.request, request.tool_ids)
    except WorkflowBuilderError as e:
        raise Refusal(e) from None
    return DraftSkillResponse(name=skill.name, description=skill.description, body=skill.body)


@router.put("/{skill_id}", response_model=SkillResponse)
async def update_skill(
    skill_id: str, request: UpdateSkillRequest, ctx: AuthContext = Depends(require_builder_dep),
):
    before = await _row(skill_id)
    old = _package(before)
    changes = request.model_dump(exclude_none=True)
    skill = _checked(lambda: package.from_parts(**{**old.__dict__, **changes}))
    row = await skill_dal.update_skill(skill_id, {
        **package.columns(skill), "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    if not row:
        raise Refusal(SkillNotFoundError(skill_id))
    await version_service.record(version_service.ENTITY_SKILL, row, ctx.author, before)
    return _response(row, await _warnings(skill))


@router.delete("/{skill_id}", status_code=204)
async def delete_skill(skill_id: str, ctx: AuthContext = Depends(require_builder_dep)):
    if not await skill_dal.delete_skill(skill_id):
        raise Refusal(SkillNotFoundError(skill_id))
    await version_service.delete_entity_history(version_service.ENTITY_SKILL, skill_id, ctx.author)


def _checked(make: Any) -> SkillPackage:
    try:
        return make()
    except WorkflowBuilderError as e:
        raise Refusal(e) from None


async def _row(skill_id: str) -> dict[str, Any]:
    row = await skill_dal.get_skill(skill_id)
    if not row:
        raise Refusal(SkillNotFoundError(skill_id))
    return row


async def _save(skill: SkillPackage, ctx: AuthContext, source: str, source_url: str | None = None) -> SkillResponse:
    """A name that exists already is refused by the database, and the app answers 409 (see routes/refusal.py)."""
    row = await skill_dal.create_skill({
        "id": str(uuid.uuid4()), **package.columns(skill), "source": source, "source_url": source_url,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await version_service.record(version_service.ENTITY_SKILL, row, ctx.author)
    return _response(row, await _warnings(skill))


def _package(row: dict[str, Any]) -> SkillPackage:
    return SkillPackage(row["name"], row["description"], row["body"], row.get("header") or {}, row.get("files") or {})


async def _warnings(skill: SkillPackage) -> list[str]:
    """What the builder should know: tools the skill expects that no agent here can have, and code it holds."""
    known = {name for tool in await tool_dal.list_tools() for name in (tool.get("name"), tool.get("source_tool")) if name}
    warnings = []
    if missing := [t for t in skill.required_tools if t not in known]:
        warnings.append(f"This skill names tools that are not registered here: {', '.join(missing)}.")
    if skill.has_scripts:
        warnings.append("This skill holds scripts. They are kept as text, and agents do not run them.")
    return warnings


def _summary(row: dict[str, Any]) -> SkillSummary:
    return SkillSummary(
        id=str(row["id"]), name=row["name"], description=row["description"], source=row["source"],
        source_url=row.get("source_url"), required_tools=package.required_tools_of(row.get("header") or {}),
        has_scripts=bool(row.get("has_scripts")), created_at=row.get("created_at"), updated_at=row.get("updated_at"),
    )


def _response(row: dict[str, Any], warnings: list[str] | None = None) -> SkillResponse:
    return SkillResponse(
        **_summary(row).model_dump(), body=row["body"], header=row.get("header") or {},
        files=row.get("files") or {}, warnings=warnings or [],
    )
