"""LangChain tools that upload agent-created files from the shared volume to Supabase Storage
and return signed download URLs as markdown links."""

import asyncio
import contextvars
import os
from typing import Any

from langchain_core.tools import StructuredTool

from app.dal import storage_dal
from app.features.shared_files import names
from app.utils.config import (
    get_download_file_wait_base_seconds,
    get_download_file_wait_retries,
)
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_for_mcp

logger = get_logger(__name__)

MIME_MAP: dict[str, str] = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "excel": {".xlsx", ".xls"},
    "powerpoint": {".pptx", ".ppt"},
    "pdf": {".pdf"},
    "document": {".docx", ".doc"},
}


def _resolve_mime(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    return MIME_MAP.get(ext, "application/octet-stream")


def _resolve_category(filename: str, requested_category: str) -> str:
    """Return the correct category for *filename*, falling back to *requested_category*.

    If the file extension doesn't match the requested category, look up
    the correct one so that an LLM picking the wrong download tool still
    succeeds instead of raising a hard error.
    """
    ext = os.path.splitext(filename)[1].lower()
    allowed = CATEGORY_EXTENSIONS.get(requested_category, set())
    if ext in allowed:
        return requested_category

    for cat, extensions in CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            logger.warning(
                "File '%s' (ext '%s') routed to category '%s' but belongs to '%s'; auto-correcting.",
                filename, ext, requested_category, cat,
            )
            return cat

    supported = ", ".join(sorted(MIME_MAP.keys()))
    raise ValueError(
        f"File '{filename}' has unsupported extension '{ext}'. "
        f"Supported extensions: {supported}"
    )


async def _wait_for_file(path: str, safe_name: str) -> None:
    """Wait for a file to appear on the shared volume, retrying with exponential backoff."""
    if os.path.isfile(path):
        return

    max_retries = get_download_file_wait_retries()
    backoff_base = get_download_file_wait_base_seconds()

    for attempt in range(1, max_retries + 1):
        wait = backoff_base * (2 ** (attempt - 1))
        logger.warning(
            "File '%s' not found yet (attempt %d/%d), retrying in %.1fs",
            safe_name, attempt, max_retries, wait,
        )
        await asyncio.sleep(wait)
        if os.path.isfile(path):
            logger.info("File '%s' appeared after %d wait(s)", safe_name, attempt)
            return

    raise FileNotFoundError(
        f"File '{safe_name}' not found among the files of this conversation. "
        f"Make sure the file was created before requesting a download link."
    )


async def _upload_and_get_link(filename: str, category: str) -> str:
    """Read a file of this run from the shared volume, upload to Supabase, return a markdown link.

    It is gone from the volume then, except for the run's copy of an upload, which the
    agent may go on changing. The upload itself is never touched.
    """
    safe_name = sanitize_for_mcp(filename)
    category = _resolve_category(safe_name, category)

    path = await asyncio.to_thread(names.own_path, safe_name)
    await _wait_for_file(path, safe_name)

    with open(path, "rb") as f:
        file_bytes = f.read()

    keep = names.is_upload(safe_name)
    safe_name = names.shown_name(safe_name)
    content_type = _resolve_mime(safe_name)
    folder = f"agent-outputs/{category}"

    result = await storage_dal.upload_file(
        file_bytes, safe_name, content_type, folder=folder,
    )
    signed_url = result.get("signed_url", "")
    if not signed_url:
        raise RuntimeError(f"Supabase returned no signed URL for '{safe_name}'")

    logger.info("Uploaded agent output '%s' → %s", safe_name, folder)

    if keep:
        return f"[{safe_name}]({signed_url})"
    try:
        os.unlink(path)
        logger.info("Cleaned up shared-volume file '%s'", path)
    except OSError as exc:
        logger.warning("Failed to clean up shared-volume file '%s': %s", path, exc)

    return f"[{safe_name}]({signed_url})"


def _sync_upload(filename: str, category: str) -> str:
    """Synchronous wrapper so LangChain can call the tool from its executor."""
    loop = asyncio.get_event_loop()
    if loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            in_this_run = contextvars.copy_context().run
            future = pool.submit(in_this_run, asyncio.run, _upload_and_get_link(filename, category))
            return future.result()
    return loop.run_until_complete(_upload_and_get_link(filename, category))


def _make_tool(category: str, description: str) -> StructuredTool:
    def _run(filename: str) -> str:
        return _sync_upload(filename, category)

    async def _arun(filename: str) -> str:
        return await _upload_and_get_link(filename, category)

    return StructuredTool.from_function(
        func=_run,
        coroutine=_arun,
        name=f"get_{category}_download_link",
        description=description,
    )


def create_file_download_tools() -> list[Any]:
    """Return LangChain tools for uploading agent-created files and generating download links."""
    return [
        _make_tool(
            "excel",
            "Upload an Excel file (.xlsx/.xls) created by the excel tools to cloud storage "
            "and return a markdown download link. Input: the exact filename (e.g. 'report.xlsx').",
        ),
        _make_tool(
            "powerpoint",
            "Upload a PowerPoint file (.pptx/.ppt) to cloud storage and return a markdown "
            "download link. Input: the exact filename (e.g. 'presentation.pptx').",
        ),
        _make_tool(
            "pdf",
            "Upload a PDF file to cloud storage and return a markdown download link. "
            "Input: the exact filename (e.g. 'document.pdf').",
        ),
        _make_tool(
            "document",
            "Upload a Word document (.docx/.doc) to cloud storage and return a markdown "
            "download link. Input: the exact filename (e.g. 'report.docx').",
        ),
    ]
