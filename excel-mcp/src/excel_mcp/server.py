"""FastMCP server exposing intent-based Excel workbook tools.

Tools accept business-level parameters (column names, operation goals)
rather than cell coordinates.  Python handles all range detection,
formula construction, and coordinate math.
"""

from __future__ import annotations

import logging
from typing import Any

import anyio
from mcp.server.fastmcp import FastMCP

from excel_mcp.schemas import (
    AddColumnAggregationInput,
    ApplyCorporateBrandingInput,
    AutoFormatColumnTypesInput,
    ConvertToExcelTableInput,
    CreateWorkbookInput,
    DeduplicateRecordsInput,
    GeneratePeriodComparisonInput,
    MapRelatedDataInput,
    PivotTableInput,
    ProtectFormulasAndHeadersInput,
    SheetDefinition,
    SummarizeStructureForAgentInput,
    SyncDataTableInput,
    ValidateWorkbookIntegrityInput,
)
from excel_mcp import workbook_manager
from excel_mcp.designer import workbook
from excel_mcp.designer.plan import describe

_logger = logging.getLogger(__name__)

mcp = FastMCP("excel-mcp")


# ===================================================================
# Designed workbooks: the model writes a plan, and the program draws it
# ===================================================================

# To change one of the largest workbooks takes up to 300 MB, and the container has 1 GB. More at once would not be quicker,
# as Python works on one at a time.
_DRAWING = anyio.CapacityLimiter(2)


@mcp.tool(description=describe())
async def design_workbook(
    filename: str,
    title: str,
    language: str,
    sheets: list[dict[str, Any]],
    theme: dict[str, Any] | None = None,
) -> list[str]:
    return await anyio.to_thread.run_sync(workbook.design_workbook, filename, title, language, sheets, theme, limiter=_DRAWING)


@mcp.tool(description=f"""Change a workbook that design_workbook made. Read it first with read_workbook_plan.

changes is a list of:
{workbook.describe_changes()}
All numbers mean the sheets, rows and places as they were before this call. The answer tells what is gone and
the numbers of the blocks now: use those for the next call. The whole workbook is drawn again, with the same look.
What somebody typed into inputs and tables since is kept. A workbook with other changes by hand, such as a new formula or sheet, is
refused, so that their work is not lost. Colours and widths changed by hand are drawn anew: say so to the user.""")
async def revise_workbook(filename: str, changes: list[dict[str, Any]]) -> list[str]:
    return await anyio.to_thread.run_sync(workbook.revise_workbook, filename, changes, limiter=_DRAWING)


@mcp.tool()
async def read_workbook_plan(filename: str) -> str:
    """Read the plan of a workbook that design_workbook made: title, language, theme and each sheet by its number.

    Use it before revise_workbook.
    """
    return await anyio.to_thread.run_sync(workbook.read_workbook_plan, filename, limiter=_DRAWING)


# ===================================================================
# Kept as-is (already intent-level)
# ===================================================================

@mcp.tool()
async def create_workbook(
    filename: str,
    sheets: list[dict[str, Any]] | None = None,
) -> str:
    """Create a new Excel workbook (.xlsx) with one or more sheets.

    Each sheet can define column headers, data types for validation,
    and rows of data.

    Args:
        filename: Output filename ending in .xlsx (e.g. 'report.xlsx').
        sheets: List of sheet definitions. If omitted, a single empty
            'Sheet1' is created. Each dict should have:
            - name (str): Sheet name (max 31 chars).
            - columns (list[dict], optional): Column definitions with
              'name' (str) and 'col_type' (str: string|integer|float|
              boolean|date|datetime). If omitted, headers are inferred
              from data keys.
            - data (list[dict], optional): Rows as dicts mapping column
              name to value.

    Returns:
        Success message with filename, sheet summary, and a row mapping.
    """
    parsed_sheets = [SheetDefinition(**s) for s in sheets] if sheets else None
    inp = CreateWorkbookInput(
        filename=filename,
        sheets=parsed_sheets,
    )
    return workbook_manager.create_workbook(inp)


@mcp.tool()
async def create_pivot_table(
    filename: str,
    source_sheet: str,
    target_sheet: str,
    rows: list[str],
    values: str,
    columns: list[str] | None = None,
    agg_func: str = "sum",
) -> str:
    """Create a pivot table from source data and write it to a new sheet.

    Reads data from source_sheet, aggregates it using pandas, and writes
    the result to target_sheet (created or replaced if it already exists).

    Args:
        filename: Existing .xlsx filename (e.g. 'report.xlsx').
        source_sheet: Sheet containing the source data.
        target_sheet: Sheet name for the pivot output. If it already
            exists it will be replaced.
        rows: Column names to group by (row labels in the pivot).
            At least one is required.
        values: Column name whose values are aggregated.
        columns: Optional column names for crosstab-style headers.
        agg_func: Aggregation function. One of 'sum' (default),
            'mean', 'count', 'min', 'max'.

    Returns:
        Summary of the pivot table dimensions and aggregation used.
    """
    inp = PivotTableInput(
        filename=filename,
        source_sheet=source_sheet,
        target_sheet=target_sheet,
        rows=rows,
        columns=columns or [],
        values=values,
        agg_func=agg_func,
    )
    return workbook_manager.create_pivot_table(inp)


# ===================================================================
# 1. Data Ingestion & Transformation
# ===================================================================

@mcp.tool()
async def sync_data_table(
    filename: str,
    sheet_name: str,
    data: list[dict[str, Any]],
    mode: str = "replace",
    primary_key: str | None = None,
) -> str:
    """Replace or append a full dataset to a named sheet.

    Handles column mapping automatically using fuzzy header matching.
    Creates the file or sheet if they don't exist yet.

    Args:
        filename: Target .xlsx filename (created if it doesn't exist).
        sheet_name: Target sheet name (created if it doesn't exist).
        data: Rows as list of dicts mapping column names to values.
        mode: 'replace' clears existing data first; 'append' adds
            rows below existing data. Defaults to 'replace'.
        primary_key: Optional column name for future upsert logic.

    Returns:
        Summary of rows synced and mode used.
    """
    inp = SyncDataTableInput(
        filename=filename,
        sheet_name=sheet_name,
        data=data,
        mode=mode,
        primary_key=primary_key,
    )
    return workbook_manager.sync_data_table(inp)


@mcp.tool()
async def convert_to_excel_table(
    filename: str,
    sheet_name: str,
    table_name: str | None = None,
) -> str:
    """Wrap a sheet's data in an official Excel Table (ListObject).

    Excel Tables make formulas more readable (e.g. =SUM(Table1[Sales])
    instead of =SUM(C2:C50)) and enable auto-filters and structured
    references.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Sheet containing the data to convert.
        table_name: Name for the table object. Auto-generated if omitted.

    Returns:
        Confirmation with table name and range.
    """
    inp = ConvertToExcelTableInput(
        filename=filename,
        sheet_name=sheet_name,
        table_name=table_name,
    )
    return workbook_manager.convert_to_excel_table(inp)


@mcp.tool()
async def deduplicate_records(
    filename: str,
    sheet_name: str,
    key_columns: list[str],
    keep: str = "first",
) -> str:
    """Remove duplicate rows based on specific key columns.

    Uses fuzzy column name matching so exact header spelling is not
    required.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Sheet to deduplicate.
        key_columns: Column names to check for duplicates
            (e.g. ['Email'] or ['OrderID', 'ProductSKU']).
        keep: Which duplicate to keep: 'first' (default) or 'last'.

    Returns:
        Summary with count of removed duplicates and remaining rows.
    """
    inp = DeduplicateRecordsInput(
        filename=filename,
        sheet_name=sheet_name,
        key_columns=key_columns,
        keep=keep,
    )
    return workbook_manager.deduplicate_records(inp)


# ===================================================================
# 2. Business Intelligence & Analytics
# ===================================================================

@mcp.tool()
async def add_column_aggregation(
    filename: str,
    sheet_name: str,
    column_name: str,
    operation: str,
    label: str | None = None,
) -> str:
    """Add an aggregation formula (SUM, AVERAGE, etc.) below a column.

    Finds the column by name (fuzzy-matched), detects the last data
    row, and writes the formula in the next empty row. No cell
    coordinates needed.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Target sheet name.
        column_name: Column header to aggregate (e.g. 'Revenue',
            'Total Sales'). Fuzzy-matched against actual headers.
        operation: One of 'sum', 'mean', 'count', 'min', 'max',
            or 'median'.
        label: Optional label for the aggregation row (appears in
            the first column). Defaults to the operation name.

    Returns:
        Confirmation with the formula written and its cell location.
    """
    inp = AddColumnAggregationInput(
        filename=filename,
        sheet_name=sheet_name,
        column_name=column_name,
        operation=operation,
        label=label,
    )
    return workbook_manager.add_column_aggregation(inp)


@mcp.tool()
async def map_related_data(
    filename: str,
    source_sheet: str,
    target_sheet: str,
    join_key: str,
    source_column: str,
    target_column_name: str | None = None,
) -> str:
    """Bring a column from one sheet into another by joining on a shared key.

    Instead of manually constructing VLOOKUP formulas with cell
    coordinates, just specify the column names and the join key.
    Python resolves all ranges and writes IFERROR-wrapped VLOOKUP
    formulas automatically.

    Args:
        filename: Existing .xlsx filename.
        source_sheet: Sheet containing the lookup data.
        target_sheet: Sheet where the new column will be added.
        join_key: Column name present in BOTH sheets to match on
            (e.g. 'SKU', 'Employee ID').
        source_column: Column from source_sheet to bring over
            (e.g. 'Price', 'Department').
        target_column_name: Header for the new column in target_sheet.
            Defaults to source_column's name.

    Returns:
        Summary of formulas written and the join configuration.
    """
    inp = MapRelatedDataInput(
        filename=filename,
        source_sheet=source_sheet,
        target_sheet=target_sheet,
        join_key=join_key,
        source_column=source_column,
        target_column_name=target_column_name,
    )
    return workbook_manager.map_related_data(inp)


@mcp.tool()
async def generate_period_comparison(
    filename: str,
    sheet_name: str,
    column_a: str,
    column_b: str,
    output_column_name: str | None = None,
    method: str = "pct_change",
) -> str:
    """Generate a comparison column between two numeric columns.

    Calculates growth, variance, or ratio between two periods.
    Python handles all formula construction and formatting.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Target sheet name.
        column_a: Column header for the baseline/earlier period.
        column_b: Column header for the current/later period.
        output_column_name: Header for the new comparison column.
            Auto-generated if omitted.
        method: Comparison type:
            - 'pct_change' (default): (B-A)/A formatted as percentage
            - 'difference': B-A
            - 'ratio': B/A

    Returns:
        Summary of the comparison column created.
    """
    inp = GeneratePeriodComparisonInput(
        filename=filename,
        sheet_name=sheet_name,
        column_a=column_a,
        column_b=column_b,
        output_column_name=output_column_name,
        method=method,
    )
    return workbook_manager.generate_period_comparison(inp)


# ===================================================================
# 3. Professional Formatting & Protection
# ===================================================================

@mcp.tool()
async def apply_corporate_branding(
    filename: str,
    theme_name: str,
    company_name: str | None = None,
    disclaimer_text: str | None = None,
    sheet_name: str | None = None,
) -> str:
    """Apply a professional theme with optional company branding.

    Goes beyond basic theming by adding a company name header,
    disclaimer footer, and standardized formatting.

    Available themes: corporate_blue, modern_dark, financial_report,
    minimal_clean.

    Args:
        filename: Existing .xlsx filename.
        theme_name: Theme identifier (corporate_blue, modern_dark,
            financial_report, or minimal_clean).
        company_name: Company name displayed in a merged header row.
        disclaimer_text: Footer text appended below the data
            (e.g. "Confidential - Internal Use Only").
        sheet_name: Apply to a specific sheet. If omitted, applies
            to all sheets.

    Returns:
        Description of branding applied.
    """
    inp = ApplyCorporateBrandingInput(
        filename=filename,
        theme_name=theme_name,
        company_name=company_name,
        disclaimer_text=disclaimer_text,
        sheet_name=sheet_name,
    )
    return workbook_manager.apply_corporate_branding(inp)


@mcp.tool()
async def auto_format_column_types(
    filename: str,
    sheet_name: str | None = None,
) -> str:
    """Automatically detect and format columns based on their content.

    Scans column headers and sample values to apply the correct
    number format:
    - Columns with 'Price', 'Cost', 'Revenue', etc. -> currency (#,##0.00)
    - Columns with 'Rate', 'Percentage', '%', etc. -> percentage (0.00%)
    - Date columns -> YYYY-MM-DD

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Format a specific sheet. If omitted, formats all.

    Returns:
        Summary of columns auto-formatted.
    """
    inp = AutoFormatColumnTypesInput(
        filename=filename,
        sheet_name=sheet_name,
    )
    return workbook_manager.auto_format_column_types(inp)


@mcp.tool()
async def protect_formulas_and_headers(
    filename: str,
    sheet_name: str | None = None,
    password: str | None = None,
) -> str:
    """Lock header row and formula cells, leaving data-entry cells editable.

    Critical for production workbooks shared with end users who should
    not accidentally overwrite formulas or headers.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Protect a specific sheet. If omitted, protects all.
        password: Optional password for the sheet protection.

    Returns:
        Summary of sheets protected.
    """
    inp = ProtectFormulasAndHeadersInput(
        filename=filename,
        sheet_name=sheet_name,
        password=password,
    )
    return workbook_manager.protect_formulas_and_headers(inp)


# ===================================================================
# 4. Validation & Quality Control
# ===================================================================

@mcp.tool()
async def validate_workbook_integrity(
    filename: str,
    sheet_name: str | None = None,
) -> str:
    """Check a workbook for errors and structural issues.

    Scans all cells for Excel errors (#REF!, #VALUE!, #N/A, #NAME?,
    #DIV/0!, etc.), detects empty columns, duplicate headers, and
    returns a human-readable report. Call this before delivering
    a workbook to verify correctness.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Validate a specific sheet. If omitted, validates all.

    Returns:
        Human-readable validation report with issues and statistics.
    """
    inp = ValidateWorkbookIntegrityInput(
        filename=filename,
        sheet_name=sheet_name,
    )
    return workbook_manager.validate_workbook_integrity(inp)


@mcp.tool()
async def summarize_structure_for_agent(
    filename: str,
    sheet_name: str | None = None,
) -> str:
    """Get a compact summary of workbook structure.

    Returns only the metadata needed for decision-making: sheet names,
    column headers with inferred types, and row counts. Designed to
    minimize token usage compared to a full inspection report.

    Use this as the first step when working with an existing file
    to understand its structure before performing operations.

    Args:
        filename: Existing .xlsx filename.
        sheet_name: Summarize a specific sheet. If omitted, summarizes all.

    Returns:
        Compact text summary of workbook structure.
    """
    inp = SummarizeStructureForAgentInput(
        filename=filename,
        sheet_name=sheet_name,
    )
    return workbook_manager.summarize_structure_for_agent(inp)
