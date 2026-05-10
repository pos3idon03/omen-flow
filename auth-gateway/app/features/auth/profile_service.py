"""Profile management: update display name, avatar via Supabase user_metadata."""

import logging
from uuid import UUID

from supabase_auth.errors import AuthApiError

from app.dal import database

logger = logging.getLogger(__name__)

ALLOWED_AVATAR_PREFIXES = ("avatar:", "https://", "http://")
MAX_AVATAR_URL_LENGTH = 2048


class ProfileUpdateError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def update_profile(
    user_id: UUID,
    *,
    display_name: str | None = None,
    avatar_url: str | None = None,
) -> dict:
    """Update user_metadata fields in Supabase auth.users.

    Returns the updated metadata dict.
    """
    updates: dict = {}
    if display_name is not None:
        clean = display_name.strip()
        if len(clean) > 100:
            raise ProfileUpdateError("Display name must be 100 characters or fewer")
        updates["display_name"] = clean

    if avatar_url is not None:
        if avatar_url and len(avatar_url) > MAX_AVATAR_URL_LENGTH:
            raise ProfileUpdateError("Avatar URL is too long")
        updates["avatar_url"] = avatar_url

    if not updates:
        raise ProfileUpdateError("No fields to update")

    sb = database.get_supabase()
    try:
        result = sb.auth.admin.update_user_by_id(
            str(user_id),
            {"user_metadata": updates},
        )
    except AuthApiError as exc:
        logger.error("Failed to update profile for %s: %s", user_id, exc.message)
        raise ProfileUpdateError("Failed to update profile") from None

    return result.user.user_metadata if result.user else updates
