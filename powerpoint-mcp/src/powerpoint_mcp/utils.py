"""Shared helpers: path validation and filename sanitization for .pptx files."""

from __future__ import annotations

import os
import re

WORKDIR = os.environ.get("PPTX_MCP_WORKDIR", "/workdir")

_SAFE_CHAR_RE = re.compile(r"[^\w._-]", re.UNICODE)


def sanitize_filename(filename: str, *, expected_ext: str = ".pptx") -> str:
    """Return a safe filename rooted in WORKDIR.

    Unsupported characters (e.g. ``&``, ``#``, spaces) are replaced with
    underscores so that LLM-generated names still produce a valid file.
    Raises ValueError only for empty names or wrong extension.
    """
    name = os.path.basename(filename.strip())
    if not name:
        raise ValueError("filename cannot be empty")

    stem, ext = os.path.splitext(name)
    stem = _SAFE_CHAR_RE.sub("_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")
    if not stem:
        raise ValueError("filename contains no usable characters")
    name = f"{stem}{ext}"

    if not name.lower().endswith(expected_ext):
        raise ValueError(f"filename must end with {expected_ext}")
    return name


def workdir_path(filename: str) -> str:
    """Return the absolute path inside the workdir for a sanitized filename."""
    return os.path.join(WORKDIR, filename)


def sanitize_image_path(image_path: str) -> str:
    """Validate and resolve an image path within the workdir.

    Raises ValueError for directory traversal or missing file.
    """
    name = os.path.basename(image_path.strip())
    if not name:
        raise ValueError("image_path cannot be empty")
    full = os.path.join(WORKDIR, name)
    if not os.path.isfile(full):
        raise FileNotFoundError(f"Image file '{name}' not found in workdir")
    return full
