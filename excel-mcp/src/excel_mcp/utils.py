"""Shared helpers: path validation, cell-range parsing, filename sanitization."""

from __future__ import annotations

import os
import re

WORKDIR = os.environ.get("EXCEL_MCP_WORKDIR", "/workdir")

_SAFE_CHAR_RE = re.compile(r"[^\w._-]", re.UNICODE)
_CELL_REF_RE = re.compile(r"^([A-Z]{1,3})(\d+)$", re.IGNORECASE)
_RANGE_RE = re.compile(
    r"^([A-Z]{1,3})(\d+):([A-Z]{1,3})(\d+)$", re.IGNORECASE,
)


def sanitize_filename(filename: str, *, expected_ext: str = ".xlsx") -> str:
    """Return a safe filename rooted in WORKDIR.

    Unsupported characters (e.g. ``&``, ``#``, spaces) are replaced with
    underscores so that LLM-generated names like ``P&L_Report.xlsx`` still
    produce a valid file.  Raises ValueError only for empty names or wrong
    extension.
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


def parse_cell_ref(ref: str) -> tuple[str, int]:
    """Parse 'A1' into (column_letter, row_number).

    Raises ValueError on bad format.
    """
    m = _CELL_REF_RE.match(ref.strip())
    if not m:
        raise ValueError(
            f"Invalid cell reference: {ref!r}. "
            f"Use 'A1' for a single cell or 'A1:C3' for a range. "
            f"Column-only references like 'A' or 'A:A' are NOT supported."
        )
    return m.group(1).upper(), int(m.group(2))


def parse_range(range_str: str) -> tuple[str, int, str, int]:
    """Parse 'A1:C3' into (start_col, start_row, end_col, end_row).

    Raises ValueError on bad format.
    """
    m = _RANGE_RE.match(range_str.strip())
    if not m:
        raise ValueError(
            f"Invalid cell range: {range_str!r}. "
            f"Use format 'A1:C3' (both corners must include row numbers)."
        )
    return (
        m.group(1).upper(),
        int(m.group(2)),
        m.group(3).upper(),
        int(m.group(4)),
    )


def col_letter_to_index(letter: str) -> int:
    """Convert column letter(s) to 1-based index (A=1, Z=26, AA=27)."""
    result = 0
    for ch in letter.upper():
        result = result * 26 + (ord(ch) - ord("A") + 1)
    return result


def index_to_col_letter(index: int) -> str:
    """Convert 1-based column index to letter(s) (1=A, 26=Z, 27=AA)."""
    result = []
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        result.append(chr(65 + remainder))
    return "".join(reversed(result))


def is_range(ref: str) -> bool:
    """Return True if *ref* looks like a cell range (e.g. 'A1:C3')."""
    return bool(_RANGE_RE.match(ref.strip()))


def iter_range_cells(range_str: str) -> list[tuple[str, int]]:
    """Expand a range like 'B2:D5' into [(col, row), ...] for every cell."""
    start_col, start_row, end_col, end_row = parse_range(range_str)
    start_idx = col_letter_to_index(start_col)
    end_idx = col_letter_to_index(end_col)
    cells: list[tuple[str, int]] = []
    for row in range(start_row, end_row + 1):
        for col_idx in range(start_idx, end_idx + 1):
            cells.append((index_to_col_letter(col_idx), row))
    return cells


def sanitize_image_path(image_path: str) -> str:
    """Return the path of a picture in the workdir. Folders in the name are dropped."""
    name = os.path.basename(image_path.strip())
    if not name:
        raise ValueError("image_path cannot be empty")
    full = os.path.join(WORKDIR, name)
    if not os.path.isfile(full) or os.path.islink(full):
        raise FileNotFoundError(f"Image file '{name}' not found in workdir")
    return full
