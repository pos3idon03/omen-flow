"""Endpoints for generating signed download URLs for agent-created files."""

import os
from enum import Enum

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.dal import storage_dal
from app.features.tools.file_download_tool import MIME_MAP
from app.utils.config import get_shared_files_dir
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

SHARED_VOLUME_DIR = get_shared_files_dir()


class FileCategory(str, Enum):
    excel = "excel"
    powerpoint = "powerpoint"
    pdf = "pdf"
    document = "document"


CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "excel": {".xlsx", ".xls"},
    "powerpoint": {".pptx", ".ppt"},
    "pdf": {".pdf"},
    "document": {".docx", ".doc"},
}


class DownloadUrlResponse(BaseModel):
    signed_url: str
    filename: str


@router.get("/{file_type}/{filename}", response_model=DownloadUrlResponse)
async def get_download_url(file_type: FileCategory, filename: str):
    """Generate a signed download URL for a file on the shared volume."""
    safe_name = os.path.basename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    allowed = CATEGORY_EXTENSIONS.get(file_type.value, set())

    if ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Extension '{ext}' is not valid for category '{file_type.value}'. "
                   f"Allowed: {', '.join(sorted(allowed))}",
        )

    path = os.path.join(SHARED_VOLUME_DIR, safe_name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail=f"File '{safe_name}' not found")

    content_type = MIME_MAP.get(ext, "application/octet-stream")
    folder = f"agent-outputs/{file_type.value}"

    try:
        with open(path, "rb") as f:
            file_bytes = f.read()

        result = await storage_dal.upload_file(
            file_bytes, safe_name, content_type, folder=folder,
        )
        signed_url = result.get("signed_url", "")
        if not signed_url:
            raise HTTPException(status_code=502, detail="Storage returned no signed URL")

        try:
            os.unlink(path)
            logger.info("Cleaned up shared-volume file '%s'", path)
        except OSError as exc:
            logger.warning("Failed to clean up shared-volume file '%s': %s", path, exc)

        return DownloadUrlResponse(signed_url=signed_url, filename=safe_name)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Download URL generation failed for '%s': %s", safe_name, e)
        raise HTTPException(status_code=500, detail=f"Failed to generate download URL: {e}")
