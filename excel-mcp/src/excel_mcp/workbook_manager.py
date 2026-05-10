"""Core Excel engine -- stateless functions that operate on .xlsx files.

Every public function receives a filename, opens the workbook, performs
its operation, and saves.  No in-memory workbook cache is kept.

Public functions are *intent-based*: the agent supplies column names and
business goals; Python handles all coordinate math, range detection,
and formula construction.

The former atomic tools (edit_cells, vlookup, update_workbook) are kept
as private helpers prefixed with ``_`` for internal reuse.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from datetime import date, datetime
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.worksheet import Worksheet

from excel_mcp.schemas import (
    AddColumnAggregationInput,
    AggOperation,
    ApplyCorporateBrandingInput,
    ApplyThemeInput,
    AutoFormatColumnTypesInput,
    CellEdit,
    CellEditAction,
    ColumnDefinition,
    ColumnInfo,
    ColumnType,
    ComparisonMethod,
    ConvertToExcelTableInput,
    CreateWorkbookInput,
    DeduplicateRecordsInput,
    EditCellsInput,
    GeneratePeriodComparisonInput,
    InspectionReport,
    InspectWorkbookInput,
    MapRelatedDataInput,
    PivotTableInput,
    ProtectFormulasAndHeadersInput,
    RowUpdate,
    SheetDefinition,
    SheetReport,
    SummarizeStructureForAgentInput,
    SyncDataTableInput,
    SyncMode,
    UpdateAction,
    UpdateWorkbookInput,
    ValidateWorkbookIntegrityInput,
    ValidationIssue,
    VlookupInput,
)
from excel_mcp.themes import get_theme
from excel_mcp.utils import (
    col_letter_to_index,
    index_to_col_letter,
    is_range,
    iter_range_cells,
    parse_cell_ref,
    parse_range,
    sanitize_filename,
    workdir_path,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Key normalization helpers (handle LLM inconsistencies)
# ---------------------------------------------------------------------------

def _normalize_key(key: str) -> str:
    """Normalize a column name for fuzzy matching."""
    nfkd = unicodedata.normalize("NFKD", key)
    stripped = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn")
    lowered = stripped.lower()
    return re.sub(r"[_\s]+", " ", lowered).strip()


def _build_key_map(
    headers: list[str], row_data: dict[str, Any],
) -> dict[str, str]:
    """Map each header to the best-matching key in *row_data*."""
    mapping: dict[str, str] = {}
    norm_lookup: dict[str, str] = {
        _normalize_key(k): k for k in row_data
    }
    for header in headers:
        if header in row_data:
            mapping[header] = header
        else:
            norm_header = _normalize_key(header)
            matched_key = norm_lookup.get(norm_header)
            if matched_key is not None:
                mapping[header] = matched_key
    return mapping


def _find_column_index(
    headers: dict[str, int], column_name: str,
) -> tuple[str, int]:
    """Resolve a column name to (exact_header, col_index) using fuzzy matching.

    Raises ValueError when the column cannot be found.
    """
    if column_name in headers:
        return column_name, headers[column_name]
    norm_target = _normalize_key(column_name)
    for h, idx in headers.items():
        if _normalize_key(h) == norm_target:
            return h, idx
    available = list(headers.keys())
    raise ValueError(
        f"Column '{column_name}' not found. Available: {available}"
    )


# ---------------------------------------------------------------------------
# Type coercion helpers
# ---------------------------------------------------------------------------

_TYPE_COERCERS: dict[ColumnType, type | None] = {
    ColumnType.STRING: str,
    ColumnType.INTEGER: int,
    ColumnType.FLOAT: float,
    ColumnType.BOOLEAN: bool,
    ColumnType.DATE: None,
    ColumnType.DATETIME: None,
}


def _coerce_value(value: Any, col_type: ColumnType) -> Any:
    """Best-effort coercion.  Returns the original value on failure."""
    if value is None:
        return None
    if col_type in (ColumnType.DATE, ColumnType.DATETIME):
        if isinstance(value, (date, datetime)):
            return value
        if isinstance(value, str):
            for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%m/%d/%Y"):
                try:
                    dt = datetime.strptime(value, fmt)
                    return dt.date() if col_type == ColumnType.DATE else dt
                except ValueError:
                    continue
        return value
    coercer = _TYPE_COERCERS.get(col_type)
    if coercer is None:
        return value
    try:
        return coercer(value)
    except (ValueError, TypeError):
        return value


# ---------------------------------------------------------------------------
# Shared internal helpers
# ---------------------------------------------------------------------------

def _open_workbook(filename: str) -> tuple[str, str, openpyxl.Workbook]:
    """Sanitize filename, resolve path, open workbook. Returns (fname, path, wb)."""
    fname = sanitize_filename(filename)
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Workbook '{fname}' not found in workdir")
    wb = openpyxl.load_workbook(path)
    return fname, path, wb


def _get_sheet(wb: openpyxl.Workbook, sheet_name: str) -> Worksheet:
    """Get a worksheet by name, raising ValueError if not found."""
    if sheet_name not in wb.sheetnames:
        raise ValueError(
            f"Sheet '{sheet_name}' not found. Available: {wb.sheetnames}"
        )
    return wb[sheet_name]


def _detect_header_row(ws: Worksheet) -> int:
    """Detect the actual header row, skipping merged title/company-name rows.

    Returns the 1-based row number where column headers live.
    A row is considered a title/company row if it is part of a merged cell
    spanning the full width, or if only one non-empty cell exists in a row
    followed by a row with multiple non-empty cells.
    """
    max_col = ws.max_column or 1
    merged_rows: set[int] = set()
    for merged_range in ws.merged_cells.ranges:
        if (merged_range.min_col == 1
                and merged_range.max_col >= max_col
                and merged_range.min_row == merged_range.max_row):
            merged_rows.add(merged_range.min_row)

    for row_idx in range(1, min((ws.max_row or 1) + 1, 5)):
        if row_idx in merged_rows:
            continue
        non_empty = sum(
            1 for col_idx in range(1, max_col + 1)
            if ws.cell(row=row_idx, column=col_idx).value is not None
        )
        if non_empty >= 2 or (non_empty >= 1 and max_col == 1):
            return row_idx
    return 1


def _read_headers(ws: Worksheet, *, header_row: int | None = None) -> dict[str, int]:
    """Return {header_name: column_index} from the detected header row."""
    row = header_row if header_row is not None else _detect_header_row(ws)
    headers: dict[str, int] = {}
    for col_idx in range(1, ws.max_column + 1):
        val = ws.cell(row=row, column=col_idx).value
        if val is not None:
            headers[str(val)] = col_idx
    return headers


def _write_row(
    ws: Worksheet,
    row: int,
    headers: dict[str, int],
    values: dict[str, Any],
) -> None:
    norm_headers: dict[str, int] = {
        _normalize_key(k): v for k, v in headers.items()
    }
    for col_name, val in values.items():
        col_idx = headers.get(col_name)
        if col_idx is None:
            col_idx = norm_headers.get(_normalize_key(col_name))
        if col_idx is None:
            continue
        ws.cell(row=row, column=col_idx, value=val)


def _sheet_to_dataframe(ws: Worksheet) -> pd.DataFrame:
    """Read all data from a worksheet into a pandas DataFrame."""
    data = list(ws.iter_rows(min_row=1, values_only=True))
    if not data:
        return pd.DataFrame()
    headers = [str(h) if h is not None else f"col_{i}" for i, h in enumerate(data[0])]
    return pd.DataFrame(data[1:], columns=headers)


def _dataframe_to_sheet(ws: Worksheet, df: pd.DataFrame) -> None:
    """Write a DataFrame back to a worksheet, replacing all content."""
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column):
        for cell in row:
            cell.value = None

    for col_idx, header in enumerate(df.columns, start=1):
        ws.cell(row=1, column=col_idx, value=header)

    for row_idx, row_data in enumerate(df.itertuples(index=False), start=2):
        for col_idx, val in enumerate(row_data, start=1):
            cell_val = val
            if pd.isna(val):
                cell_val = None
            ws.cell(row=row_idx, column=col_idx, value=cell_val)


def _row_label(
    row_data: dict[str, Any],
    headers: list[str],
    key_map: dict[str, str] | None = None,
) -> str:
    """Build a concise label for a data row showing its first-column value."""
    if not headers:
        return str(row_data)
    km = key_map or _build_key_map(headers, row_data)
    first_data_key = km.get(headers[0])
    first_val = row_data.get(first_data_key, "") if first_data_key else ""
    other_vals: dict[str, Any] = {}
    for h in headers[1:]:
        dk = km.get(h)
        if dk is not None:
            v = row_data.get(dk)
            if v is not None:
                other_vals[h] = v
    parts = [str(first_val)] if first_val else ["(empty)"]
    for k, v in other_vals.items():
        parts.append(f"{k}={v}")
    return " | ".join(parts)


def _infer_type(values: list[Any]) -> str:
    """Infer the dominant data type from a column's values."""
    type_counts: dict[str, int] = {}
    for v in values:
        if v is None:
            continue
        if isinstance(v, bool):
            t = "boolean"
        elif isinstance(v, int):
            t = "integer"
        elif isinstance(v, float):
            t = "float"
        elif isinstance(v, datetime):
            t = "datetime"
        elif isinstance(v, date):
            t = "date"
        elif isinstance(v, str):
            if v.startswith("="):
                t = "formula"
            else:
                t = "string"
        else:
            t = "string"
        type_counts[t] = type_counts.get(t, 0) + 1

    if not type_counts:
        return "empty"
    return max(type_counts, key=lambda k: type_counts[k])


def _safe_serialize(value: Any) -> Any:
    """Convert a cell value to a JSON-safe type."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (int, float, bool, str)):
        return value
    return str(value)


# ---------------------------------------------------------------------------
# Private atomic helpers (formerly public tools)
# ---------------------------------------------------------------------------

def _update_workbook(inp: UpdateWorkbookInput) -> str:
    """Apply row-level updates (append / update_row) to an existing workbook."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    headers = _read_headers(ws)
    appended = 0
    updated = 0

    for upd in inp.updates:
        if upd.action == UpdateAction.APPEND:
            next_row = ws.max_row + 1
            _write_row(ws, next_row, headers, upd.values)
            appended += 1
        elif upd.action == UpdateAction.UPDATE_ROW:
            if upd.row_index is None:
                raise ValueError("row_index is required for update_row action")
            data_row = upd.row_index + 1
            if data_row < 2 or data_row > ws.max_row:
                raise ValueError(
                    f"row_index {upd.row_index} out of range "
                    f"(valid: 1..{ws.max_row - 1})"
                )
            _write_row(ws, data_row, headers, upd.values)
            updated += 1

    wb.save(path)
    parts: list[str] = []
    if appended:
        parts.append(f"{appended} row(s) appended")
    if updated:
        parts.append(f"{updated} row(s) updated")
    return f"Workbook '{fname}' sheet '{inp.sheet_name}': {', '.join(parts)}."


def _resolve_cells(
    cell_ref: str, cell_is_range: bool,
) -> list[tuple[str, int]]:
    """Return a list of (col_letter, row) tuples for a single ref or range."""
    if cell_is_range:
        return iter_range_cells(cell_ref)
    col, row = parse_cell_ref(cell_ref)
    return [(col, row)]


def _edit_cells(inp: EditCellsInput) -> str:
    """Fine-grained cell editing: values, formulas, formats, merges, sizing."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    summary_parts: list[str] = []

    for edit in inp.edits:
        action = edit.action
        cell_is_range = is_range(edit.cell)

        if action == CellEditAction.SET_VALUE:
            for col, row in _resolve_cells(edit.cell, cell_is_range):
                ref = f"{col}{row}"
                ws[ref].value = edit.value
            summary_parts.append(f"{edit.cell}={edit.value!r}")

        elif action == CellEditAction.SET_FORMULA:
            formula = str(edit.value)
            if not formula.startswith("="):
                formula = f"={formula}"
            for col, row in _resolve_cells(edit.cell, cell_is_range):
                ref = f"{col}{row}"
                ws[ref].value = formula
            summary_parts.append(f"{edit.cell} formula")

        elif action == CellEditAction.SET_NUMBER_FORMAT:
            fmt = str(edit.value)
            for col, row in _resolve_cells(edit.cell, cell_is_range):
                ref = f"{col}{row}"
                ws[ref].number_format = fmt
            summary_parts.append(f"{edit.cell} fmt={edit.value}")

        elif action == CellEditAction.MERGE:
            ws.merge_cells(edit.cell)
            summary_parts.append(f"merge {edit.cell}")

        elif action == CellEditAction.UNMERGE:
            ws.unmerge_cells(edit.cell)
            summary_parts.append(f"unmerge {edit.cell}")

        elif action == CellEditAction.SET_COLUMN_WIDTH:
            width = float(edit.value)
            for col_letter, _ in _resolve_cells(edit.cell, cell_is_range):
                ws.column_dimensions[col_letter].width = width
            summary_parts.append(f"{edit.cell} width={edit.value}")

        elif action == CellEditAction.SET_ROW_HEIGHT:
            height = float(edit.value)
            for _, row_num in _resolve_cells(edit.cell, cell_is_range):
                ws.row_dimensions[row_num].height = height
            summary_parts.append(f"{edit.cell} height={edit.value}")

        elif action == CellEditAction.SET_FROZEN_ROWS:
            n = int(edit.value)
            ws.freeze_panes = f"A{n + 1}" if n > 0 else None
            summary_parts.append(f"frozen_rows={n}")

        elif action == CellEditAction.SET_FROZEN_COLUMNS:
            n = int(edit.value)
            ws.freeze_panes = f"{get_column_letter(n + 1)}1" if n > 0 else None
            summary_parts.append(f"frozen_cols={n}")

    wb.save(path)
    return (
        f"Edited {len(inp.edits)} cell(s) in '{fname}' sheet "
        f"'{inp.sheet_name}': {'; '.join(summary_parts)}."
    )


def _make_absolute_range(sheet_name: str, range_str: str) -> str:
    """Build an absolute cross-sheet range like ``'Sheet1'!$A$1:$D$100``."""
    start_col, start_row, end_col, end_row = parse_range(range_str)
    safe_name = f"'{sheet_name}'" if " " in sheet_name or "'" in sheet_name else sheet_name
    return f"{safe_name}!${start_col}${start_row}:${end_col}${end_row}"


def _vlookup(inp: VlookupInput) -> str:
    """Write VLOOKUP formulas into one or more cells."""
    fname, path, wb = _open_workbook(inp.filename)

    for sn in (inp.target_sheet, inp.table_sheet):
        _get_sheet(wb, sn)

    ws: Worksheet = wb[inp.target_sheet]
    abs_table = _make_absolute_range(inp.table_sheet, inp.table_range)
    match_type = 0 if inp.exact_match else 1

    lookup_col, lookup_row = parse_cell_ref(inp.lookup_cell)

    if is_range(inp.target_cell):
        start_col, start_row, end_col, end_row = parse_range(inp.target_cell)
        target_col = start_col
        rows = list(range(start_row, end_row + 1))
    else:
        target_col, target_row = parse_cell_ref(inp.target_cell)
        rows = [target_row]

    count = 0
    for i, row in enumerate(rows):
        current_lookup_row = lookup_row + i
        formula = (
            f"=VLOOKUP({lookup_col}{current_lookup_row},"
            f"{abs_table},{inp.return_column},{match_type})"
        )
        ws[f"{target_col}{row}"].value = formula
        count += 1

    wb.save(path)
    cell_desc = inp.target_cell if is_range(inp.target_cell) else f"{target_col}{rows[0]}"
    return (
        f"Wrote {count} VLOOKUP formula(s) in '{fname}' sheet "
        f"'{inp.target_sheet}' at {cell_desc}."
    )


def _is_aggregation_row(ws: Worksheet, row_idx: int, max_col: int) -> bool:
    """Check if a row contains aggregation formulas (SUM, AVERAGE, etc.)."""
    agg_funcs = {"SUM(", "AVERAGE(", "COUNTA(", "MIN(", "MAX(", "MEDIAN(", "COUNT("}
    for col_idx in range(1, max_col + 1):
        val = ws.cell(row=row_idx, column=col_idx).value
        if isinstance(val, str) and val.startswith("="):
            upper_val = val.upper()
            if any(fn in upper_val for fn in agg_funcs):
                return True
    return False


def _apply_theme_to_sheet(ws: Worksheet, theme: Any) -> None:
    """Style a single worksheet according to the theme."""
    max_col = ws.max_column or 1
    max_row = ws.max_row or 1

    header_row = _detect_header_row(ws)

    for col_idx in range(1, max_col + 1):
        cell = ws.cell(row=header_row, column=col_idx)
        cell.font = theme.header_font
        cell.fill = theme.header_fill
        cell.alignment = theme.header_alignment
        cell.border = theme.header_border

    first_data_row = header_row + 1
    for row_idx in range(first_data_row, max_row + 1):
        is_agg = _is_aggregation_row(ws, row_idx, max_col)
        is_alt = (row_idx - first_data_row) % 2 == 1

        for col_idx in range(1, max_col + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            if is_agg:
                cell.font = Font(
                    name=theme.body_font.name or "Calibri",
                    size=theme.body_font.size,
                    bold=True,
                    color=theme.body_font.color,
                )
                cell.fill = PatternFill(
                    start_color="E8E8E8", end_color="E8E8E8", fill_type="solid",
                )
                cell.border = Border(
                    top=Side(style="thin", color="333333"),
                    bottom=Side(style="double", color="333333"),
                    left=theme.body_border.left,
                    right=theme.body_border.right,
                )
                cell.alignment = theme.body_alignment
            else:
                cell.font = theme.body_font
                cell.alignment = theme.body_alignment
                cell.border = theme.body_border
                if is_alt:
                    cell.fill = theme.alt_row_fill

    for col_idx in range(1, max_col + 1):
        max_len = 0
        col_letter = get_column_letter(col_idx)
        for row_idx in range(1, max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        adjusted_width = min(max(max_len + 4, 10), 60)
        ws.column_dimensions[col_letter].width = adjusted_width

    if theme.freeze_panes:
        freeze_row = header_row + 1
        ws.freeze_panes = f"A{freeze_row}"

    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.print_title_rows = f"{header_row}:{header_row}"


def _inspect_sheet(
    ws: Worksheet,
    sheet_name: str,
    issues: list[ValidationIssue],
) -> SheetReport:
    """Build inspection report for a single sheet."""
    max_row = ws.max_row or 0
    max_col = ws.max_column or 0
    data_rows = max(max_row - 1, 0)

    headers: list[str] = []
    seen_headers: set[str] = set()
    for col_idx in range(1, max_col + 1):
        val = ws.cell(row=1, column=col_idx).value
        h = str(val) if val is not None else ""
        if h and h in seen_headers:
            issues.append(ValidationIssue(
                sheet=sheet_name,
                cell=f"{get_column_letter(col_idx)}1",
                issue=f"Duplicate header: '{h}'",
            ))
        seen_headers.add(h)
        headers.append(h)

    columns_info: list[ColumnInfo] = []
    for col_idx, header in enumerate(headers, start=1):
        col_values: list[Any] = []
        empty_count = 0
        for row_idx in range(2, max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is None or (isinstance(val, str) and not val.strip()):
                empty_count += 1
            col_values.append(val)

        inferred = _infer_type(col_values)
        sample = col_values[:5]
        columns_info.append(ColumnInfo(
            name=header,
            inferred_type=inferred,
            sample_values=[_safe_serialize(v) for v in sample],
            empty_count=empty_count,
        ))

        if empty_count == data_rows and data_rows > 0:
            issues.append(ValidationIssue(
                sheet=sheet_name,
                cell=f"{get_column_letter(col_idx)}",
                issue=f"Column '{header}' is entirely empty",
            ))

    sample_rows: list[dict[str, Any]] = []
    for row_idx in range(2, min(max_row + 1, 7)):
        row_dict: dict[str, Any] = {}
        for col_idx, header in enumerate(headers, start=1):
            row_dict[header] = _safe_serialize(
                ws.cell(row=row_idx, column=col_idx).value,
            )
        sample_rows.append(row_dict)

    formula_cells: dict[str, str] = {}
    for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col):
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                coord = f"{get_column_letter(cell.column)}{cell.row}"
                formula_cells[coord] = cell.value

    merged = [str(m) for m in ws.merged_cells.ranges]
    frozen = str(ws.freeze_panes) if ws.freeze_panes else None

    has_theme = False
    if max_col > 0:
        h_cell = ws.cell(row=1, column=1)
        if h_cell.fill and h_cell.fill.start_color and h_cell.fill.start_color.rgb not in (None, "00000000"):
            has_theme = True

    return SheetReport(
        name=sheet_name,
        row_count=data_rows,
        column_count=max_col,
        columns=columns_info,
        sample_rows=sample_rows,
        formula_cells=formula_cells,
        merged_cells=merged,
        frozen_panes=frozen,
        has_theme=has_theme,
    )


# ===================================================================
# PUBLIC INTENT-BASED TOOLS
# ===================================================================


# ---------------------------------------------------------------------------
# create_workbook (kept public -- already intent-level)
# ---------------------------------------------------------------------------

def create_workbook(inp: CreateWorkbookInput) -> str:
    """Create a new .xlsx workbook and write it to the workdir."""
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)

    wb = openpyxl.Workbook()
    default_sheet = wb.active
    if default_sheet is not None:
        wb.remove(default_sheet)

    sheet_summaries: list[str] = []

    for sheet_def in inp.sheets:
        ws = wb.create_sheet(title=sheet_def.name)
        col_defs = sheet_def.columns
        headers: list[str] = [c.name for c in col_defs] if col_defs else []

        if not headers and sheet_def.data:
            headers = list(sheet_def.data[0].keys())

        type_map: dict[str, ColumnType] = {}
        if col_defs:
            type_map = {c.name: c.col_type for c in col_defs}

        for col_idx, header in enumerate(headers, start=1):
            ws.cell(row=1, column=col_idx, value=header)

        row_map_lines: list[str] = []
        for row_idx, row_data in enumerate(sheet_def.data, start=2):
            key_map = _build_key_map(headers, row_data)
            for col_idx, header in enumerate(headers, start=1):
                data_key = key_map.get(header)
                raw = row_data.get(data_key) if data_key else None
                ct = type_map.get(header)
                cell_value = _coerce_value(raw, ct) if ct is not None else raw
                ws.cell(row=row_idx, column=col_idx, value=cell_value)
            label = _row_label(row_data, headers, key_map)
            row_map_lines.append(f"  Row {row_idx}: {label}")

        sheet_summaries.append(
            f"Sheet '{sheet_def.name}' ({len(sheet_def.data)} data rows, "
            f"headers in row 1: {headers}):\n" + "\n".join(row_map_lines)
        )

    wb.save(path)
    sheet_names = [s.name for s in inp.sheets]
    total_rows = sum(len(s.data) for s in inp.sheets)
    summary = (
        f"Workbook '{fname}' created with {len(sheet_names)} sheet(s). "
        f"Total data rows: {total_rows}.\n\n"
        "Row mapping (use these row numbers for edit_cells formulas):\n"
        + "\n".join(sheet_summaries)
    )
    return summary


# ---------------------------------------------------------------------------
# create_pivot_table (kept public -- already intent-level)
# ---------------------------------------------------------------------------

def create_pivot_table(inp: PivotTableInput) -> str:
    """Create a pivot table from a source sheet and write it to a target sheet."""
    fname, path, wb = _open_workbook(inp.filename)
    ws_source = _get_sheet(wb, inp.source_sheet)
    df = _sheet_to_dataframe(ws_source)
    if df.empty:
        raise ValueError(f"Source sheet '{inp.source_sheet}' has no data")

    missing = [c for c in inp.rows + inp.columns + [inp.values] if c not in df.columns]
    if missing:
        raise ValueError(
            f"Column(s) not found in source sheet: {missing}. "
            f"Available: {list(df.columns)}"
        )

    for col in [inp.values]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    pivot = pd.pivot_table(
        df,
        index=inp.rows,
        columns=inp.columns or None,
        values=inp.values,
        aggfunc=inp.agg_func.value,
    )

    if inp.target_sheet in wb.sheetnames:
        del wb[inp.target_sheet]

    ws_target = wb.create_sheet(title=inp.target_sheet)

    if isinstance(pivot.columns, pd.MultiIndex):
        flat_cols = [" / ".join(str(x) for x in col) for col in pivot.columns]
    else:
        flat_cols = [str(c) for c in pivot.columns]

    if isinstance(pivot.index, pd.MultiIndex):
        index_names = list(pivot.index.names)
    else:
        index_names = [str(pivot.index.name or inp.rows[0])]

    all_headers = index_names + flat_cols
    for col_idx, header in enumerate(all_headers, start=1):
        ws_target.cell(row=1, column=col_idx, value=header)

    for row_offset, idx_val in enumerate(pivot.index, start=2):
        if not isinstance(idx_val, tuple):
            idx_val = (idx_val,)
        for ci, v in enumerate(idx_val, start=1):
            ws_target.cell(row=row_offset, column=ci, value=_safe_serialize(v))
        for ci, col in enumerate(pivot.columns, start=len(index_names) + 1):
            val = pivot.iloc[row_offset - 2, ci - len(index_names) - 1]
            if pd.isna(val):
                val = None
            ws_target.cell(row=row_offset, column=ci, value=val)

    wb.save(path)
    return (
        f"Pivot table written to '{fname}' sheet '{inp.target_sheet}': "
        f"{len(pivot)} rows x {len(pivot.columns)} value columns "
        f"(agg={inp.agg_func.value}, grouped by {inp.rows}"
        f"{', columns=' + str(inp.columns) if inp.columns else ''})."
    )


# ---------------------------------------------------------------------------
# 1. Data Ingestion & Transformation
# ---------------------------------------------------------------------------

def sync_data_table(inp: SyncDataTableInput) -> str:
    """Replace or append a full dataset to a named sheet."""
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)

    if not os.path.isfile(path):
        wb = openpyxl.Workbook()
        default_sheet = wb.active
        if default_sheet is not None:
            wb.remove(default_sheet)
        ws = wb.create_sheet(title=inp.sheet_name)
        headers_list = list(inp.data[0].keys())
        for col_idx, h in enumerate(headers_list, start=1):
            ws.cell(row=1, column=col_idx, value=h)
        wb.save(path)
        wb = openpyxl.load_workbook(path)
    else:
        wb = openpyxl.load_workbook(path)

    if inp.sheet_name not in wb.sheetnames:
        ws = wb.create_sheet(title=inp.sheet_name)
        headers_list = list(inp.data[0].keys())
        for col_idx, h in enumerate(headers_list, start=1):
            ws.cell(row=1, column=col_idx, value=h)
    else:
        ws = wb[inp.sheet_name]

    headers = _read_headers(ws)

    if inp.mode == SyncMode.REPLACE:
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=ws.max_column):
            for cell in row:
                cell.value = None
        start_row = 2
    else:
        start_row = ws.max_row + 1

    row_count = 0
    for i, row_data in enumerate(inp.data):
        _write_row(ws, start_row + i, headers, row_data)
        row_count += 1

    wb.save(path)
    action = "replaced" if inp.mode == SyncMode.REPLACE else "appended"
    return (
        f"Synced {row_count} row(s) to '{fname}' sheet '{inp.sheet_name}' "
        f"(mode={action})."
    )


def convert_to_excel_table(inp: ConvertToExcelTableInput) -> str:
    """Wrap a sheet's data range in an official Excel Table (ListObject)."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    max_row = ws.max_row or 1
    max_col = ws.max_column or 1

    if max_row < 2:
        raise ValueError(
            f"Sheet '{inp.sheet_name}' has no data rows to convert"
        )

    start_ref = "A1"
    end_ref = f"{get_column_letter(max_col)}{max_row}"
    table_ref = f"{start_ref}:{end_ref}"

    table_name = inp.table_name or f"Table_{inp.sheet_name.replace(' ', '_')}"
    table_name = re.sub(r"[^A-Za-z0-9_]", "_", table_name)

    existing_names = {t.name for t in ws.tables.values()} if hasattr(ws, 'tables') else set()
    if table_name in existing_names:
        table_name = f"{table_name}_{max_row}"

    tab = Table(displayName=table_name, ref=table_ref)
    style = TableStyleInfo(
        name="TableStyleMedium9",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    tab.tableStyleInfo = style
    ws.add_table(tab)

    wb.save(path)
    return (
        f"Converted data in '{fname}' sheet '{inp.sheet_name}' to "
        f"Excel Table '{table_name}' ({table_ref}, {max_row - 1} data rows)."
    )


def deduplicate_records(inp: DeduplicateRecordsInput) -> str:
    """Remove duplicate rows based on specified key columns."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    df = _sheet_to_dataframe(ws)
    if df.empty:
        raise ValueError(f"Sheet '{inp.sheet_name}' has no data")

    missing = [c for c in inp.key_columns if c not in df.columns]
    if missing:
        norm_cols = {_normalize_key(c): c for c in df.columns}
        resolved: list[str] = []
        still_missing: list[str] = []
        for kc in inp.key_columns:
            if kc in df.columns:
                resolved.append(kc)
            else:
                match = norm_cols.get(_normalize_key(kc))
                if match:
                    resolved.append(match)
                else:
                    still_missing.append(kc)
        if still_missing:
            raise ValueError(
                f"Key column(s) not found: {still_missing}. "
                f"Available: {list(df.columns)}"
            )
        key_columns = resolved
    else:
        key_columns = inp.key_columns

    before = len(df)
    df = df.drop_duplicates(subset=key_columns, keep=inp.keep.value)
    after = len(df)
    removed = before - after

    _dataframe_to_sheet(ws, df)

    wb.save(path)
    return (
        f"Deduplicated '{fname}' sheet '{inp.sheet_name}': "
        f"removed {removed} duplicate row(s) (kept={inp.keep.value}, "
        f"keys={key_columns}). {after} rows remaining."
    )


# ---------------------------------------------------------------------------
# 2. Business Intelligence & Analytics
# ---------------------------------------------------------------------------

_AGG_FORMULAS: dict[AggOperation, str] = {
    AggOperation.SUM: "SUM",
    AggOperation.MEAN: "AVERAGE",
    AggOperation.COUNT: "COUNTA",
    AggOperation.MIN: "MIN",
    AggOperation.MAX: "MAX",
    AggOperation.MEDIAN: "MEDIAN",
}


def _is_currency_column(header_name: str) -> bool:
    """Check if a column header suggests monetary/financial data."""
    norm = _normalize_key(header_name)
    words = set(norm.split())
    return bool(
        words & _CURRENCY_KEYWORDS
        or "€" in header_name
        or "$" in header_name
        or "£" in header_name
    )


def _apply_aggregation_row_style(
    ws: Worksheet,
    agg_row: int,
    col_start: int,
    col_end: int,
) -> None:
    """Apply distinct visual formatting to an aggregation/total row."""
    top_border = Border(
        top=Side(style="thin", color="333333"),
        bottom=Side(style="double", color="333333"),
    )
    agg_fill = PatternFill(
        start_color="E8E8E8", end_color="E8E8E8", fill_type="solid",
    )
    agg_font = Font(bold=True, size=10, name="Calibri")

    for col_idx in range(col_start, col_end + 1):
        cell = ws.cell(row=agg_row, column=col_idx)
        cell.font = agg_font
        cell.fill = agg_fill
        cell.border = top_border


def add_column_aggregation(inp: AddColumnAggregationInput) -> str:
    """Add an aggregation formula below a named column."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    header_row = _detect_header_row(ws)
    headers = _read_headers(ws, header_row=header_row)
    first_data_row = header_row + 1

    exact_name, col_idx = _find_column_index(headers, inp.column_name)
    col_letter = get_column_letter(col_idx)

    max_row = ws.max_row or 1
    if max_row < first_data_row:
        raise ValueError(f"Sheet '{inp.sheet_name}' has no data rows")

    last_data_row = max_row
    agg_row = last_data_row + 1
    func_name = _AGG_FORMULAS[inp.operation]
    formula = f"={func_name}({col_letter}{first_data_row}:{col_letter}{last_data_row})"
    ws.cell(row=agg_row, column=col_idx, value=formula)

    if _is_currency_column(exact_name):
        ws.cell(row=agg_row, column=col_idx).number_format = '#,##0.00'

    label = inp.label or inp.operation.value.capitalize()
    first_col_idx = min(headers.values()) if headers else 1
    if first_col_idx != col_idx:
        ws.cell(row=agg_row, column=first_col_idx, value=label)

    max_col = ws.max_column or 1
    _apply_aggregation_row_style(ws, agg_row, first_col_idx, max_col)

    wb.save(path)
    return (
        f"Added {inp.operation.value} aggregation for column '{exact_name}' "
        f"in '{fname}' sheet '{inp.sheet_name}' at row {agg_row}: {formula}"
    )


def map_related_data(inp: MapRelatedDataInput) -> str:
    """Join data from a source sheet into a target sheet using a shared key column."""
    fname, path, wb = _open_workbook(inp.filename)
    ws_source = _get_sheet(wb, inp.source_sheet)
    ws_target = _get_sheet(wb, inp.target_sheet)

    src_headers = _read_headers(ws_source)
    tgt_headers = _read_headers(ws_target)

    _, src_key_idx = _find_column_index(src_headers, inp.join_key)
    _, tgt_key_idx = _find_column_index(tgt_headers, inp.join_key)
    src_col_name, src_col_idx = _find_column_index(src_headers, inp.source_column)

    target_header = inp.target_column_name or src_col_name
    new_col_idx = (ws_target.max_column or 1) + 1
    ws_target.cell(row=1, column=new_col_idx, value=target_header)

    src_key_letter = get_column_letter(src_key_idx)
    src_col_letter = get_column_letter(src_col_idx)
    src_max_row = ws_source.max_row or 1
    tgt_key_letter = get_column_letter(tgt_key_idx)

    src_range = f"{src_key_letter}1:{src_col_letter}{src_max_row}"
    return_col_offset = src_col_idx - src_key_idx + 1

    safe_source = (
        f"'{inp.source_sheet}'" if " " in inp.source_sheet or "'" in inp.source_sheet
        else inp.source_sheet
    )
    abs_range = f"{safe_source}!${src_key_letter}$1:${src_col_letter}${src_max_row}"

    tgt_max_row = ws_target.max_row or 1
    formulas_written = 0
    for row in range(2, tgt_max_row + 1):
        lookup_ref = f"{tgt_key_letter}{row}"
        formula = (
            f"=IFERROR(VLOOKUP({lookup_ref},{abs_range},"
            f"{return_col_offset},FALSE),\"\")"
        )
        ws_target.cell(row=row, column=new_col_idx, value=formula)
        formulas_written += 1

    wb.save(path)
    return (
        f"Mapped '{src_col_name}' from '{inp.source_sheet}' into "
        f"'{inp.target_sheet}' as '{target_header}' in '{fname}'. "
        f"Wrote {formulas_written} VLOOKUP formula(s) joined on '{inp.join_key}'."
    )


def generate_period_comparison(inp: GeneratePeriodComparisonInput) -> str:
    """Generate a comparison column between two numeric columns."""
    fname, path, wb = _open_workbook(inp.filename)
    ws = _get_sheet(wb, inp.sheet_name)

    header_row = _detect_header_row(ws)
    headers = _read_headers(ws, header_row=header_row)

    name_a, idx_a = _find_column_index(headers, inp.column_a)
    name_b, idx_b = _find_column_index(headers, inp.column_b)

    letter_a = get_column_letter(idx_a)
    letter_b = get_column_letter(idx_b)

    default_names = {
        ComparisonMethod.DIFFERENCE: f"{name_b} - {name_a}",
        ComparisonMethod.PCT_CHANGE: f"{name_b} vs {name_a} (%)",
        ComparisonMethod.RATIO: f"{name_b} / {name_a}",
    }
    output_name = inp.output_column_name or default_names[inp.method]

    new_col_idx = (ws.max_column or 1) + 1
    ws.cell(row=header_row, column=new_col_idx, value=output_name)

    first_data_row = header_row + 1
    max_row = ws.max_row or 1
    formulas_written = 0
    for row in range(first_data_row, max_row + 1):
        ref_a = f"{letter_a}{row}"
        ref_b = f"{letter_b}{row}"

        if inp.method == ComparisonMethod.DIFFERENCE:
            formula = f"={ref_b}-{ref_a}"
        elif inp.method == ComparisonMethod.PCT_CHANGE:
            formula = f'=IFERROR(({ref_b}-{ref_a})/{ref_a},"")'
        elif inp.method == ComparisonMethod.RATIO:
            formula = f'=IFERROR({ref_b}/{ref_a},"")'
        else:
            formula = f"={ref_b}-{ref_a}"

        ws.cell(row=row, column=new_col_idx, value=formula)
        formulas_written += 1

    if inp.method == ComparisonMethod.PCT_CHANGE:
        for row in range(first_data_row, max_row + 1):
            ws.cell(row=row, column=new_col_idx).number_format = "0.00%"

    wb.save(path)
    return (
        f"Generated '{output_name}' column in '{fname}' sheet '{inp.sheet_name}'. "
        f"Method={inp.method.value}, wrote {formulas_written} formula(s) "
        f"comparing '{name_a}' vs '{name_b}'."
    )


# ---------------------------------------------------------------------------
# 3. Professional Formatting & Protection
# ---------------------------------------------------------------------------

def apply_corporate_branding(inp: ApplyCorporateBrandingInput) -> str:
    """Apply a professional theme with optional company branding and disclaimer."""
    fname, path, wb = _open_workbook(inp.filename)
    theme = get_theme(inp.theme_name)

    target_sheets: list[str] = (
        [inp.sheet_name] if inp.sheet_name else wb.sheetnames
    )
    for sn in target_sheets:
        _get_sheet(wb, sn)

    themed_count = 0
    for sn in target_sheets:
        ws: Worksheet = wb[sn]
        _apply_theme_to_sheet(ws, theme)

        max_col = ws.max_column or 1

        if inp.company_name:
            ws.insert_rows(1)
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
            title_cell = ws.cell(row=1, column=1)
            title_cell.value = inp.company_name
            title_cell.font = Font(
                name=theme.header_font.name or "Calibri",
                size=16, bold=True,
                color=theme.header_font.color,
            )
            title_cell.fill = theme.header_fill
            title_cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 36

        if inp.disclaimer_text:
            footer_row = (ws.max_row or 1) + 2
            ws.merge_cells(
                start_row=footer_row, start_column=1,
                end_row=footer_row, end_column=max_col,
            )
            footer_cell = ws.cell(row=footer_row, column=1)
            footer_cell.value = inp.disclaimer_text
            footer_cell.font = Font(
                name=theme.body_font.name or "Calibri",
                size=8, italic=True, color="888888",
            )
            footer_cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True,
            )

        themed_count += 1

    wb.save(path)
    extras: list[str] = []
    if inp.company_name:
        extras.append(f"company header '{inp.company_name}'")
    if inp.disclaimer_text:
        extras.append("disclaimer footer")
    extra_str = f" with {', '.join(extras)}" if extras else ""
    sheets_str = ", ".join(target_sheets)
    return (
        f"Theme '{theme.name}' applied to {themed_count} sheet(s) "
        f"({sheets_str}) in '{fname}'{extra_str}."
    )


_CURRENCY_KEYWORDS = frozenset({
    "price", "cost", "revenue", "amount", "total", "fee",
    "salary", "wage", "income", "expense", "budget", "profit",
    "loss", "balance", "payment", "charge", "discount", "tax",
    "τιμή", "κόστος", "ποσό", "σύνολο",
})
_PERCENT_KEYWORDS = frozenset({
    "rate", "percentage", "percent", "ratio", "margin",
    "growth", "yield", "return", "commission",
    "ποσοστό", "αναλογία",
})
_DATE_KEYWORDS = frozenset({
    "date", "day", "created", "updated", "timestamp", "expires",
    "deadline", "born", "ημερομηνία",
})


def _detect_currency_from_values(ws: Worksheet, col_idx: int, first_data_row: int, max_row: int) -> bool:
    """Check if column values look like monetary amounts (large numbers, no percentages)."""
    sample_vals = [
        ws.cell(row=r, column=col_idx).value
        for r in range(first_data_row, min(max_row + 1, first_data_row + 10))
    ]
    numeric = [v for v in sample_vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if len(numeric) < 2:
        return False
    return all(abs(v) >= 100 for v in numeric if v != 0)


def auto_format_column_types(inp: AutoFormatColumnTypesInput) -> str:
    """Scan column headers and apply appropriate number formats."""
    fname, path, wb = _open_workbook(inp.filename)

    target_sheets: list[str] = (
        [inp.sheet_name] if inp.sheet_name else wb.sheetnames
    )
    for sn in target_sheets:
        _get_sheet(wb, sn)

    total_formatted = 0

    for sn in target_sheets:
        ws: Worksheet = wb[sn]
        header_row = _detect_header_row(ws)
        headers = _read_headers(ws, header_row=header_row)
        first_data_row = header_row + 1
        max_row = ws.max_row or 1

        for header_name, col_idx in headers.items():
            norm = _normalize_key(header_name)
            words = set(norm.split())

            fmt: str | None = None
            if words & _PERCENT_KEYWORDS or "%" in header_name:
                fmt = '0.00%'
            elif (words & _CURRENCY_KEYWORDS
                  or "€" in header_name
                  or "$" in header_name
                  or "£" in header_name):
                fmt = '#,##0.00'
            elif words & _DATE_KEYWORDS:
                fmt = 'YYYY-MM-DD'
            else:
                sample_vals = [
                    ws.cell(row=r, column=col_idx).value
                    for r in range(first_data_row, min(max_row + 1, first_data_row + 10))
                ]
                non_null = [v for v in sample_vals if v is not None]
                if non_null and all(isinstance(v, (date, datetime)) for v in non_null):
                    fmt = 'YYYY-MM-DD'

            if fmt:
                for row in range(first_data_row, max_row + 1):
                    ws.cell(row=row, column=col_idx).number_format = fmt
                total_formatted += 1

    wb.save(path)
    sheets_str = ", ".join(target_sheets)
    return (
        f"Auto-formatted {total_formatted} column(s) across sheet(s) "
        f"({sheets_str}) in '{fname}'."
    )


def protect_formulas_and_headers(inp: ProtectFormulasAndHeadersInput) -> str:
    """Lock header row and formula cells, leaving data-entry cells editable."""
    fname, path, wb = _open_workbook(inp.filename)

    target_sheets: list[str] = (
        [inp.sheet_name] if inp.sheet_name else wb.sheetnames
    )
    for sn in target_sheets:
        _get_sheet(wb, sn)

    protected_count = 0
    for sn in target_sheets:
        ws: Worksheet = wb[sn]
        max_row = ws.max_row or 1
        max_col = ws.max_column or 1
        h_row = _detect_header_row(ws)

        unlocked = Protection(locked=False)
        locked = Protection(locked=True)

        for row in range(1, max_row + 1):
            for col in range(1, max_col + 1):
                cell = ws.cell(row=row, column=col)
                is_header = row <= h_row
                is_formula = isinstance(cell.value, str) and cell.value.startswith("=")
                if is_header or is_formula:
                    cell.protection = locked
                else:
                    cell.protection = unlocked

        ws.protection.sheet = True
        ws.protection.formatCells = False
        ws.protection.formatColumns = False
        ws.protection.sort = False
        ws.protection.autoFilter = False
        if inp.password:
            ws.protection.password = inp.password

        protected_count += 1

    wb.save(path)
    sheets_str = ", ".join(target_sheets)
    pwd_note = " (password-protected)" if inp.password else ""
    return (
        f"Protected {protected_count} sheet(s) ({sheets_str}) in '{fname}'{pwd_note}. "
        f"Headers and formula cells are locked; data-entry cells remain editable."
    )


# ---------------------------------------------------------------------------
# 4. Validation & Quality Control
# ---------------------------------------------------------------------------

_EXCEL_ERROR_PATTERNS = frozenset({
    "#REF!", "#VALUE!", "#N/A", "#NAME?", "#DIV/0!",
    "#NULL!", "#NUM!", "#GETTING_DATA", "#SPILL!",
})


def validate_workbook_integrity(inp: ValidateWorkbookIntegrityInput) -> str:
    """Scan workbook for errors, empty columns, and structural issues."""
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Workbook '{fname}' not found in workdir")

    wb = openpyxl.load_workbook(path, data_only=True)
    wb_formulas = openpyxl.load_workbook(path, data_only=False)

    target_sheets: list[str] = (
        [inp.sheet_name] if inp.sheet_name else wb.sheetnames
    )

    issues: list[dict[str, str]] = []
    stats: dict[str, dict[str, int]] = {}

    for sn in target_sheets:
        if sn not in wb.sheetnames:
            issues.append({"sheet": sn, "cell": "", "issue": f"Sheet '{sn}' not found"})
            continue

        ws_data = wb[sn]
        ws_formulas_sheet = wb_formulas[sn]
        max_row = ws_data.max_row or 0
        max_col = ws_data.max_column or 0
        data_rows = max(max_row - 1, 0)

        error_count = 0
        formula_count = 0
        empty_cols: list[str] = []

        for col_idx in range(1, max_col + 1):
            header = ws_data.cell(row=1, column=col_idx).value
            col_letter = get_column_letter(col_idx)
            all_empty = True

            for row_idx in range(2, max_row + 1):
                val = ws_data.cell(row=row_idx, column=col_idx).value
                formula_val = ws_formulas_sheet.cell(row=row_idx, column=col_idx).value

                if val is not None and str(val).strip():
                    all_empty = False

                if isinstance(formula_val, str) and formula_val.startswith("="):
                    formula_count += 1

                if val is not None and str(val).strip() in _EXCEL_ERROR_PATTERNS:
                    error_count += 1
                    issues.append({
                        "sheet": sn,
                        "cell": f"{col_letter}{row_idx}",
                        "issue": f"Excel error: {val}",
                    })

            if all_empty and data_rows > 0:
                empty_cols.append(str(header or col_letter))

        if empty_cols:
            issues.append({
                "sheet": sn,
                "cell": "",
                "issue": f"Entirely empty column(s): {', '.join(empty_cols)}",
            })

        seen: set[str] = set()
        for col_idx in range(1, max_col + 1):
            h = ws_data.cell(row=1, column=col_idx).value
            if h is not None:
                hs = str(h)
                if hs in seen:
                    issues.append({
                        "sheet": sn,
                        "cell": f"{get_column_letter(col_idx)}1",
                        "issue": f"Duplicate header: '{hs}'",
                    })
                seen.add(hs)

        stats[sn] = {
            "data_rows": data_rows,
            "columns": max_col,
            "formulas": formula_count,
            "errors": error_count,
        }

    lines: list[str] = [f"Validation report for '{fname}':"]
    for sn, st in stats.items():
        lines.append(
            f"  {sn}: {st['data_rows']} rows, {st['columns']} cols, "
            f"{st['formulas']} formulas, {st['errors']} error(s)"
        )

    if issues:
        lines.append(f"\n{len(issues)} issue(s) found:")
        for iss in issues:
            loc = f"[{iss['sheet']}]"
            if iss["cell"]:
                loc += f" {iss['cell']}"
            lines.append(f"  - {loc}: {iss['issue']}")
    else:
        lines.append("\nNo issues found. Workbook is clean.")

    return "\n".join(lines)


def summarize_structure_for_agent(inp: SummarizeStructureForAgentInput) -> str:
    """Return a compact text summary of workbook structure for LLM consumption."""
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Workbook '{fname}' not found in workdir")

    wb = openpyxl.load_workbook(path, data_only=False)

    target_sheets: list[str] = (
        [inp.sheet_name] if inp.sheet_name else wb.sheetnames
    )

    lines: list[str] = [
        f"Workbook: {fname} | Sheets: {len(wb.sheetnames)}"
    ]

    for sn in target_sheets:
        if sn not in wb.sheetnames:
            continue
        ws: Worksheet = wb[sn]
        max_row = ws.max_row or 0
        max_col = ws.max_column or 0
        data_rows = max(max_row - 1, 0)

        col_summaries: list[str] = []
        for col_idx in range(1, max_col + 1):
            header = ws.cell(row=1, column=col_idx).value
            if header is None:
                continue

            sample_vals = [
                ws.cell(row=r, column=col_idx).value
                for r in range(2, min(max_row + 1, 6))
            ]
            non_null = [v for v in sample_vals if v is not None]
            inferred = _infer_type(non_null) if non_null else "empty"
            col_summaries.append(f"{header} ({inferred})")

        lines.append(
            f"\n--- {sn} ({data_rows} rows, {max_col} cols) ---"
        )
        lines.append("Columns: " + " | ".join(col_summaries))

    return "\n".join(lines)
