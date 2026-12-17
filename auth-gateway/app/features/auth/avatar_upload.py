"""Profile pictures, kept in AVATAR_DIR as ``{user_id}.{ext}`` and served by the gateway."""

import logging
import os
import re
import time
from pathlib import Path
from uuid import UUID, uuid4

from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 2 * 1024 * 1024  # 2 MB
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
CONTENT_TYPES = {ext: kind for kind, ext in EXTENSIONS.items()}
# How each kind of file begins. webp is RIFF, its size, then WEBP
_STARTS = {"jpg": b"\xff\xd8\xff", "png": b"\x89PNG", "gif": b"GIF8", "webp": b"RIFF"}
# Only names the gateway itself writes: nothing else in or outside the folder can be asked for
_NAME = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(?:jpg|png|webp|gif)")


class AvatarUploadError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def upload_avatar(user_id: UUID, file_bytes: bytes, content_type: str) -> str:
    """Store the picture and return its URL, which changes with each upload so that caches refresh.

    Replaces any earlier picture of the user. Blocks on the disk: run it in a thread.
    """
    if content_type not in EXTENSIONS:
        raise AvatarUploadError(f"Unsupported image type. Allowed: {', '.join(sorted(EXTENSIONS))}")

    if len(file_bytes) > MAX_FILE_SIZE:
        raise AvatarUploadError(f"File too large. Maximum size: {MAX_FILE_SIZE // (1024*1024)} MB")

    if len(file_bytes) == 0:
        raise AvatarUploadError("Empty file")

    ext = EXTENSIONS[content_type]
    if not file_bytes.startswith(_STARTS[ext]) or (ext == "webp" and file_bytes[8:12] != b"WEBP"):
        raise AvatarUploadError(f"The file is not of the type {content_type}")
    name = f"{user_id}.{ext}"
    folder = Path(get_settings().avatar_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        part = folder / f".{uuid4().hex}.part"  # two uploads at once do not write into one
        part.write_bytes(file_bytes)
        os.replace(part, folder / name)  # nobody is served half a picture
        remove_avatars(user_id, keep=ext)
    except OSError as exc:
        logger.error("Avatar upload failed for %s: %s", user_id, exc)
        raise AvatarUploadError("Failed to upload avatar") from None

    return f"/auth/avatars/{name}?v={time.time_ns()}"


def remove_avatars(user_id: UUID, keep: str = "") -> None:
    """Delete the stored pictures of the user, all but the one with the extension ``keep``. Blocks on the disk."""
    folder = Path(get_settings().avatar_dir)
    for ext in CONTENT_TYPES.keys() - {keep}:
        (folder / f"{user_id}.{ext}").unlink(missing_ok=True)


def avatar_path(file_name: str) -> Path | None:
    """The stored picture of this name. None for any other name, or one that is not there."""
    if not _NAME.fullmatch(file_name):
        return None
    path = Path(get_settings().avatar_dir) / file_name
    return path if path.is_file() else None
