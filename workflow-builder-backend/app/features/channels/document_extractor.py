"""Content extraction for Excel, PowerPoint, PDF, and Word document files."""

import io
from collections.abc import Iterator
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_PREVIEW_ROWS = 50
MAX_CELL_WIDTH = 120
MAX_EXCEL_CHARS = 200_000
MAX_PDF_CHARS = 100_000


def extract_excel_content(file_bytes: bytes, filename: str) -> str:
    """The content of each sheet of an Excel workbook, up to ``MAX_EXCEL_CHARS`` characters. See ``excel_lines``."""
    try:
        return "\n".join(excel_lines(file_bytes, filename))
    except Exception as e:
        logger.error("Excel extraction failed: %s", type(e).__name__)
        return f"[Could not extract content from {filename}: {e}]"


def excel_lines(file_bytes: bytes, filename: str, *, whole: bool = False) -> Iterator[str]:
    """Read an Excel workbook line by line.

    Uses a dual-load approach:
    - ``data_only=True`` to obtain cached computed values.
    - ``data_only=False`` to detect formula cells and recover display
      values when the cache is empty (files generated programmatically
      that were never opened in a real spreadsheet application).

    A pipe-delimited table per sheet with a formula-cell summary at the end.
    It stops at ``MAX_EXCEL_CHARS`` characters and shortens long cells. With
    ``whole`` it does neither, and only leaves out rows that are empty.
    """
    from openpyxl import load_workbook

    wb_values = load_workbook(
        io.BytesIO(file_bytes), read_only=True, data_only=True,
    )
    wb_formulas = load_workbook(
        io.BytesIO(file_bytes), read_only=True, data_only=False,
    )

    yield f"Excel file: {filename}"
    yield f"Sheets: {', '.join(wb_values.sheetnames)}\n"

    all_formula_cells: dict[str, list[str]] = {}
    total_chars = 0
    truncated = False

    for sheet_name in wb_values.sheetnames:
        ws_vals = wb_values[sheet_name]
        ws_fmls = wb_formulas[sheet_name]

        yield f"--- Sheet: {sheet_name} ---"
        sheet_formulas: list[str] = []
        rows_collected = 0

        val_rows = ws_vals.iter_rows(values_only=False)
        fml_rows = ws_fmls.iter_rows(values_only=False)

        for val_row, fml_row in zip(val_rows, fml_rows):
            cells: list[str] = []
            for v_cell, f_cell in zip(val_row, fml_row):
                display, is_formula = _resolve_cell(v_cell, f_cell)
                if is_formula:
                    coord = f"{f_cell.column_letter}{f_cell.row}"
                    formula = str(f_cell.value)
                    sheet_formulas.append(f"{coord} ({formula if whole else _truncate_formula(formula)})")
                cells.append(("" if display is None else str(display)) if whole else _truncate(display))
            if whole and not any(cells):
                continue
            line = " | ".join(cells)
            total_chars += len(line) + 1
            if not whole and total_chars > MAX_EXCEL_CHARS:
                yield (
                    f"... (truncated at {MAX_EXCEL_CHARS:,} character limit "
                    f"after {rows_collected} rows in sheet '{sheet_name}')"
                )
                truncated = True
                break
            yield line
            rows_collected += 1

        if rows_collected == 0 and not truncated:
            yield "(empty sheet)"
        yield ""

        if sheet_formulas:
            all_formula_cells[sheet_name] = sheet_formulas

        if truncated:
            break

    wb_values.close()
    wb_formulas.close()

    if all_formula_cells:
        yield "--- Formula cells ---"
        for sname, formulas in all_formula_cells.items():
            yield f"Sheet '{sname}': {', '.join(formulas)}"
        yield ""


def extract_excel_preview(file_bytes: bytes, filename: str) -> str:
    """Read an Excel workbook and return a text summary of each sheet.

    .. deprecated::
        Use :func:`extract_excel_content` for full extraction with
        formula awareness.  This function is kept for backward
        compatibility.
    """
    return extract_excel_content(file_bytes, filename)


def _resolve_cell(val_cell: Any, fml_cell: Any) -> tuple[Any, bool]:
    """Return ``(display_value, is_formula)`` for a single cell.

    Prefers the cached computed value from *val_cell*.  When that is
    ``None`` and the formula workbook shows a formula string, the
    formula string is used as the display value so the LLM never sees
    blank cells where data should exist.
    """
    cached = val_cell.value
    raw = fml_cell.value
    is_formula = isinstance(raw, str) and raw.startswith("=")

    if cached is not None:
        return cached, is_formula
    if is_formula:
        return raw, True
    return raw, False


def _truncate_formula(formula: str, max_len: int = 40) -> str:
    """Shorten a formula string for the summary section."""
    if len(formula) <= max_len:
        return formula
    return formula[: max_len - 3] + "..."


def extract_powerpoint_text(file_bytes: bytes, filename: str) -> str:
    """Extract all text content from a PowerPoint presentation.

    Collects text from every shape on every slide plus speaker notes.
    """
    try:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(file_bytes))
        parts: list[str] = [f"PowerPoint file: {filename}"]
        parts.append(f"Total slides: {len(prs.slides)}\n")

        for idx, slide in enumerate(prs.slides, 1):
            slide_texts: list[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    text = shape.text_frame.text.strip()
                    if text:
                        slide_texts.append(text)
                if shape.has_table:
                    slide_texts.append(_extract_table(shape.table))

            parts.append(f"--- Slide {idx} ---")
            if slide_texts:
                parts.append("\n".join(slide_texts))
            else:
                parts.append("(no text)")

            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"Notes: {notes}")
            parts.append("")

        return "\n".join(parts)
    except Exception as e:
        logger.error("PowerPoint extraction failed: %s", type(e).__name__)
        return f"[Could not extract content from {filename}: {e}]"


def extract_pdf_text(file_bytes: bytes, filename: str) -> str:
    """Extract all text content from a PDF file page-by-page.

    Uses PyMuPDF (fitz) for fast, layout-aware extraction.
    Output is truncated to ``MAX_PDF_CHARS`` for very large documents.
    """
    try:
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        parts: list[str] = [f"PDF file: {filename}"]
        parts.append(f"Total pages: {len(doc)}\n")

        total_chars = 0
        for idx, page in enumerate(doc, 1):
            text = page.get_text().strip()
            parts.append(f"--- Page {idx} ---")
            if text:
                remaining = MAX_PDF_CHARS - total_chars
                if remaining <= 0:
                    parts.append(f"... (truncated at {MAX_PDF_CHARS} characters)")
                    break
                if len(text) > remaining:
                    text = text[:remaining] + f"\n... (truncated at {MAX_PDF_CHARS} characters)"
                total_chars += len(text)
                parts.append(text)
            else:
                parts.append("(no text)")
            parts.append("")

        doc.close()
        return "\n".join(parts)
    except Exception as e:
        logger.error("PDF extraction failed: %s", type(e).__name__)
        return f"[Could not extract content from {filename}: {e}]"


MAX_DOC_CHARS = 50_000


def extract_docx_text(file_bytes: bytes, filename: str) -> str:
    """Extract all text content from a Word document (.docx).

    Collects paragraphs and table cell text.  Output is truncated to
    ``MAX_DOC_CHARS`` for very large documents.
    """
    try:
        from docx import Document

        doc = Document(io.BytesIO(file_bytes))
        parts: list[str] = [f"Word document: {filename}"]

        total_chars = 0
        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            remaining = MAX_DOC_CHARS - total_chars
            if remaining <= 0:
                parts.append(f"... (truncated at {MAX_DOC_CHARS} characters)")
                break
            if len(text) > remaining:
                text = text[:remaining] + f"\n... (truncated at {MAX_DOC_CHARS} characters)"
            total_chars += len(text)
            parts.append(text)

        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                line = " | ".join(cells)
                remaining = MAX_DOC_CHARS - total_chars
                if remaining <= 0:
                    parts.append(f"... (truncated at {MAX_DOC_CHARS} characters)")
                    break
                total_chars += len(line)
                parts.append(line)

        return "\n".join(parts)
    except Exception as e:
        logger.error("Word document extraction failed: %s", type(e).__name__)
        return f"[Could not extract content from {filename}: {e}]"


def _truncate(value: Any) -> str:
    text = str(value) if value is not None else ""
    if len(text) > MAX_CELL_WIDTH:
        return text[: MAX_CELL_WIDTH - 3] + "..."
    return text


def _extract_table(table: Any) -> str:
    rows: list[str] = []
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        rows.append(" | ".join(cells))
    return "\n".join(rows)
