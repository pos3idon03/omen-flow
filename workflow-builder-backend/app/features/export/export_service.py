"""Markdown-to-document conversion via Pandoc (runs locally in the backend image)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Literal

import pypandoc

from app.dal import storage_dal
from app.features.auth.context import AuthContext
from app.features.export import safe_document
from app.features.shared_files import whose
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
    "docx": "document",
    "html": "html",
    "pdf": "pdf",
    "pptx": "powerpoint",
}

_SAFE_FILENAME_RE = re.compile(r"^[\w._-]+$", re.UNICODE)

# The one of the package, also where the system has another: see requirements.txt.
_PANDOC = str(Path(pypandoc.__file__).with_name("files") / "pandoc")

_PANDOC_TIMEOUT = int(os.environ.get("PANDOC_TIMEOUT", "60"))

_MAX_IMAGES = 30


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


async def _run(*command: str) -> None:
    """Run one program to its end, or end it when it takes too long."""
    proc = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=_PANDOC_TIMEOUT)
    except asyncio.TimeoutError:
        raise RuntimeError("The document could not be made in time.") from None
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        # It can name files of this server and hold text of the document.
        logger.error("Conversion failed: program=%s exit=%d chars=%d", command[0], proc.returncode, len(stderr))
        raise RuntimeError("The document could not be made.")


async def _own_image(url: str, ctx: AuthContext) -> str | None:
    """A file of the app's storage as a data URI, if this person may read it. The address only says which file it is."""
    path = storage_dal.extract_storage_path_from_signed_url(url)
    if not path:
        return None
    try:
        await whose.require(path, ctx)
        data = await storage_dal.download_file(path)
    except Exception as exc:
        logger.info("An image was left out of a document: %s", type(exc).__name__)
        return None
    return safe_document.data_uri(data)


async def _images_for(urls: list[str], ctx: AuthContext) -> dict[str, str]:
    """The images that go into a document for this person: address -> data URI. No other server is asked for one."""
    found = {url: safe_document.inline_image(url) for url in urls if url.startswith("data:")}
    stored = [url for url in urls if url not in found][:_MAX_IMAGES]
    found |= zip(stored, await asyncio.gather(*(_own_image(url, ctx) for url in stored)), strict=True)
    return {url: image for url, image in found.items() if image}


async def convert_markdown(
    markdown: str,
    fmt: ExportFormat,
    reference_doc: str | None = None,
    *,
    ctx: AuthContext,
) -> bytes:
    """Convert markdown content to the target format for this person, returning raw bytes.

    Whoever wrote the text, a person or a model: the document opens no file of this
    server and no address, neither here nor at the one who reads it.
    """
    if not markdown.strip():
        raise ValueError("Markdown content cannot be empty")

    with tempfile.TemporaryDirectory() as tmp:
        input_path = os.path.join(tmp, "input.md")
        output_path = os.path.join(tmp, f"output.{fmt}")

        with open(input_path, "w", encoding="utf-8") as f:
            f.write(markdown)

        # What Pandoc understood of the text is cleaned, not the text: there are too many ways to write an image.
        tree_path = os.path.join(tmp, "tree.json")
        await _run(_PANDOC, "--sandbox", input_path, "-f", "markdown", "-t", "json", "-o", tree_path)
        with open(tree_path, encoding="utf-8") as f:
            tree = json.load(f)
        images = await _images_for(safe_document.image_addresses(tree), ctx)
        with open(tree_path, "w", encoding="utf-8") as f:
            json.dump(safe_document.clean(tree, images), f)

        # A PDF takes two steps, because Pandoc leaves its sandbox to make one.
        page_path = os.path.join(tmp, "page.html")
        pandoc = [_PANDOC, "--sandbox", "-f", "json", tree_path, "-o", page_path if fmt == "pdf" else output_path]
        if fmt in ("html", "pdf"):
            pandoc.append("--standalone")
        elif fmt == "docx" and reference_doc:
            pandoc.append(f"--reference-doc={reference_doc}")
        await _run(*pandoc)
        if fmt == "pdf":
            await _run(sys.executable, "-m", "weasyprint", "--allowed-protocols", "data", page_path, output_path)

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
    *,
    ctx: AuthContext,
) -> dict[str, str]:
    """Convert markdown and upload the result for this person, returning signed URL (for the browser) + filename."""
    folder = f"{whose.folder_of_person(ctx.user_id)}/exports/{_STORAGE_FOLDERS[fmt]}"
    safe_name = _sanitize_filename(filename, fmt)
    file_bytes = await convert_markdown(markdown, fmt, reference_doc, ctx=ctx)
    content_type = _MIME_TYPES[fmt]

    result = await storage_dal.upload_file(
        file_bytes, safe_name, content_type, folder=folder,
    )
    signed_url = result.get("signed_url", "")
    if not signed_url:
        raise RuntimeError("Storage returned no signed URL after upload")

    logger.info("Exported a text as %s (%d bytes) and uploaded it to the storage", fmt, len(file_bytes))
    return {"signed_url": storage_dal.for_browser(signed_url), "filename": safe_name}
