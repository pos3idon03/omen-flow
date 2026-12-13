"""Version history endpoints for prompts and tool instructions."""

from fastapi import APIRouter, Depends, HTTPException

from app.dtos.version_dto import (
    DiffResponse,
    RevertRequest,
    VersionDetailResponse,
    VersionListResponse,
    VersionSummaryResponse,
)
from app.features.auth.dependencies import require_builder_dep
from app.features.versioning import version_service
from app.features.versioning.version_service import ENTITY_PROMPT, ENTITY_TOOL
from app.utils.errors import text_for_people
from app.utils.logger import get_logger

logger = get_logger(__name__)

prompt_version_router = APIRouter()
tool_version_router = APIRouter()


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
    user_id: str | None,
) -> VersionDetailResponse:
    try:
        snapshot = await version_service.revert(
            entity_type,
            entity_id,
            sha,
            user_id=user_id,
            summary=request.change_summary,
        )
    except Exception as exc:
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


# -- Prompt version routes ---------------------------------------------------

@prompt_version_router.get(
    "/{prompt_id}/versions",
    response_model=VersionListResponse,
)
async def list_prompt_versions(prompt_id: str, limit: int = 50):
    """List version history for a prompt."""
    return await _list_versions(ENTITY_PROMPT, prompt_id, limit)


@prompt_version_router.get(
    "/{prompt_id}/versions/{sha}",
    response_model=VersionDetailResponse,
)
async def get_prompt_version(prompt_id: str, sha: str):
    """Return a prompt snapshot at a specific version."""
    return await _get_version(ENTITY_PROMPT, prompt_id, sha)


@prompt_version_router.get(
    "/{prompt_id}/versions/{sha}/diff",
    response_model=DiffResponse,
)
async def get_prompt_version_diff(prompt_id: str, sha: str):
    """Return a diff between a version and the current prompt."""
    return await _get_diff(ENTITY_PROMPT, prompt_id, sha)


@prompt_version_router.post(
    "/{prompt_id}/versions/{sha}/revert",
    response_model=VersionDetailResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def revert_prompt_version(
    prompt_id: str,
    sha: str,
    request: RevertRequest | None = None,
):
    """Revert a prompt to a historical snapshot."""
    return await _revert_version(
        ENTITY_PROMPT, prompt_id, sha, request or RevertRequest(), None,
    )


# -- Tool version routes -----------------------------------------------------

@tool_version_router.get(
    "/{tool_id}/versions",
    response_model=VersionListResponse,
)
async def list_tool_versions(tool_id: str, limit: int = 50):
    """List version history for a tool."""
    return await _list_versions(ENTITY_TOOL, tool_id, limit)


@tool_version_router.get(
    "/{tool_id}/versions/{sha}",
    response_model=VersionDetailResponse,
)
async def get_tool_version(tool_id: str, sha: str):
    """Return a tool snapshot at a specific version."""
    return await _get_version(ENTITY_TOOL, tool_id, sha)


@tool_version_router.get(
    "/{tool_id}/versions/{sha}/diff",
    response_model=DiffResponse,
)
async def get_tool_version_diff(tool_id: str, sha: str):
    """Return a diff between a version and the current tool."""
    return await _get_diff(ENTITY_TOOL, tool_id, sha)


@tool_version_router.post(
    "/{tool_id}/versions/{sha}/revert",
    response_model=VersionDetailResponse,
    dependencies=[Depends(require_builder_dep)],
)
async def revert_tool_version(
    tool_id: str,
    sha: str,
    request: RevertRequest | None = None,
):
    """Revert a tool to a historical snapshot."""
    return await _revert_version(
        ENTITY_TOOL, tool_id, sha, request or RevertRequest(), None,
    )
