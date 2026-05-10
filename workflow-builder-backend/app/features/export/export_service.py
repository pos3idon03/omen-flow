"""Markdown-to-document conversion via Pandoc (runs locally in the backend image)."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import uuid
from typing import Literal

from app.dal import storage_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

ExportFormat = Literal["docx", "html", "pdf", "pptx"]

_MIME_TYPES: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

_STORAGE_FOLDERS: dict[str, str] = {
    "docx": "exports/document",
    "html": "exports/html",
    "pdf": "exports/pdf",
    "pptx": "exports/powerpoint",
}

_SAFE_FILENAME_RE = re.compile(r"^[\w._-]+$", re.UNICODE)

_PANDOC_TIMEOUT = int(os.environ.get("PANDOC_TIMEOUT", "60"))


def _sanitize_filename(name: str | None, fmt: ExportFormat) -> str:
    if not name or not name.strip():
        return f"export_{uuid.uuid4().hex[:8]}.{fmt}"
    name = name.strip()
    if "/" in name or "\\" in name or ".." in name:
        return f"export_{uuid.uuid4().hex[:8]}.{fmt}"
    if not name.lower().endswith(f".{fmt}"):
        name = f"{name}.{fmt}"
    if not _SAFE_FILENAME_RE.fullmatch(name.rsplit(".", 1)[0]):
        return f"export_{uuid.uuid4().hex[:8]}.{fmt}"
    return name


def _build_pandoc_args(
    input_path: str,
    output_path: str,
    fmt: ExportFormat,
    reference_doc: str | None = None,
) -> list[str]:
    args = ["pandoc", input_path, "-o", output_path]
    if fmt == "html":
        args.append("--standalone")
    elif fmt == "pdf":
        args.extend(["--pdf-engine=weasyprint"])
    elif fmt == "docx" and reference_doc:
        args.append(f"--reference-doc={reference_doc}")
    return args


async def convert_markdown(
    markdown: str,
    fmt: ExportFormat,
    filename: str | None = None,
    reference_doc: str | None = None,
) -> bytes:
    """Convert markdown content to the target format, returning raw bytes."""
    if not markdown.strip():
        raise ValueError("Markdown content cannot be empty")

    safe_name = _sanitize_filename(filename, fmt)

    with tempfile.TemporaryDirectory() as tmp:
        input_path = os.path.join(tmp, "input.md")
        output_path = os.path.join(tmp, safe_name)

        with open(input_path, "w", encoding="utf-8") as f:
            f.write(markdown)

        args = _build_pandoc_args(input_path, output_path, fmt, reference_doc)

        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=_PANDOC_TIMEOUT,
        )

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            logger.error("Pandoc conversion failed (exit %d): %s", proc.returncode, err)
            raise RuntimeError(f"Pandoc conversion failed: {err or 'unknown error'}")

        with open(output_path, "rb") as f:
            return f.read()


def assemble_conversation_markdown(
    messages: list[dict[str, str]],
) -> str:
    """Assemble a list of {role, content} messages into a single markdown document."""
    parts: list[str] = []
    for msg in messages:
        role = msg.get("role", "unknown").capitalize()
        content = msg.get("content", "").strip()
        if not content:
            continue
        parts.append(f"## {role}\n\n{content}")
    return "\n\n---\n\n".join(parts)


async def export_and_upload(
    markdown: str,
    fmt: ExportFormat,
    filename: str | None = None,
    reference_doc: str | None = None,
) -> dict[str, str]:
    """Convert markdown and upload result to storage, returning signed URL + filename."""
    safe_name = _sanitize_filename(filename, fmt)
    file_bytes = await convert_markdown(markdown, fmt, safe_name, reference_doc)
    content_type = _MIME_TYPES[fmt]
    folder = _STORAGE_FOLDERS[fmt]

    result = await storage_dal.upload_file(
        file_bytes, safe_name, content_type, folder=folder,
    )
    signed_url = result.get("signed_url", "")
    if not signed_url:
        raise RuntimeError("Storage returned no signed URL after upload")

    logger.info("Exported '%s' (%s, %d bytes) and uploaded to storage", safe_name, fmt, len(file_bytes))
    return {"signed_url": signed_url, "filename": safe_name}
