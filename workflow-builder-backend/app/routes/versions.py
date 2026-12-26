"""Version history endpoints for prompts, tool instructions, agents and skills."""

from fastapi import APIRouter, Depends, HTTPException, Path

from app.dtos.version_dto import (
    DiffResponse,
    RevertRequest,
    VersionDetailResponse,
    VersionListResponse,
    VersionSummaryResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import require_builder_dep
from app.features.versioning import version_service
from app.routes.refusal import UNIQUE_VIOLATION, Refusal
from app.utils.errors import WorkflowBuilderError, text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def _list_versions(
    entity_type: str,
    entity_id: str,
    limit: int = 50,
) -> VersionListResponse:
    entries = await version_service.get_history(entity_type, entity_id, limit)
    versions = [VersionSummaryResponse(**e) for e in entries]
    return VersionListResponse(versions=versions, total=len(versions))


async def _get_version(
    entity_type: str,
    entity_id: str,
    sha: str,
) -> VersionDetailResponse:
    try:
        snapshot = await version_service.get_version(entity_type, entity_id, sha)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Version {sha} not found") from exc

    history = await version_service.get_history(entity_type, entity_id, limit=100)
    match = next((h for h in history if h["sha"] == sha or h["sha"].startswith(sha)), None)
    meta = match or {
        "sha": sha,
        "short_sha": sha[:8],
        "message": "",
        "author": None,
        "timestamp": "",
    }
    return VersionDetailResponse(snapshot=snapshot, **meta)


async def _get_diff(
    entity_type: str,
    entity_id: str,
    sha: str,
) -> DiffResponse:
    try:
        diff_text = await version_service.get_diff(entity_type, entity_id, sha)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Version {sha} not found") from exc
    return DiffResponse(diff=diff_text, from_sha=sha, to_sha="HEAD")


async def _revert_version(
    entity_type: str,
    entity_id: str,
    sha: str,
    request: RevertRequest,
    ctx: AuthContext,
) -> VersionDetailResponse:
    try:
        snapshot = await version_service.revert(
            entity_type,
            entity_id,
            sha,
            user_id=ctx.author,
            summary=request.change_summary,
            ctx=ctx,
        )
    except WorkflowBuilderError as exc:
        raise Refusal(exc) from None
    except Exception as exc:
        if getattr(exc, "code", None) == UNIQUE_VIOLATION:
            raise  # the app answers that another one has this name
        logger.exception("Revert failed for %s %s to %s", entity_type, entity_id, sha)
        raise HTTPException(status_code=400, detail=text_for_people(exc)) from exc

    history = await version_service.get_history(entity_type, entity_id, limit=1)
    meta = history[0] if history else {
        "sha": sha,
        "short_sha": sha[:8],
        "message": "",
        "author": None,
        "timestamp": "",
    }
    return VersionDetailResponse(snapshot=snapshot, **meta)


def _router_of(entity_type: str) -> APIRouter:
    router = APIRouter()
    id_name = f"{entity_type}_id"
    path = f"/{{{id_name}}}/versions"

    @router.get(path, response_model=VersionListResponse)
    async def list_versions(entity_id: str = Path(alias=id_name), limit: int = 50):
        """List the versions, newest first."""
        return await _list_versions(entity_type, entity_id, limit)

    @router.get(f"{path}/{{sha}}", response_model=VersionDetailResponse)
    async def get_version(sha: str, entity_id: str = Path(alias=id_name)):
        """Return the snapshot of one version."""
        return await _get_version(entity_type, entity_id, sha)

    @router.get(f"{path}/{{sha}}/diff", response_model=DiffResponse)
    async def get_version_diff(sha: str, entity_id: str = Path(alias=id_name)):
        """Return a diff between a version and the newest one."""
        return await _get_diff(entity_type, entity_id, sha)

    @router.post(f"{path}/{{sha}}/revert", response_model=VersionDetailResponse)
    async def revert_version(
        sha: str,
        entity_id: str = Path(alias=id_name),
        request: RevertRequest | None = None,
        ctx: AuthContext = Depends(require_builder_dep),
    ):
        """Restore a version. That is a new version too, so it can be taken back."""
        return await _revert_version(entity_type, entity_id, sha, request or RevertRequest(), ctx)

    return router


prompt_version_router = _router_of(version_service.ENTITY_PROMPT)
tool_version_router = _router_of(version_service.ENTITY_TOOL)
agent_version_router = _router_of(version_service.ENTITY_AGENT)
skill_version_router = _router_of(version_service.ENTITY_SKILL)
