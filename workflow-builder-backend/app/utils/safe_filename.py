"""Filename sanitization to prevent path traversal attacks.

All file-system operations that join a user-supplied filename with a
base directory should pass the filename through ``sanitize_filename``
first.  This strips directory components, null bytes, and optionally
enforces a strict character allowlist.
"""

import os
import re

_SAFE_CHARS_RE = re.compile(r"^[\w.\- ]+$", re.UNICODE)
_MCP_UNSAFE_CHAR_RE = re.compile(r"[^\w._-]", re.UNICODE)


MAX_FILENAME_LENGTH = 255  # bytes, as file systems count: a Greek letter is two, an emoji four
_MAX_EXTENSION_LENGTH = 32


def fit(name: str, most: int = MAX_FILENAME_LENGTH) -> str:
    """``name``, shortened before its ending to at most so many bytes: a file system refuses a longer one."""
    if len(name.encode("utf-8", "ignore")) <= most:
        return name
    stem, ext = os.path.splitext(name)
    ending = ext.encode("utf-8", "ignore")[:_MAX_EXTENSION_LENGTH]
    short = stem.encode("utf-8", "ignore")[:most - len(ending)]
    return short.decode("utf-8", "ignore") + ending.decode("utf-8", "ignore")


def sanitize_filename(filename: str, *, strict: bool = False) -> str:
    """Return a safe, single-component filename.

    Processing steps:
    1. Strip null bytes (can bypass naive path checks).
    2. Extract the basename -- removes any directory prefix including
       ``../`` traversal sequences.
    3. Strip leading/trailing whitespace and dots to prevent hidden-file
       creation or extension trickery.
    4. Reject empty results.
    5. When *strict* is True, reject filenames containing characters
       outside ``[\\w.\\- ]`` (word chars, dots, hyphens, spaces).

    Raises ``ValueError`` if the result is empty or (in strict mode)
    contains disallowed characters.
    """
    if not filename:
        raise ValueError("Filename cannot be empty")

    cleaned = filename.replace("\x00", "")

    cleaned = cleaned.replace("\\", "/")
    cleaned = os.path.basename(cleaned)

    cleaned = cleaned.strip().strip(".")

    if not cleaned.strip(" ."):
        raise ValueError(
            f"Filename '{filename}' resolves to an empty name after sanitization"
        )

    if strict and not _SAFE_CHARS_RE.fullmatch(cleaned):
        raise ValueError(
            f"Filename '{cleaned}' contains disallowed characters (strict mode)"
        )

    return fit(cleaned)


def sanitize_for_mcp(filename: str) -> str:
    """Sanitize a filename to match the MCP services' lookup convention.

    MCP servers (Word, PowerPoint, Excel) replace any character outside
    ``[\\w._-]`` (including spaces) with underscores and collapse runs of
    underscores.  Files copied to the shared volume must use this same
    transformation so that the MCP can find them by the sanitized name.

    Also strips null bytes, neutralises ``..`` traversal sequences, and
    caps the result at :data:`MAX_FILENAME_LENGTH` bytes.
    """
    if not filename:
        raise ValueError("Filename cannot be empty")

    cleaned = filename.replace("\x00", "").replace("\\", "/").strip()
    name = os.path.basename(cleaned)
    if not name:
        raise ValueError("Filename cannot be empty")

    stem, ext = os.path.splitext(name)
    stem = stem.strip(".")
    stem = _MCP_UNSAFE_CHAR_RE.sub("_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_.")  # without its colons, ":.:." would be ".."
    ext = ext.replace("\x00", "")
    if not stem:
        raise ValueError("Filename contains no usable characters after sanitization")

    return fit(f"{stem}{ext}")
