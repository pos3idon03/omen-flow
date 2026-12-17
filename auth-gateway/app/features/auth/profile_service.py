"""Profile management: display name and avatar, kept in auth.users.raw_user_meta_data."""

import logging
from uuid import UUID

from app.dal import database, user_dal

logger = logging.getLogger(__name__)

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
    """Merge the given fields into the user's metadata.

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

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        metadata = await user_dal.update_metadata(conn, user_id, updates)
    if metadata is None:
        logger.error("Failed to update profile for %s: no such user", user_id)
        raise ProfileUpdateError("Failed to update profile")
    return metadata
