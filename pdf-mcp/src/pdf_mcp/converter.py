"""Core conversion logic: sends files to Gotenberg and saves PDF output."""

from __future__ import annotations

import logging
import os

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from pdf_mcp.schemas import ConvertFileInput
from pdf_mcp.utils import (
    pdf_output_name,
    sanitize_filename,
    workdir_path,
)

logger = logging.getLogger(__name__)

GOTENBERG_URL = os.environ.get("GOTENBERG_URL", "http://gotenberg:3000")
GOTENBERG_CONVERT_PATH = "/forms/libreoffice/convert"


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
