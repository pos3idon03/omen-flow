"""Pydantic models for Excel MCP tool inputs and outputs."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ColumnType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"


class CellEditAction(str, Enum):
    SET_VALUE = "set_value"
    SET_FORMULA = "set_formula"
    SET_NUMBER_FORMAT = "set_number_format"
    MERGE = "merge"
    UNMERGE = "unmerge"
    SET_COLUMN_WIDTH = "set_column_width"
    SET_ROW_HEIGHT = "set_row_height"
    SET_FROZEN_ROWS = "set_frozen_rows"
    SET_FROZEN_COLUMNS = "set_frozen_columns"


class UpdateAction(str, Enum):
    APPEND = "append"
    UPDATE_ROW = "update_row"


class AggFunc(str, Enum):
    SUM = "sum"
    MEAN = "mean"
    COUNT = "count"
    MIN = "min"
    MAX = "max"


class AggOperation(str, Enum):
    SUM = "sum"
    MEAN = "mean"
    COUNT = "count"
    MIN = "min"
    MAX = "max"
    MEDIAN = "median"


class SyncMode(str, Enum):
    REPLACE = "replace"
    APPEND = "append"


class KeepStrategy(str, Enum):
    FIRST = "first"
    LAST = "last"


class ComparisonMethod(str, Enum):
    DIFFERENCE = "difference"
    PCT_CHANGE = "pct_change"
    RATIO = "ratio"


# ---------------------------------------------------------------------------
# create_workbook (kept as public — already intent-level)
# ---------------------------------------------------------------------------

class ColumnDefinition(BaseModel):
    name: str = Field(..., description="Column header name")
    col_type: ColumnType = Field(
        default=ColumnType.STRING,
        description="Expected data type for validation",
    )


class SheetDefinition(BaseModel):
    name: str = Field(..., min_length=1, description="Sheet name (max 31 chars, auto-truncated)")
    columns: list[ColumnDefinition] = Field(
        default_factory=list,
        description="Column definitions with names and types. If empty, headers are inferred from data keys.",
    )
    data: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Rows as list of dicts. Keys must match column names.",
    )

    @field_validator("name")
    @classmethod
    def _clean_sheet_name(cls, v: str) -> str:
        forbidden = set("\\/*?:[]")
        cleaned = "".join(c for c in v if c not in forbidden)
        if not cleaned:
            raise ValueError("Sheet name contains only forbidden characters")
        return cleaned[:31]


class CreateWorkbookInput(BaseModel):
    filename: str = Field(..., description="Output filename ending in .xlsx")
    sheets: list[SheetDefinition] | None = Field(
        default=None,
        description="Sheet definitions. If omitted, a single empty 'Sheet1' is created.",
    )

    @field_validator("sheets", mode="before")
    @classmethod
    def _default_sheets(cls, v: list[SheetDefinition] | None) -> list[SheetDefinition]:
        if not v:
            return [SheetDefinition(name="Sheet1")]
        return v


# ---------------------------------------------------------------------------
# Internal atomic models (used by private helpers, not exposed to MCP)
# ---------------------------------------------------------------------------

class RowUpdate(BaseModel):
    action: UpdateAction = Field(..., description="append or update_row")
    row_index: int | None = Field(
        default=None,
        description="1-based data row index (required for update_row, ignored for append)",
    )
    values: dict[str, Any] = Field(
        ..., description="Column-name -> value mapping",
    )


class UpdateWorkbookInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    updates: list[RowUpdate] = Field(
        ..., min_length=1, description="List of row operations",
    )


class CellEdit(BaseModel):
    cell: str = Field(
        default="",
        description="Cell reference like 'A1' or range like 'A1:C3'. Required for most actions.",
    )
    action: CellEditAction = Field(..., description="Type of edit")
    value: Any = Field(
        default=None,
        description="Value, formula string, number format string, width or height depending on action.",
    )


class EditCellsInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    edits: list[CellEdit] = Field(
        ..., min_length=1, description="List of cell-level operations",
    )


class VlookupInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    target_sheet: str = Field(..., description="Sheet where the VLOOKUP formula is written")
    target_cell: str = Field(
        ...,
        description="Cell or range (e.g. 'E2' or 'E2:E50') where formulas are placed. "
        "Ranges fill down with row-relative lookup references.",
    )
    lookup_cell: str = Field(
        ...,
        description="Cell reference for the lookup value (e.g. 'A2'). "
        "When target_cell is a range, this is adjusted per row.",
    )
    table_sheet: str = Field(..., description="Sheet containing the lookup table")
    table_range: str = Field(
        ...,
        description="Range of the lookup table (e.g. 'A1:D100'). "
        "The first column of this range is the lookup column.",
    )
    return_column: int = Field(
        ..., ge=1,
        description="1-based column index within table_range to return",
    )
    exact_match: bool = Field(
        default=True,
        description="True for exact match (0), False for approximate match (1)",
    )


class ApplyThemeInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    theme_name: str = Field(
        ...,
        description="Theme identifier: corporate_blue, modern_dark, financial_report, or minimal_clean",
    )
    sheet_name: str | None = Field(
        default=None,
        description="Apply to a specific sheet. If omitted, applies to all sheets.",
    )


class InspectWorkbookInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str | None = Field(
        default=None,
        description="Inspect a specific sheet. If omitted, inspects all sheets.",
    )


class PivotTableInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    source_sheet: str = Field(..., description="Sheet to read source data from")
    target_sheet: str = Field(
        ...,
        description="Sheet name for pivot output (created or replaced)",
    )
    rows: list[str] = Field(
        ..., min_length=1,
        description="Column names to use as row labels (group-by fields)",
    )
    columns: list[str] = Field(
        default_factory=list,
        description="Optional column names for crosstab-style pivot headers",
    )
    values: str = Field(..., description="Column name to aggregate")
    agg_func: AggFunc = Field(
        default=AggFunc.SUM,
        description="Aggregation function: sum, mean, count, min, or max",
    )


# ---------------------------------------------------------------------------
# Inspection report structures (used by both inspect and validate)
# ---------------------------------------------------------------------------

class ColumnInfo(BaseModel):
    name: str
    inferred_type: str
    sample_values: list[Any]
    empty_count: int = 0


class SheetReport(BaseModel):
    name: str
    row_count: int
    column_count: int
    columns: list[ColumnInfo]
    sample_rows: list[dict[str, Any]]
    formula_cells: dict[str, str] = Field(
        default_factory=dict,
        description="Cell ref -> formula string",
    )
    merged_cells: list[str] = Field(default_factory=list)
    frozen_panes: str | None = None
    has_theme: bool = False


class ValidationIssue(BaseModel):
    sheet: str
    cell: str = ""
    issue: str


class InspectionReport(BaseModel):
    filename: str
    file_size_bytes: int
    sheet_names: list[str]
    sheets: list[SheetReport]
    validation_issues: list[ValidationIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Intent-based tool inputs
# ---------------------------------------------------------------------------

# -- 1. Data Ingestion & Transformation --

class SyncDataTableInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    data: list[dict[str, Any]] = Field(
        ..., min_length=1, description="Rows as list of dicts",
    )
    mode: SyncMode = Field(
        default=SyncMode.REPLACE,
        description="'replace' clears existing data and writes new; 'append' adds rows below existing data",
    )
    primary_key: str | None = Field(
        default=None,
        description="Column name to use as primary key for upsert logic in replace mode",
    )


class ConvertToExcelTableInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Sheet containing the data")
    table_name: str | None = Field(
        default=None,
        description="Name for the Excel Table object. Auto-generated if omitted.",
    )


class DeduplicateRecordsInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    key_columns: list[str] = Field(
        ..., min_length=1,
        description="Column names to check for duplicates",
    )
    keep: KeepStrategy = Field(
        default=KeepStrategy.FIRST,
        description="Which duplicate to keep: 'first' or 'last'",
    )


# -- 2. Business Intelligence & Analytics --

class AddColumnAggregationInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    column_name: str = Field(
        ..., description="Column header name to aggregate (fuzzy-matched)",
    )
    operation: AggOperation = Field(
        ..., description="Aggregation: sum, mean, count, min, max, or median",
    )
    label: str | None = Field(
        default=None,
        description="Label for the aggregation row in the first column. Defaults to operation name.",
    )


class MapRelatedDataInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    source_sheet: str = Field(
        ..., description="Sheet containing the lookup table",
    )
    target_sheet: str = Field(
        ..., description="Sheet where the mapped column will be written",
    )
    join_key: str = Field(
        ..., description="Column name present in both sheets to join on",
    )
    source_column: str = Field(
        ..., description="Column name in source_sheet whose values to bring over",
    )
    target_column_name: str | None = Field(
        default=None,
        description="Header for the new column in target_sheet. Defaults to source_column.",
    )


class GeneratePeriodComparisonInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str = Field(..., description="Target sheet name")
    column_a: str = Field(
        ..., description="Column header for the baseline/earlier period",
    )
    column_b: str = Field(
        ..., description="Column header for the current/later period",
    )
    output_column_name: str | None = Field(
        default=None,
        description="Header for the new comparison column. Auto-generated if omitted.",
    )
    method: ComparisonMethod = Field(
        default=ComparisonMethod.PCT_CHANGE,
        description="'difference' = B-A, 'pct_change' = (B-A)/A, 'ratio' = B/A",
    )


# -- 3. Professional Formatting & Protection --

class ApplyCorporateBrandingInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    theme_name: str = Field(
        ...,
        description="Theme identifier: corporate_blue, modern_dark, financial_report, or minimal_clean",
    )
    company_name: str | None = Field(
        default=None,
        description="Company name to display in header area",
    )
    disclaimer_text: str | None = Field(
        default=None,
        description="Disclaimer or footer text appended below the data",
    )
    sheet_name: str | None = Field(
        default=None,
        description="Apply to a specific sheet. If omitted, applies to all.",
    )


class AutoFormatColumnTypesInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str | None = Field(
        default=None,
        description="Format a specific sheet. If omitted, formats all sheets.",
    )


class ProtectFormulasAndHeadersInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str | None = Field(
        default=None,
        description="Protect a specific sheet. If omitted, protects all sheets.",
    )
    password: str | None = Field(
        default=None,
        description="Optional password for sheet protection",
    )


# -- 4. Validation & Quality Control --

class ValidateWorkbookIntegrityInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str | None = Field(
        default=None,
        description="Validate a specific sheet. If omitted, validates all.",
    )


class SummarizeStructureForAgentInput(BaseModel):
    filename: str = Field(..., description="Existing .xlsx filename")
    sheet_name: str | None = Field(
        default=None,
        description="Summarize a specific sheet. If omitted, summarizes all.",
    )
