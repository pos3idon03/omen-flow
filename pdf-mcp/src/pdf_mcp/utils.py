"""Shared helpers: path validation and filename sanitization for PDF conversion."""

from __future__ import annotations

import os
import re

WORKDIR = os.environ.get("PDF_MCP_WORKDIR", "/workdir")

_SAFE_CHAR_RE = re.compile(r"[^\w._-]", re.UNICODE)

SUPPORTED_INPUT_EXTENSIONS = frozenset({".docx", ".pptx"})


def sanitize_filename(
    filename: str,
    *,
    allowed_extensions: frozenset[str] | None = None,
) -> str:
    """Return a safe basename after sanitizing characters and validating extension.

    Unsupported characters (e.g. ``&``, ``#``, spaces) are replaced with
    underscores so that LLM-generated names still produce a valid file.
    Raises ValueError only for empty names or unsupported extension.
    """
    if allowed_extensions is None:
        allowed_extensions = SUPPORTED_INPUT_EXTENSIONS

    name = os.path.basename(filename.strip())
    if not name:
        raise ValueError("filename cannot be empty")

    stem, ext = os.path.splitext(name)
    stem = _SAFE_CHAR_RE.sub("_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")
    if not stem:
        raise ValueError("filename contains no usable characters")
    name = f"{stem}{ext}"

    if ext.lower() not in allowed_extensions:
        raise ValueError(
            f"unsupported file extension '{ext}'. "
            f"Allowed: {', '.join(sorted(allowed_extensions))}"
        )
    return name


def workdir_path(filename: str) -> str:
    """Return the absolute path inside the workdir for a sanitized filename."""
    return os.path.join(WORKDIR, filename)


def pdf_output_name(source_filename: str) -> str:
    """Derive the PDF output filename from a source filename (e.g. report.docx -> report.pdf)."""
    stem = os.path.splitext(source_filename)[0]
    return f"{stem}.pdf"


def sanitize_image_path(image_path: str) -> str:
    """Return the path of a picture in the workdir. Folders in the name are dropped."""
    name = os.path.basename(image_path.strip())
    if not name:
        raise ValueError("image_path cannot be empty")
    full = workdir_path(name)
    if not os.path.isfile(full) or os.path.islink(full):
        raise FileNotFoundError(f"Image file '{name}' not found in workdir")
    return full
