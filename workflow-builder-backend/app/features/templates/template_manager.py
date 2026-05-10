"""Orchestration layer for document template operations."""

import os
from typing import Any, Optional

from app.dal import templates_dal, storage_dal
from app.models.template import (
    CATEGORY_ALLOWED_EXTENSIONS,
    MAX_TEMPLATE_SIZE,
    TemplateCategory,
)
from app.utils.config import get_shared_files_dir
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.template_content_extractor import extract_and_prepare_content

logger = get_logger(__name__)

STORAGE_FOLDER_PREFIX = "templates"


def _extract_extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _validate_template_file(
    filename: str,
    content_type: str,
    size: int,
    category: TemplateCategory,
) -> str:
    """Validate file against category constraints. Returns the file extension."""
    if size > MAX_TEMPLATE_SIZE:
        raise WorkflowBuilderError(
            f"File exceeds maximum size of {MAX_TEMPLATE_SIZE // (1024 * 1024)} MB",
            status_code=400,
        )

    ext = _extract_extension(filename)
    if not ext:
        raise WorkflowBuilderError("File must have a valid extension", status_code=400)

    allowed = CATEGORY_ALLOWED_EXTENSIONS.get(category, set())
    if ext not in allowed:
        raise WorkflowBuilderError(
            f"File type '.{ext}' is not allowed for category '{category.value}'. "
            f"Allowed: {', '.join(sorted(allowed))}",
            status_code=400,
        )

    return ext


async def upload_template(
    file_bytes: bytes,
    filename: str,
    content_type: str,
    name: str,
    category: str,
    description: str = "",
    tags: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Upload a template file and create a database record."""
    cat = TemplateCategory(category)
    ext = _validate_template_file(filename, content_type, len(file_bytes), cat)

    folder = f"{STORAGE_FOLDER_PREFIX}/{cat.value}"
    storage_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=folder,
    )

    markdown_content = ""
    try:
        markdown_content = await extract_and_prepare_content(
            file_bytes, filename, name,
        )
    except Exception as exc:
        logger.warning(
            "Markdown extraction failed for template '%s', proceeding without: %s",
            name, exc,
        )

    row = await templates_dal.insert_template({
        "name": name,
        "category": cat.value,
        "file_type": ext,
        "file_size": len(file_bytes),
        "storage_path": storage_result["path"],
        "description": description,
        "tags": tags or [],
        "markdown_content": markdown_content,
    })
    row["signed_url"] = storage_result.get("signed_url", "")
    logger.info("Uploaded template '%s' (%s, %s)", name, cat.value, ext)
    return row


async def list_templates(category: Optional[str] = None) -> list[dict[str, Any]]:
    """Return all templates with fresh signed URLs, optionally filtered."""
    rows = await templates_dal.list_templates(category)
    for row in rows:
        try:
            row["signed_url"] = await storage_dal.get_signed_url(row["storage_path"])
        except Exception:
            row["signed_url"] = ""
    return rows


async def get_template(template_id: str) -> dict[str, Any]:
    """Return a single template with a signed URL."""
    row = await templates_dal.get_template(template_id)
    if not row:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)
    try:
        row["signed_url"] = await storage_dal.get_signed_url(row["storage_path"])
    except Exception:
        row["signed_url"] = ""
    return row


async def update_template(template_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Update template metadata."""
    existing = await templates_dal.get_template(template_id)
    if not existing:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)

    if "category" in data:
        TemplateCategory(data["category"])

    row = await templates_dal.update_template(template_id, data)
    try:
        row["signed_url"] = await storage_dal.get_signed_url(row["storage_path"])
    except Exception:
        row["signed_url"] = ""
    return row


async def delete_template(template_id: str) -> None:
    """Delete a template from storage and database."""
    existing = await templates_dal.get_template(template_id)
    if not existing:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)

    try:
        await storage_dal.delete_file(existing["storage_path"])
    except Exception as exc:
        logger.warning("Failed to delete template file from storage: %s", exc)

    await templates_dal.delete_template(template_id)
    logger.info("Deleted template '%s'", template_id)


async def get_templates_for_node(template_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch templates by IDs with signed URLs for agent runtime use."""
    if not template_ids:
        return []
    rows = await templates_dal.get_templates_by_ids(template_ids)
    for row in rows:
        try:
            row["signed_url"] = await storage_dal.get_signed_url(row["storage_path"])
        except Exception:
            row["signed_url"] = ""
    return rows


_SHARED_DIR = get_shared_files_dir()


async def download_templates_to_shared(
    template_ids: list[str],
) -> list[dict[str, Any]]:
    """Download template files to the shared volume and return metadata with local filenames.

    Each file is written as ``template_{id}.{ext}`` so it is accessible by
    the tools that need shared-volume access (e.g. MarkItDown and Word MCP).
    """
    if not template_ids:
        return []

    rows = await templates_dal.get_templates_by_ids(template_ids)
    results: list[dict[str, Any]] = []

    for row in rows:
        template_id = str(row.get("id", ""))
        file_type = row.get("file_type", "pptx")
        storage_path = row.get("storage_path", "")
        local_filename = sanitize_filename(f"template_{template_id}.{file_type}")

        if storage_path:
            try:
                file_bytes = await storage_dal.download_file(storage_path)
                dest = os.path.join(_SHARED_DIR, local_filename)
                os.makedirs(_SHARED_DIR, exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(file_bytes)
                logger.info(
                    "Downloaded template '%s' → %s", row.get("name"), dest,
                )
            except Exception as exc:
                logger.warning(
                    "Failed to download template '%s' to shared volume: %s",
                    template_id, exc,
                )
                local_filename = ""

        row["local_filename"] = local_filename
        results.append(row)

    return results
