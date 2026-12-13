"""Markdown-to-document conversion via Pandoc (runs locally in the backend image)."""

from __future__ import annotations

import asyncio
import base64
import os
import re
import sys
import tempfile
import uuid
from typing import Literal

import httpx

from app.dal import storage_dal
from app.utils.image_upload import MARKDOWN_IMAGE_RE
from app.utils.logger import get_logger
from app.utils.url_validator import is_service_url_allowed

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

_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_IMAGE_TIMEOUT = 15.0
_MAX_IMAGES = 30
_MAX_IMAGE_SIZE = 10 * 1024 * 1024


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


async def _download_image(client: httpx.AsyncClient, url: str) -> str | None:
    """The image as a data URI. None when it may not be fetched or is none."""
    if not is_service_url_allowed(url):
        return None
    try:
        async with client.stream("GET", url) as response:
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if response.status_code != 200 or kind not in _IMAGE_TYPES:
                return None
            data = b""
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > _MAX_IMAGE_SIZE:
                    return None
    except httpx.HTTPError:
        return None
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


async def _embed_images(markdown: str) -> str:
    """Put the images of the text into it. One that cannot be had becomes a link: no presentation is made without its images."""
    urls = list(dict.fromkeys(match.group(1) for match in MARKDOWN_IMAGE_RE.finditer(markdown)))[:_MAX_IMAGES]
    async with httpx.AsyncClient(timeout=_IMAGE_TIMEOUT, follow_redirects=False) as client:
        found = dict(zip(urls, await asyncio.gather(*(_download_image(client, url) for url in urls))))

    def embed(match: re.Match[str]) -> str:
        data = found.get(match.group(1))
        return match.group(0).replace(f"({match.group(1)})", f"({data})") if data else match.group(0)[1:]

    return MARKDOWN_IMAGE_RE.sub(embed, markdown)


async def convert_markdown(
    markdown: str,
    fmt: ExportFormat,
    reference_doc: str | None = None,
) -> bytes:
    """Convert markdown content to the target format, returning raw bytes."""
    if not markdown.strip():
        raise ValueError("Markdown content cannot be empty")
    if fmt != "html":  # a browser fetches the images of a page itself
        markdown = await _embed_images(markdown)

    with tempfile.TemporaryDirectory() as tmp:
        input_path = os.path.join(tmp, "input.md")
        output_path = os.path.join(tmp, f"output.{fmt}")

        with open(input_path, "w", encoding="utf-8") as f:
            f.write(markdown)

        # Whoever wrote the text, a person or a model: it opens no file of this server and no address.
        # A PDF takes two steps, because Pandoc leaves its sandbox to make one.
        page_path = os.path.join(tmp, "page.html")
        pandoc = ["pandoc", "--sandbox", input_path, "-o", page_path if fmt == "pdf" else output_path]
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
) -> dict[str, str]:
    """Convert markdown and upload result to storage, returning signed URL + filename."""
    safe_name = _sanitize_filename(filename, fmt)
    file_bytes = await convert_markdown(markdown, fmt, reference_doc)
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
