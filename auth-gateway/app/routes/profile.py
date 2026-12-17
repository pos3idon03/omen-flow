"""Profile management endpoints."""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app.dtos.auth_dto import AvatarUploadResponse, ProfileUpdateResponse, TokenUser, UpdateProfileRequest
from app.features.auth.avatar_upload import CONTENT_TYPES, AvatarUploadError, avatar_path, upload_avatar
from app.features.auth.profile_service import ProfileUpdateError, update_profile
from app.routes.deps import get_current_user
from app.utils.rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/profile", tags=["profile"])
avatars_router = APIRouter(prefix="/auth/avatars", tags=["profile"])


@router.patch("", response_model=ProfileUpdateResponse, status_code=200)
@limiter.limit("20/minute")
async def update_profile_route(
    request: Request,
    body: UpdateProfileRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> dict:
    """Update the authenticated user's display name and/or avatar URL."""
    try:
        metadata = await update_profile(
            user.id,
            display_name=body.display_name,
            avatar_url=body.avatar_url,
        )
    except ProfileUpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    return {
        "detail": "Profile updated",
        "display_name": metadata.get("display_name", ""),
        "avatar_url": metadata.get("avatar_url", ""),
    }


@router.post("/avatar", response_model=AvatarUploadResponse, status_code=200)
@limiter.limit("10/minute")
async def upload_avatar_route(
    request: Request,
    file: UploadFile = File(...),
    user: TokenUser = Depends(get_current_user),
) -> dict:
    """Upload an avatar image and persist its public URL on the user profile."""
    content_type = file.content_type or "application/octet-stream"
    file_bytes = await file.read()

    try:
        public_url = await asyncio.to_thread(upload_avatar, user.id, file_bytes, content_type)
    except AvatarUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    try:
        await update_profile(user.id, avatar_url=public_url)
    except ProfileUpdateError as exc:
        logger.warning("Avatar uploaded but metadata update failed: %s", exc.message)

    return {"avatar_url": public_url}


@avatars_router.get("/{file_name}", response_class=FileResponse)
def get_avatar(file_name: str) -> FileResponse:
    """A profile picture. Open to all, as an <img> sends no token: the name is the id of the person."""
    path = avatar_path(file_name)
    if path is None:
        raise HTTPException(status_code=404, detail="Not found")
    ext = path.suffix[1:]
    return FileResponse(
        path,
        media_type=CONTENT_TYPES[ext],
        headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=86400",
            # Opened on its own, it runs nothing
            "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": f'inline; filename="avatar.{ext}"',
        },
    )
