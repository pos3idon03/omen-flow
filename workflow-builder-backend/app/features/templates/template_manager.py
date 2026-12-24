"""Orchestration layer for document template operations."""

import asyncio
from typing import Any, Optional

from app.dal import templates_dal, storage_dal
from app.features.shared_files import names
from app.features.templates import pictures
from app.models.template import (
    CATEGORY_ALLOWED_EXTENSIONS,
    MAX_PICTURE_SIZE,
    MAX_TEMPLATE_SIZE,
    PICTURES,
    TemplateCategory,
    is_document,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.template_content_extractor import extract_and_prepare_content

logger = get_logger(__name__)

STORAGE_FOLDER_PREFIX = "templates"


def _category(value: str) -> TemplateCategory:
    try:
        return TemplateCategory(value)
    except ValueError:
        raise WorkflowBuilderError("This category does not exist.", status_code=422) from None


def kind_of(category: str) -> str:
    """What never changes: an image, a logo and a palette are each a kind of their own, all documents are one."""
    return "document" if is_document(category) else category


async def _with_link(row: dict[str, Any]) -> dict[str, Any]:
    """Add a fresh link for the browser. A palette has no file, so its link is empty."""
    row["signed_url"] = ""
    if path := row.get("storage_path"):
        try:
            row["signed_url"] = storage_dal.for_browser(await storage_dal.get_signed_url(path))
        except Exception:
            pass  # the storage has logged why, and the rest of the row is of use without it
    return row


def _extract_extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _validate_template_file(
    filename: str,
    content_type: str,
    size: int,
    category: TemplateCategory,
) -> str:
    """Validate file against category constraints. Returns the file extension."""
    most = MAX_PICTURE_SIZE if category in PICTURES else MAX_TEMPLATE_SIZE
    if size > most:
        raise WorkflowBuilderError(
            f"File exceeds maximum size of {most // (1024 * 1024)} MB",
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
    cat = _category(category)
    if cat is TemplateCategory.PALETTE:
        raise WorkflowBuilderError("A palette has colors and no file.", status_code=422)
    ext = _validate_template_file(filename, content_type, len(file_bytes), cat)
    size: dict[str, int] = {}
    if cat in PICTURES:
        picture = await pictures.in_turn(pictures.cleaned, file_bytes, pictures.LOGO_EDGE if cat is TemplateCategory.LOGO else None)
        file_bytes, ext = picture.data, pictures.EXTENSIONS[picture.kind]
        filename, content_type = f"{filename.rsplit('.', 1)[0]}.{ext}", f"image/{picture.kind.lower()}"
        size = {"width": picture.width, "height": picture.height}

    folder = f"{STORAGE_FOLDER_PREFIX}/{cat.value}"
    storage_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=folder,
    )

    markdown_content = ""
    try:
        if cat not in PICTURES:
            markdown_content = await extract_and_prepare_content(
                file_bytes, filename, name,
            )
    except Exception as exc:
        logger.warning(
            "Markdown extraction failed for a template, proceeding without: %s", type(exc).__name__,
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
        **size,
    })
    row["signed_url"] = storage_dal.for_browser(storage_result.get("signed_url", ""))
    logger.info("Uploaded template '%s' (%s, %s)", row.get("id"), cat.value, ext)
    return row


async def create_palette(data: dict[str, Any]) -> dict[str, Any]:
    """Store a palette: a name and colors, without a file."""
    row = await templates_dal.insert_template({**data, "category": TemplateCategory.PALETTE.value, "file_type": "", "storage_path": ""})
    return await _with_link(row)


async def uses_of(template_id: str) -> dict[str, list[str]]:
    """The names of the agents and workflows that use a template."""
    row = await templates_dal.get_template(template_id)
    if not row:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)
    return await templates_dal.names_of_users(str(row["id"]))


async def list_templates(category: Optional[str] = None) -> list[dict[str, Any]]:
    """Return all templates with fresh signed URLs, optionally filtered."""
    rows = await templates_dal.list_templates(category)
    return [await _with_link(row) for row in rows]


async def get_template(template_id: str) -> dict[str, Any]:
    """Return a single template with a signed URL."""
    row = await templates_dal.get_template(template_id)
    if not row:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)
    return await _with_link(row)


async def update_template(template_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Update template metadata."""
    existing = await templates_dal.get_template(template_id)
    if not existing:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)

    kind = kind_of(existing["category"])
    if "category" in data and kind_of(_category(data["category"]).value) != kind:
        raise WorkflowBuilderError("A document, an image, a logo and a palette stay what they are.", status_code=422)
    if "colors" in data and kind != "palette":
        raise WorkflowBuilderError("Only a palette has colors.", status_code=422)

    row = await templates_dal.update_template(template_id, data)
    return await _with_link(row)


async def delete_template(template_id: str) -> None:
    """Delete a template from storage and database."""
    existing = await templates_dal.get_template(template_id)
    if not existing:
        raise WorkflowBuilderError(f"Template '{template_id}' not found", status_code=404)

    if path := existing.get("storage_path"):
        try:
            await storage_dal.delete_file(path)
        except Exception as exc:
            logger.warning("Failed to delete template file from storage: %s", type(exc).__name__)

    await templates_dal.delete_template(template_id)
    logger.info("Deleted template '%s'", template_id)


async def begin_with_templates() -> None:
    """Let a new request of the calling run begin with the templates as they are.

    What earlier requests of the conversation made of them stays there, as documents with names of their own.
    """
    changed = await asyncio.to_thread(names.changed_templates)
    if not changed:
        return
    titles: dict[str, str] = {}
    try:
        rows = await templates_dal.get_templates_by_ids([names.template_id(template) for template in changed])
        titles = {str(row["id"]): row["name"] for row in rows}
    except Exception as exc:
        logger.warning("Documents are kept without the names of their templates: %s", type(exc).__name__)
    for template in changed:
        await asyncio.to_thread(names.keep_as_document, template, titles.get(names.template_id(template)) or "document")


async def download_templates_to_shared(
    template_ids: list[str],
) -> list[dict[str, Any]]:
    """Put template files that are not there into the shared volume and return metadata with local filenames.

    The tools open each as ``template_{id}.{ext}``, which gives the run a copy of its own.
    The file of a template never changes: another file is another template.
    """
    if not template_ids:
        return []

    rows = await templates_dal.get_templates_by_ids(template_ids)
    results: list[dict[str, Any]] = []

    for row in rows:
        template_id = str(row.get("id", ""))
        file_type = row.get("file_type", "pptx")
        storage_path = row.get("storage_path", "")
        local_filename = ""  # a palette has no file

        if storage_path:
            local_filename = sanitize_filename(f"template_{template_id}.{file_type}")
            try:
                original = names.original(local_filename)
                if not await asyncio.to_thread(names.renew, original):
                    file_bytes = await storage_dal.download_file(storage_path)
                    await asyncio.to_thread(names.put, original, file_bytes)
            except Exception as exc:
                logger.warning(
                    "Failed to download template '%s' to shared volume: %s",
                    template_id, type(exc).__name__,
                )
                local_filename = ""

        row["local_filename"] = local_filename
        results.append(row)

    return results
