"""Profile management endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from app.dtos.auth_dto import AvatarUploadResponse, ProfileUpdateResponse, TokenUser, UpdateProfileRequest
from app.features.auth.avatar_upload import (
    AvatarUploadError,
    upload_avatar,
    _ensure_bucket_exists,
)
from app.features.auth.profile_service import ProfileUpdateError, update_profile
from app.routes.deps import get_current_user
from app.utils.rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/profile", tags=["profile"])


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

    await _ensure_bucket_exists()

    try:
        public_url = upload_avatar(user.id, file_bytes, content_type)
    except AvatarUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    try:
        await update_profile(user.id, avatar_url=public_url)
    except ProfileUpdateError as exc:
        logger.warning("Avatar uploaded but metadata update failed: %s", exc.message)

    return {"avatar_url": public_url}
