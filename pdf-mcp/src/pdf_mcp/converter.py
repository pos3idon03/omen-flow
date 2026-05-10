"""Core conversion logic: sends files to Gotenberg and saves PDF output."""

from __future__ import annotations

import logging
import os
from urllib.parse import unquote, urlparse

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from pdf_mcp.schemas import ConvertFileInput, ConvertUrlInput
from pdf_mcp.utils import (
    SUPPORTED_INPUT_EXTENSIONS,
    pdf_output_name,
    sanitize_filename,
    workdir_path,
)

logger = logging.getLogger(__name__)

GOTENBERG_URL = os.environ.get("GOTENBERG_URL", "http://gotenberg:3000")
GOTENBERG_CONVERT_PATH = "/forms/libreoffice/convert"

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


@retry(
    retry=retry_if_exception_type(
        (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError)
    ),
    wait=wait_exponential(multiplier=2, min=2, max=15),
    stop=stop_after_attempt(3),
    reraise=True,
)
async def _send_to_gotenberg(filename: str, file_bytes: bytes) -> bytes:
    """POST a file to Gotenberg's LibreOffice convert endpoint and return PDF bytes."""
    url = f"{GOTENBERG_URL}{GOTENBERG_CONVERT_PATH}"
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            url,
            files={"files": (filename, file_bytes)},
        )
        resp.raise_for_status()
        return resp.content


async def convert_local_file(inp: ConvertFileInput) -> str:
    """Read a local file from workdir, convert via Gotenberg, save PDF."""
    safe_name = sanitize_filename(inp.filename)
    source_path = workdir_path(safe_name)

    if not os.path.isfile(source_path):
        raise FileNotFoundError(
            f"File '{safe_name}' not found in workdir. "
            f"Make sure the file exists before converting."
        )

    with open(source_path, "rb") as f:
        file_bytes = f.read()

    logger.info("Converting '%s' (%d bytes) via Gotenberg", safe_name, len(file_bytes))

    pdf_bytes = await _send_to_gotenberg(safe_name, file_bytes)

    out_name = pdf_output_name(safe_name)
    out_path = workdir_path(out_name)
    with open(out_path, "wb") as f:
        f.write(pdf_bytes)

    logger.info("PDF saved: '%s' (%d bytes)", out_name, len(pdf_bytes))

    return (
        f"Successfully converted '{safe_name}' to PDF.\n"
        f"Output file: {out_name} ({len(pdf_bytes):,} bytes)\n"
        f"Use a download-link tool to share the file with the user."
    )


def _extract_filename_from_url(url: str) -> str:
    """Best-effort extraction of a filename from a URL path."""
    parsed = urlparse(url)
    path = unquote(parsed.path)
    basename = os.path.basename(path)
    if basename and "." in basename:
        return basename
    return ""


async def convert_from_url(inp: ConvertUrlInput) -> str:
    """Download a remote document, save to workdir, convert to PDF."""
    url = inp.url.strip()
    if not url:
        raise ValueError("url cannot be empty")

    remote_name = _extract_filename_from_url(url)
    if not remote_name:
        raise ValueError(
            "Could not determine the filename from the URL. "
            "Make sure the URL path ends with a .docx or .pptx filename."
        )

    ext = os.path.splitext(remote_name)[1].lower()
    if ext not in SUPPORTED_INPUT_EXTENSIONS:
        raise ValueError(
            f"URL points to an unsupported file type '{ext}'. "
            f"Allowed: {', '.join(sorted(SUPPORTED_INPUT_EXTENSIONS))}"
        )

    logger.info("Downloading '%s' from %s", remote_name, url)

    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()

        if len(resp.content) > MAX_DOWNLOAD_BYTES:
            raise ValueError(
                f"File exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB size limit."
            )

    safe_name = sanitize_filename(remote_name)
    local_path = workdir_path(safe_name)
    with open(local_path, "wb") as f:
        f.write(resp.content)

    logger.info("Downloaded '%s' (%d bytes)", safe_name, len(resp.content))

    file_input = ConvertFileInput(filename=safe_name)
    result = await convert_local_file(file_input)

    if inp.output_filename:
        desired = sanitize_filename(
            inp.output_filename, allowed_extensions=frozenset({".pdf"})
        )
        default_pdf = pdf_output_name(safe_name)
        src = workdir_path(default_pdf)
        dst = workdir_path(desired)
        if src != dst:
            os.rename(src, dst)
            result = result.replace(default_pdf, desired)

    return result
