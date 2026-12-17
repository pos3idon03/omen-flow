"""Shared helpers: path validation and filename sanitization for .pptx files."""

from __future__ import annotations

import os
import re
import zipfile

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


# Photos hardly grow when they are unpacked, so a file may hold many. XML grows a lot, and takes ten times its size as objects.
MAX_ENTRIES, MAX_UNPACKED, MAX_GROWTH = 10_000, 300 * 1024 * 1024, 40 * 1024 * 1024


def check_package(path: str) -> None:
    """Refuse a file that would fill the memory, before it is opened: python-pptx unpacks all of it."""
    name = os.path.basename(path)
    try:
        with zipfile.ZipFile(path) as package:
            entries = package.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as exc:
        raise ValueError(f'"{name}" cannot be opened as a PowerPoint file') from exc
    unpacked = sum(entry.file_size for entry in entries)
    if len(entries) > MAX_ENTRIES or unpacked > MAX_UNPACKED or unpacked - sum(entry.compress_size for entry in entries) > MAX_GROWTH:
        raise ValueError(f'"{name}" is too large when it is unpacked. Use a smaller file')


def sanitize_image_path(image_path: str) -> str:
    """Validate and resolve an image path within the workdir.

    Raises ValueError for directory traversal or missing file.
    """
    name = os.path.basename(image_path.strip())
    if not name:
        raise ValueError("image_path cannot be empty")
    full = os.path.join(WORKDIR, name)
    if not os.path.isfile(full) or os.path.islink(full):
        raise FileNotFoundError(f"Image file '{name}' not found in workdir")
    return full
