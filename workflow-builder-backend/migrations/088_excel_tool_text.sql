-- The instructions of the built-in Excel tools say that a refused workbook is corrected with a short
-- call, as in app/features/tools/instructions/excel_toolkit.json. 086 says why a migration does this.
-- One statement, safe to repeat; needs no outer transaction (migrate.sh wraps it in one). The
-- collected schema of deployment/scripts holds no rows, so it has no copy of this.
--
-- Only where it is still the text of 086, known by its md5, so a text that somebody edited stays.
UPDATE public.tools
SET instructions = $t$## Which Tool for Which Task

- **A new workbook**: ALWAYS `excel_design_workbook`. You write the plan of all sheets in one call, and the program draws a professional workbook. Its description says what a plan can hold.
- **A change to a workbook that `excel_design_workbook` made**: first `excel_read_workbook_plan`, then `excel_revise_workbook` with only what changes.
- **A new workbook from the data of a file that the user sent**: `excel_design_workbook` with the name of their .xlsx or .csv as `source_filename` of a table. Do not copy its rows. `excel_summarize_structure_for_agent` tells the columns of an .xlsx.
- **A file that the user sent and wants changed, a template, or a workbook that somebody changed by hand**: `excel_summarize_structure_for_agent`, then the other tools below.
- At the end give the user the link from `get_excel_download_link`.
- A number in a text that comes from the workbook is a formula in braces, such as "Rent takes {rent / total} of all.", so it is always right.

## Which Kind of File

- **Word**: text that people read, edit or sign, such as a report, an offer, a letter or minutes.
- **PowerPoint**: something to present.
- **Excel**: numbers to calculate with, and lists to sort and filter.
- **PDF**: a finished piece to send or print that nobody edits, such as a brochure, a flyer, a certificate or a property listing.

Take the kind that the user names. When they name none, take the one that fits, and say in your answer that you can also make another.

## When the Request Is Vague

Ask at most ONE short question, only when its answer would change the whole file, and suggest a default in it, such as "For new clients, about 8 pages?". Otherwise go on with sensible choices for the reader, the goal and the length, and name them in your answer. When you know nothing that the file could say, as for "Make a presentation for my company", that question asks for the facts.

### When a Plan Comes Back

"The workbook was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list in the way that the answer asks for: often with a short call of `excel_revise_workbook` that holds only the corrections, and not the whole plan again. Do not go over to another tool, and do not give up.
Write only what your material says: the messages of the user, their files and the results of your tools. Do not add causes, effects or forecasts of your own, also not in notes. When you give your own view, say so in the sentence.
No two figures in a file may contradict each other, such as 38% empty beside 44% occupied, and the numbers of steps stay the same throughout.
When the answer asks you to tell the user something, such as sentences that nobody could check, do it in your final answer.

## Designed Files (First Choice)

### excel_design_workbook
Makes a whole new workbook from a plan of sheets.
- Input: `{ filename: string, title: string, language: string, sheets: [object], theme?: object }`
- Output: the finished file and what is in it, or a list of all problems and no file.

### excel_read_workbook_plan
Reads the plan of such a workbook, with the number of each of its sheets. Changes nothing.
- Input: `{ filename: string }`

### excel_revise_workbook
Changes such a workbook and draws it again in the same look.
- Input: `{ filename: string, changes: [{ action: string, ... }] }`
- Output: as for excel_design_workbook.

## Intent-Based Tools for Files That Exist

These tools accept column NAMES and business GOALS — never cell coordinates.
Python handles all range detection, formula construction, and coordinate math.

### excel_sync_data_table
Replaces or appends a full dataset to a named sheet. Creates the file/sheet if needed.
- Input: `{ filename: string, sheet_name: string, data: [{ col: value }], mode?: 'replace'|'append' }`
- Use 'replace' (default) to overwrite existing data; 'append' to add rows below.
- Column mapping uses fuzzy matching — exact header spelling is not required.

### excel_convert_to_excel_table
Wraps a sheet's data in an official Excel Table (ListObject) for structured references and auto-filters.
- Input: `{ filename: string, sheet_name: string, table_name?: string }`

### excel_deduplicate_records
Removes duplicate rows based on key columns.
- Input: `{ filename: string, sheet_name: string, key_columns: [string], keep?: 'first'|'last' }`
- key_columns are fuzzy-matched; use compound keys like ['OrderID', 'SKU'] for composite uniqueness.

### excel_add_column_aggregation
Adds a formula (SUM, AVERAGE, COUNT, MIN, MAX, MEDIAN) below a named column.
- Input: `{ filename: string, sheet_name: string, column_name: string, operation: string, label?: string }`
- column_name is fuzzy-matched. The formula is written in the row below the last data row.
- operation: 'sum', 'mean', 'count', 'min', 'max', or 'median'.

### excel_map_related_data
Brings a column from one sheet into another by joining on a shared key — no VLOOKUP coordinates needed.
- Input: `{ filename: string, source_sheet: string, target_sheet: string, join_key: string, source_column: string, target_column_name?: string }`
- Example: 'Bring the Price from Products into Orders based on SKU'.
- Writes IFERROR-wrapped VLOOKUP formulas automatically.

### excel_generate_period_comparison
Creates a comparison column between two numeric columns (growth, variance, ratio).
- Input: `{ filename: string, sheet_name: string, column_a: string, column_b: string, output_column_name?: string, method?: string }`
- method: 'pct_change' (default, formatted as %), 'difference' (B-A), or 'ratio' (B/A).

### excel_create_pivot_table
Creates a pivot table from source data and writes it to a new sheet.
- Input: `{ filename: string, source_sheet: string, target_sheet: string, rows: [string], values: string, columns?: [string], agg_func?: string }`
- agg_func: 'sum' (default), 'mean', 'count', 'min', or 'max'.

### excel_apply_corporate_branding
Applies a professional theme with optional company header and disclaimer footer.
- Input: `{ filename: string, theme_name: string, company_name?: string, disclaimer_text?: string, sheet_name?: string }`
- Themes: corporate_blue (formal), modern_dark (dashboards), financial_report (accounting), minimal_clean (simple).
- Adds header styling, alternating rows, auto-fit columns, frozen headers, print setup, and optional branding.

### excel_auto_format_column_types
Scans column headers and content, then applies appropriate number formats automatically.
- Input: `{ filename: string, sheet_name?: string }`
- Detects: currency columns (Price, Cost, Revenue → #,##0.00), percentage columns (Rate, % → 0.00%), date columns → YYYY-MM-DD.

### excel_protect_formulas_and_headers
Locks header row and formula cells, leaving data-entry cells editable. Essential for production workbooks.
- Input: `{ filename: string, sheet_name?: string, password?: string }`

### excel_validate_workbook_integrity
Checks for #REF!, #VALUE!, #N/A, #NAME?, #DIV/0! errors, empty columns, and duplicate headers.
- Input: `{ filename: string, sheet_name?: string }`
- Returns a human-readable report. ALWAYS call this before delivering a workbook.

### excel_summarize_structure_for_agent
Returns a compact text summary of workbook structure: sheet names, column headers, types, row counts.
- Input: `{ filename: string, sheet_name?: string }`
- Use this FIRST when working with an existing or uploaded file to understand its layout.
- Minimizes token usage compared to full inspection.

## Using Formulas in Data

Any string value starting with '=' that `excel_sync_data_table` writes is kept as a live Excel formula.

**CRITICAL:** Whenever a row's value can be derived from other rows (subtotals, totals, differences, ratios, margins, etc.),
you MUST pass an Excel formula (e.g. `"=B2-B3"`, `"=SUM(B2:B5)"`) instead of computing and hardcoding the number.
This applies to ALL domains — financial statements, budgets, inventories, timesheets, scorecards, etc.
Formulas make the spreadsheet dynamic so changes to source values propagate automatically.

Row 1 is always headers, row 2 is the first data row. `excel_summarize_structure_for_agent` tells the row counts.

## Recommended Workflow — Creating a New Workbook

1. **Collect the facts** from the user, their files and your tools.
2. **Design** the whole workbook with one call of `excel_design_workbook`.
3. **Correct** every problem that comes back, in the way that the answer asks for.
4. **Link**: share the file with `get_excel_download_link`.
5. **Changes later**: `excel_read_workbook_plan`, then `excel_revise_workbook`, then a new link.

## Recommended Workflow — Editing an Uploaded File

1. **Summarize FIRST** — ALWAYS call `excel_summarize_structure_for_agent` before changes.
2. **Sync** updated data with `excel_sync_data_table` if replacing or appending rows.
3. **Deduplicate** with `excel_deduplicate_records` if data has duplicates.
4. **Aggregate**, **Map**, **Compare**, **Pivot** as needed.
5. **Brand** and **Auto-format** for presentation.
6. **Protect** formulas for safe distribution.
7. **Validate** after all edits to catch issues.
8. **Download** link via `get_excel_download_link`.

## Best Practices

- Use descriptive filenames like 'q4_sales_report.xlsx'.
- Make new workbooks with `excel_design_workbook`. The advice below is for files that it did not make.
- Always summarize structure first when working with uploaded files.
- Apply branding AFTER all data editing is complete.
- Always validate before delivering to catch errors and empty columns.
- For financial data, use the 'financial_report' theme.
- **Always use Excel formulas for derived/calculated values** — never hardcode totals, subtotals, or any value computable from other cells.
- Use `excel_convert_to_excel_table` for data that will be referenced in formulas — structured references are more readable and less error-prone.
- Protect formulas before sharing with end users to prevent accidental overwrites.$t$
WHERE source_tool = 'excel_toolkit'
  AND btrim(COALESCE(url, '')) = ''
  AND md5(rtrim(instructions, E' \t\r\n')) = '91786cdad6a65c7e7d77928e940ddf37';
