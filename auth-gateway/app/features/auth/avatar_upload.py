"""Avatar file upload to Supabase Storage."""

import logging
from uuid import UUID

from app.config import get_settings
from app.dal import database

logger = logging.getLogger(__name__)

BUCKET_NAME = "avatars"
MAX_FILE_SIZE = 2 * 1024 * 1024  # 2 MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


class AvatarUploadError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def _ensure_bucket_exists() -> None:
    sb = database.get_supabase()
    try:
        sb.storage.get_bucket(BUCKET_NAME)
    except Exception:
        try:
            sb.storage.create_bucket(
                BUCKET_NAME,
                options={"public": True, "file_size_limit": MAX_FILE_SIZE},
            )
            logger.info("Created storage bucket: %s", BUCKET_NAME)
        except Exception as exc:
            logger.warning("Bucket creation attempt: %s", exc)


def upload_avatar(user_id: UUID, file_bytes: bytes, content_type: str) -> str:
    """Upload avatar image and return its public URL.

    Overwrites any existing avatar for the user.
    """
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise AvatarUploadError(
            f"Unsupported image type. Allowed: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}"
        )

    if len(file_bytes) > MAX_FILE_SIZE:
        raise AvatarUploadError(f"File too large. Maximum size: {MAX_FILE_SIZE // (1024*1024)} MB")

    if len(file_bytes) == 0:
        raise AvatarUploadError("Empty file")

    ext = content_type.split("/")[-1]
    if ext == "jpeg":
        ext = "jpg"
    file_path = f"{user_id}/avatar.{ext}"

    sb = database.get_supabase()
    bucket = sb.storage.from_(BUCKET_NAME)

    try:
        bucket.remove([file_path])
    except Exception:
        pass

    try:
        bucket.upload(
            file_path,
            file_bytes,
            file_options={"content-type": content_type, "upsert": "true"},
        )
    except Exception as exc:
        logger.error("Avatar upload failed for %s: %s", user_id, exc)
        raise AvatarUploadError("Failed to upload avatar") from None

    settings = get_settings()
    public_url = f"{settings.supabase_url}/storage/v1/object/public/{BUCKET_NAME}/{file_path}"
    return public_url
