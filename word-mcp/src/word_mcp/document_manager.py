"""Core Word engine -- stateless functions that operate on .docx files.

Every public function receives a validated input model, opens the document,
performs its operation, and saves.  No in-memory document cache is kept.

Public (intent-based) functions:
    create_document, create_document_from_template, generate_executive_summary,
    add_standard_legal_disclaimer, sync_structured_report,
    insert_formatted_bi_table, auto_generate_table_of_contents,
    apply_tracked_changes_review, validate_document_accessibility,
    extract_and_resolve_comments, apply_smart_layout,
    batch_replace_placeholders, find_and_replace_text, summarize_structure_for_agent

Private helpers (former atomic tools):
    _add_heading, _add_paragraph, _add_table, _add_image, _add_page_break,
    _add_list, _edit_styles, _add_header_footer, _apply_pro_theme,
    _find_and_replace, _inspect_document
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import date
from typing import Any

from docx import Document
from docx.shared import Cm, Emu, Inches, Mm, Pt, RGBColor
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from word_mcp.schemas import (
    AccessibilityIssue,
    AccessibilityReport,
    AddHeadingInput,
    AddHeaderFooterInput,
    AddImageInput,
    AddListInput,
    AddPageBreakInput,
    AddParagraphInput,
    AddSectionsInput,
    AddStandardLegalDisclaimerInput,
    AddTableInput,
    Alignment,
    BulletStyle,
    ApplySmartLayoutInput,
    ApplyThemeInput,
    ApplyTrackedChangesReviewInput,
    AutoGenerateTocInput,
    BatchReplacePlaceholdersInput,
    CreateDocumentFromTemplateInput,
    CreateDocumentInput,
    DeleteSectionInput,
    DisclaimerStyle,
    DocumentComment,
    EditStylesInput,
    ExtractAndResolveCommentsInput,
    FindAndReplaceInput,
    GenerateExecutiveSummaryInput,
    ImageInfo,
    InsertFormattedBiTableInput,
    InspectDocumentInput,
    InspectionReport,
    ListType,
    MarginPreset,
    MatchMode,
    PageSize,
    ParagraphInfo,
    ReplaceSectionContentInput,
    SectionDefinition,
    StyleUsage,
    SummarizeStructureForAgentInput,
    SyncStructuredReportInput,
    TableInfo,
    ValidateDocumentAccessibilityInput,
)
from word_mcp.themes import DocTheme, get_theme
from word_mcp.utils import check_package, sanitize_filename, sanitize_image_path, workdir_path

logger = logging.getLogger(__name__)

_ALIGNMENT_MAP = {
    Alignment.LEFT: WD_ALIGN_PARAGRAPH.LEFT,
    Alignment.CENTER: WD_ALIGN_PARAGRAPH.CENTER,
    Alignment.RIGHT: WD_ALIGN_PARAGRAPH.RIGHT,
    Alignment.JUSTIFY: WD_ALIGN_PARAGRAPH.JUSTIFY,
}

_PAGE_DIMENSIONS: dict[PageSize, tuple[int, int]] = {
    PageSize.A4: (Mm(210), Mm(297)),
    PageSize.LETTER: (Inches(8.5), Inches(11)),
}

_MARGIN_PRESETS: dict[MarginPreset, dict[str, int]] = {
    MarginPreset.NORMAL: {
        "top": Inches(1), "bottom": Inches(1),
        "left": Inches(1.25), "right": Inches(1.25),
    },
    MarginPreset.NARROW: {
        "top": Inches(0.5), "bottom": Inches(0.5),
        "left": Inches(0.5), "right": Inches(0.5),
    },
    MarginPreset.WIDE: {
        "top": Inches(1), "bottom": Inches(1),
        "left": Inches(2), "right": Inches(2),
    },
}


# ===========================================================================
# Shared private utilities
# ===========================================================================

def _hex_to_rgb(hex_color: str) -> RGBColor:
    """Convert a 6-char hex string like 'FF0000' to an RGBColor."""
    h = hex_color.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


_FALLBACK_TABLE_STYLES: tuple[str, ...] = (
    "Table Grid",
    "Normal Table",
    "Light Grid",
    "Grid Table 1 Light",
    "Medium Shading 1 Accent 1",
)


def _safe_set_table_style(
    doc: Document,
    table,
    preferred: str | None = None,
) -> str | None:
    """Apply a table style defined on this document, trying sensible fallbacks.

    Templates (especially localized Word builds or trimmed corporate DOTX files)
    often omit English names like ``Table Grid``.  Blind assignment raises
    ``KeyError`` and broke ``insert_formatted_bi_table`` for those documents.
    """
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    candidates.extend(s for s in _FALLBACK_TABLE_STYLES if s not in candidates)

    for name in candidates:
        try:
            table.style = name
            return name
        except KeyError:
            continue

    try:
        for style in doc.styles:
            if style.type != WD_STYLE_TYPE.TABLE:
                continue
            try:
                table.style = style.name
                return style.name
            except KeyError:
                continue
    except Exception:
        logger.debug("Could not iterate document styles for table fallback", exc_info=True)

    return None


def _find_style(doc: Document, style_name: str):
    """Find a paragraph style by name, bypassing python-docx ``__getitem__`` issues.

    python-docx 1.2.0's ``Styles.__getitem__`` raises ``KeyError`` on
    semiHidden / latent styles even when they are fully defined in the
    document XML.  Iteration via ``__iter__`` always works.

    Returns the style object or ``None``.
    """
    for style in doc.styles:
        if style.name == style_name:
            return style
    return None


def _ensure_heading_style(doc: Document, level: int) -> None:
    """Ensure the heading style for *level* exists in *doc*.

    Localized Word builds and trimmed corporate templates often omit the
    English built-in style names (``Heading 1``, ``Title``, etc.).
    This helper materialises the latent built-in style so subsequent
    calls succeed.  Uses ``_find_style`` for the existence check to avoid
    false negatives from python-docx ``__getitem__``.
    """
    style_name = "Title" if level == 0 else f"Heading {level}"
    if _find_style(doc, style_name) is None:
        doc.styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)


def _safe_add_heading(doc: Document, text: str, level: int = 1):
    """Add a heading paragraph, preserving the template's heading style.

    Uses ``_find_style`` (iteration-based) instead of ``doc.styles[…]``
    to avoid the python-docx 1.2.0 ``KeyError`` on semiHidden styles.
    Falls back to materialising the built-in style only when it truly
    does not exist.
    """
    style_name = "Title" if level == 0 else f"Heading {level}"

    style = _find_style(doc, style_name)
    if style is None:
        _ensure_heading_style(doc, level)
        style = _find_style(doc, style_name)

    para = doc.add_paragraph(text)
    para.style = style
    return para


def _load_document(fname: str) -> tuple[Document, str]:
    """Load an existing document. Returns (Document, abs_path)."""
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Document '{fname}' not found in workdir")
    check_package(path)
    return Document(path), path


def _set_cell_shading(cell, hex_color: str) -> None:
    """Apply background shading to a table cell."""
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), hex_color)
    shading.set(qn("w:val"), "clear")
    cell._tc.get_or_add_tcPr().append(shading)


def _set_paragraph_shading(paragraph, hex_color: str) -> None:
    """Apply background shading to a paragraph (call-out box effect)."""
    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    pPr.append(shd)


def _set_keep_with_next(paragraph) -> None:
    """Set keepWithNext on a paragraph to prevent page-break splits."""
    pPr = paragraph._p.get_or_add_pPr()
    kwn = OxmlElement("w:keepNext")
    pPr.append(kwn)


def _add_page_number_field(paragraph) -> None:
    """Insert a PAGE field code into a paragraph for page numbering."""
    run = paragraph.add_run()
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_char_begin)

    instr_text = OxmlElement("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = " PAGE "
    run._r.append(instr_text)

    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_char_end)


def _replace_in_paragraphs(
    paragraphs, find_text: str, replace_text: str, match_case: bool,
) -> int:
    """Replace text in a list of paragraphs, preserving run formatting where possible."""
    count = 0
    for para in paragraphs:
        full_text = para.text
        compare_text = full_text if match_case else full_text.lower()
        search = find_text if match_case else find_text.lower()

        if search not in compare_text:
            continue

        occurrences = compare_text.count(search)
        count += occurrences

        if match_case:
            new_text = full_text.replace(find_text, replace_text)
        else:
            new_text = re.sub(re.escape(find_text), replace_text, full_text, flags=re.IGNORECASE)

        if para.runs:
            first_run = para.runs[0]
            for run in para.runs[1:]:
                run.text = ""
            first_run.text = new_text
        else:
            para.text = new_text

    return count


# ===========================================================================
# Section-editing helpers
# ===========================================================================

def _get_heading_level(para) -> int | None:
    """Return the heading level of a paragraph, or None if not a heading."""
    style_name = para.style.name if para.style else ""
    if style_name == "Title":
        return 0
    if style_name.startswith("Heading "):
        try:
            return int(style_name.split(" ")[1])
        except (IndexError, ValueError):
            pass
    return None


def _heading_matches(para_text: str, target: str, match_mode: str) -> bool:
    """Check whether a heading paragraph text matches the target."""
    if match_mode == "contains":
        return target.lower() in para_text.lower()
    return para_text.strip() == target.strip()


def _find_section_range(
    doc: Document,
    heading_text: str,
    match_mode: str,
    include_subsections: bool = True,
) -> tuple[int, int, int]:
    """Find the paragraph index range for a section identified by heading text.

    Returns (heading_idx, content_start_idx, content_end_idx) where the
    content body spans [content_start_idx, content_end_idx). The heading
    itself is at heading_idx.

    Raises ValueError if no matching heading is found.
    """
    heading_idx: int | None = None
    heading_level: int | None = None

    for i, para in enumerate(doc.paragraphs):
        level = _get_heading_level(para)
        if level is not None and _heading_matches(para.text, heading_text, match_mode):
            heading_idx = i
            heading_level = level
            break

    if heading_idx is None:
        raise ValueError(
            f"Heading '{heading_text}' not found in the document "
            f"(match_mode='{match_mode}')"
        )

    content_start = heading_idx + 1
    content_end = len(doc.paragraphs)

    for i in range(content_start, len(doc.paragraphs)):
        level = _get_heading_level(doc.paragraphs[i])
        if level is None:
            continue
        if include_subsections:
            if level <= heading_level:
                content_end = i
                break
        else:
            content_end = i
            break

    return heading_idx, content_start, content_end


def _parse_position(position: str) -> tuple[str, str | None]:
    """Parse a position string into (mode, reference_heading).

    Returns e.g. ("end", None), ("before", "Introduction"), ("after", "Summary").
    """
    pos = position.strip()
    if pos.lower() == "end":
        return ("end", None)
    if pos.lower() == "start":
        return ("start", None)
    if pos.lower().startswith("before:"):
        return ("before", pos[7:].strip())
    if pos.lower().startswith("after:"):
        return ("after", pos[6:].strip())
    return ("end", None)


_BULLET_PREFIX_RE = re.compile(r"^(?:[-•▪◦]\s+|✔️?\s*|✓\s*)")


def _is_bullet_line(text: str) -> bool:
    return bool(_BULLET_PREFIX_RE.match(text))


def _strip_bullet_prefix(text: str) -> str:
    return _BULLET_PREFIX_RE.sub("", text)


def _make_bullet_paragraph(
    doc: Document,
    text: str,
    bullet_style: BulletStyle,
) -> Any:
    """Create a styled bullet paragraph based on the requested style.

    Returns the created Paragraph object.
    """
    if bullet_style == BulletStyle.CHECKMARK:
        return _make_checkmark_bullet(doc, text)
    if bullet_style == BulletStyle.BULLET:
        return _make_standard_bullet(doc, text)
    return doc.add_paragraph(text)


def _make_checkmark_bullet(doc: Document, text: str):
    """ListParagraph with a red ✔ prefix and dark body text."""
    style_name = "List Paragraph"
    try:
        doc.styles[style_name]
    except KeyError:
        style_name = "Normal"

    p = doc.add_paragraph(style=style_name)

    check_run = p.add_run("\u2714  ")
    check_run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    check_run.font.size = Pt(10)
    check_run.bold = True

    body_run = p.add_run(text)
    body_run.font.size = Pt(10)
    body_run.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

    return p


def _make_standard_bullet(doc: Document, text: str):
    """Standard Word 'List Bullet' paragraph."""
    style_name = "List Bullet"
    try:
        doc.styles[style_name]
    except KeyError:
        style_name = "List Paragraph"
        try:
            doc.styles[style_name]
        except KeyError:
            style_name = "Normal"
    return doc.add_paragraph(text, style=style_name)


def _build_section_elements(doc: Document, sections: list[SectionDefinition]) -> list:
    """Build paragraph XML elements for a list of SectionDefinition objects.

    Creates heading and body paragraphs in-memory (appended to doc) then
    detaches them from the body so they can be re-inserted at a specific position.

    Lines starting with ``- ``, ``• ``, ``✔``, or ``✓`` are detected as bullet
    items. Their prefix is stripped and they are rendered according to the
    section's ``bullet_style`` setting (none / checkmark / bullet).
    """
    body = doc.element.body
    elements = []

    for section in sections:
        heading_para = _safe_add_heading(doc, section.heading, level=section.heading_level)
        elements.append(heading_para._p)

        if section.content:
            for para_text in section.content.split("\n"):
                stripped = para_text.strip()
                if not stripped:
                    continue

                if section.bullet_style != BulletStyle.NONE and _is_bullet_line(stripped):
                    item_text = _strip_bullet_prefix(stripped)
                    p = _make_bullet_paragraph(doc, item_text, section.bullet_style)
                else:
                    p = doc.add_paragraph(stripped)
                elements.append(p._p)

    for elem in elements:
        body.remove(elem)

    return elements


def _insert_elements_before(doc: Document, elements: list, ref_para_idx: int) -> None:
    """Insert XML elements before the paragraph at ref_para_idx."""
    body = doc.element.body
    ref_element = doc.paragraphs[ref_para_idx]._p
    ref_pos = list(body).index(ref_element)
    for offset, elem in enumerate(elements):
        body.insert(ref_pos + offset, elem)


def _append_elements(doc: Document, elements: list) -> None:
    """Append XML elements at the end of the document body."""
    body = doc.element.body
    for elem in elements:
        body.append(elem)


# ===========================================================================
# Private helpers (former atomic tools)
# ===========================================================================

# ---------------------------------------------------------------------------
# _add_heading
# ---------------------------------------------------------------------------

def _add_heading(doc: Document, text: str, level: int = 1) -> None:
    """Add a heading to a document (in-memory, does not save)."""
    _safe_add_heading(doc, text, level=level)


# ---------------------------------------------------------------------------
# _add_paragraph
# ---------------------------------------------------------------------------

def _add_paragraph(
    doc: Document,
    text: str,
    *,
    style: str | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
    underline: bool | None = None,
    font_name: str | None = None,
    font_size: float | None = None,
    font_color: str | None = None,
    alignment: Alignment | None = None,
) -> int:
    """Add paragraph(s) to a document. Returns number of paragraphs added."""
    paragraphs_added = 0
    for text_block in text.split("\n"):
        if not text_block.strip():
            continue
        para = doc.add_paragraph(style=style)
        run = para.add_run(text_block)

        if bold is not None:
            run.bold = bold
        if italic is not None:
            run.italic = italic
        if underline is not None:
            run.underline = underline
        if font_name:
            run.font.name = font_name
        if font_size:
            run.font.size = Pt(font_size)
        if font_color:
            run.font.color.rgb = _hex_to_rgb(font_color)
        if alignment:
            para.alignment = _ALIGNMENT_MAP[alignment]

        paragraphs_added += 1
    return paragraphs_added


# ---------------------------------------------------------------------------
# _add_table
# ---------------------------------------------------------------------------

def _add_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    *,
    style: str | None = None,
) -> None:
    """Add a table to a document (in-memory, does not save)."""
    num_cols = len(headers)
    table = doc.add_table(rows=1, cols=num_cols)

    _safe_set_table_style(doc, table, style)

    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = header
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True

    for row_data in rows:
        row_cells = table.add_row().cells
        for i, val in enumerate(row_data[:num_cols]):
            row_cells[i].text = str(val)


# ---------------------------------------------------------------------------
# _add_image
# ---------------------------------------------------------------------------

def _add_image(
    doc: Document,
    image_path: str,
    *,
    width_inches: float | None = None,
    height_inches: float | None = None,
) -> None:
    """Add an image to a document (in-memory, does not save)."""
    img_path = sanitize_image_path(image_path)
    kwargs: dict[str, Any] = {}
    if width_inches:
        kwargs["width"] = Inches(width_inches)
    if height_inches:
        kwargs["height"] = Inches(height_inches)
    doc.add_picture(img_path, **kwargs)


# ---------------------------------------------------------------------------
# _add_page_break
# ---------------------------------------------------------------------------

def _add_page_break(doc: Document) -> None:
    """Add a page break to a document (in-memory, does not save)."""
    doc.add_page_break()


# ---------------------------------------------------------------------------
# _add_list
# ---------------------------------------------------------------------------

def _add_list(doc: Document, items: list[str], list_type: ListType = ListType.BULLET) -> None:
    """Add a bulleted or numbered list (in-memory, does not save)."""
    style_name = "List Bullet" if list_type == ListType.BULLET else "List Number"
    for item in items:
        doc.add_paragraph(item, style=style_name)


# ---------------------------------------------------------------------------
# _edit_styles
# ---------------------------------------------------------------------------

def _edit_styles(
    doc: Document,
    *,
    default_font: str | None = None,
    default_size: float | None = None,
    heading_font: str | None = None,
    heading_color: str | None = None,
    line_spacing: float | None = None,
    space_before: float | None = None,
    space_after: float | None = None,
) -> list[str]:
    """Modify document-level styles. Returns list of change descriptions."""
    changes: list[str] = []
    style = doc.styles["Normal"]
    if default_font:
        style.font.name = default_font
        changes.append(f"body font={default_font}")
    if default_size:
        style.font.size = Pt(default_size)
        changes.append(f"body size={default_size}pt")
    if line_spacing:
        style.paragraph_format.line_spacing = line_spacing
        changes.append(f"line spacing={line_spacing}")
    if space_before is not None:
        style.paragraph_format.space_before = Pt(space_before)
        changes.append(f"space before={space_before}pt")
    if space_after is not None:
        style.paragraph_format.space_after = Pt(space_after)
        changes.append(f"space after={space_after}pt")

    for level in range(1, 4):
        style_name = f"Heading {level}"
        if style_name in doc.styles:
            h_style = doc.styles[style_name]
            if heading_font:
                h_style.font.name = heading_font
            if heading_color:
                h_style.font.color.rgb = _hex_to_rgb(heading_color)

    if heading_font:
        changes.append(f"heading font={heading_font}")
    if heading_color:
        changes.append(f"heading color=#{heading_color}")
    return changes


# ---------------------------------------------------------------------------
# _add_header_footer
# ---------------------------------------------------------------------------

def _add_header_footer(
    doc: Document,
    *,
    header_text: str | None = None,
    footer_text: str | None = None,
    add_page_numbers: bool = False,
) -> list[str]:
    """Set header/footer on the document. Returns list of change descriptions."""
    section = doc.sections[0]
    parts: list[str] = []

    if header_text is not None:
        header = section.header
        header.is_linked_to_previous = False
        if header.paragraphs:
            header.paragraphs[0].text = header_text
        else:
            header.add_paragraph(header_text)
        parts.append("header set")

    if footer_text is not None or add_page_numbers:
        footer = section.footer
        footer.is_linked_to_previous = False

        if footer_text is not None:
            if footer.paragraphs:
                footer.paragraphs[0].text = footer_text
            else:
                footer.add_paragraph(footer_text)
            parts.append("footer set")

        if add_page_numbers:
            para = footer.add_paragraph()
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _add_page_number_field(para)
            parts.append("page numbers added")

    return parts


# ---------------------------------------------------------------------------
# _apply_pro_theme
# ---------------------------------------------------------------------------

def _apply_pro_theme(doc: Document, theme_name: str) -> str:
    """Apply a professional theme to a document (in-memory). Returns theme display name."""
    theme = get_theme(theme_name)
    _apply_theme_styles(doc, theme)
    _apply_theme_to_paragraphs(doc, theme)
    _apply_theme_to_tables(doc, theme)
    return theme.name


def _apply_theme_styles(doc: Document, theme: DocTheme) -> None:
    """Update document-level styles according to theme."""
    normal = doc.styles["Normal"]
    normal.font.name = theme.body_font
    normal.font.size = Pt(theme.body_size_pt)
    normal.font.color.rgb = _hex_to_rgb(theme.body_color)
    normal.paragraph_format.line_spacing = theme.line_spacing
    normal.paragraph_format.space_after = Pt(theme.space_after_pt)

    if "Title" in doc.styles:
        title_style = doc.styles["Title"]
        title_style.font.name = theme.heading_font
        title_style.font.size = Pt(theme.title_size_pt)
        title_style.font.color.rgb = _hex_to_rgb(theme.title_color)
        title_style.font.bold = theme.title_bold

    sizes = {1: theme.heading1_size_pt, 2: theme.heading2_size_pt, 3: theme.heading3_size_pt}
    for level in range(1, 4):
        style_name = f"Heading {level}"
        if style_name in doc.styles:
            h_style = doc.styles[style_name]
            h_style.font.name = theme.heading_font
            h_style.font.size = Pt(sizes[level])
            h_style.font.color.rgb = _hex_to_rgb(theme.heading_color)
            h_style.font.bold = theme.heading_bold


def _apply_theme_to_paragraphs(doc: Document, theme: DocTheme) -> None:
    """Apply font and spacing to all existing paragraphs."""
    for para in doc.paragraphs:
        style_name = para.style.name if para.style else ""
        is_heading = style_name.startswith("Heading") or style_name == "Title"

        for run in para.runs:
            if is_heading:
                run.font.name = theme.heading_font
                run.font.color.rgb = _hex_to_rgb(theme.heading_color)
                if style_name == "Title":
                    run.font.size = Pt(theme.title_size_pt)
                    run.font.bold = theme.title_bold
            else:
                run.font.name = theme.body_font
                run.font.size = Pt(theme.body_size_pt)
                run.font.color.rgb = _hex_to_rgb(theme.body_color)


def _apply_theme_to_tables(doc: Document, theme: DocTheme) -> None:
    """Style all tables in the document."""
    for table in doc.tables:
        if theme.table_style:
            try:
                table.style = theme.table_style
            except KeyError:
                pass

        if table.rows and theme.table_header_bg:
            for cell in table.rows[0].cells:
                _set_cell_shading(cell, theme.table_header_bg)
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.bold = True
                        run.font.color.rgb = _hex_to_rgb(theme.table_header_color)


# ---------------------------------------------------------------------------
# _find_and_replace (operates on an already-loaded doc)
# ---------------------------------------------------------------------------

def _find_and_replace(
    doc: Document,
    find_text: str,
    replace_text: str,
    match_case: bool = True,
) -> int:
    """Find and replace text throughout a document. Returns replacement count."""
    count = 0
    count += _replace_in_paragraphs(doc.paragraphs, find_text, replace_text, match_case)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                count += _replace_in_paragraphs(
                    cell.paragraphs, find_text, replace_text, match_case,
                )

    for section in doc.sections:
        for part in (section.header, section.footer):
            if part is not None:
                count += _replace_in_paragraphs(
                    part.paragraphs, find_text, replace_text, match_case,
                )

    return count


# ---------------------------------------------------------------------------
# _inspect_document
# ---------------------------------------------------------------------------

def _inspect_document(fname: str) -> InspectionReport:
    """Inspect a document and return a structured report object."""
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Document '{fname}' not found in workdir")

    file_size = os.path.getsize(path)
    check_package(path)
    doc = Document(path)

    props = doc.core_properties
    paragraphs_info: list[ParagraphInfo] = []
    style_counts: dict[str, int] = {}
    word_count = 0

    for i, para in enumerate(doc.paragraphs):
        style_name = para.style.name if para.style else "Normal"
        is_heading = style_name.startswith("Heading") or style_name == "Title"
        heading_level = None
        if style_name == "Title":
            heading_level = 0
        elif style_name.startswith("Heading "):
            try:
                heading_level = int(style_name.split(" ")[1])
            except (IndexError, ValueError):
                pass

        text = para.text.strip()
        word_count += len(text.split()) if text else 0

        paragraphs_info.append(ParagraphInfo(
            index=i,
            style=style_name,
            text_preview=text[:120],
            is_heading=is_heading,
            heading_level=heading_level,
        ))

        style_counts[style_name] = style_counts.get(style_name, 0) + 1

    tables_info: list[TableInfo] = []
    for i, table in enumerate(doc.tables):
        headers = [cell.text for cell in table.rows[0].cells] if table.rows else []
        tables_info.append(TableInfo(
            index=i,
            rows=len(table.rows),
            columns=len(table.columns),
            headers=headers,
            style=table.style.name if table.style else None,
        ))

    images_info: list[ImageInfo] = []
    for i, rel in enumerate(doc.part.rels.values()):
        if "image" in rel.reltype:
            images_info.append(ImageInfo(
                index=i,
                name=os.path.basename(rel.target_ref),
                content_type=rel.target_part.content_type if hasattr(rel, "target_part") else "unknown",
            ))

    has_header = False
    has_footer = False
    for section in doc.sections:
        if section.header and section.header.paragraphs:
            if any(p.text.strip() for p in section.header.paragraphs):
                has_header = True
        if section.footer and section.footer.paragraphs:
            if any(p.text.strip() for p in section.footer.paragraphs):
                has_footer = True

    styles_used = [StyleUsage(name=k, count=v) for k, v in sorted(style_counts.items(), key=lambda x: -x[1])]

    return InspectionReport(
        filename=fname,
        file_size_bytes=file_size,
        title=props.title,
        author=props.author,
        subject=props.subject,
        paragraph_count=len(doc.paragraphs),
        word_count=word_count,
        table_count=len(doc.tables),
        image_count=len(images_info),
        section_count=len(doc.sections),
        has_header=has_header,
        has_footer=has_footer,
        styles_used=styles_used,
        paragraphs=paragraphs_info[:50],
        tables=tables_info,
        images=images_info,
    )


# ===========================================================================
# Public intent-based functions
# ===========================================================================

# ---------------------------------------------------------------------------
# create_document (kept as-is, already intent-level)
# ---------------------------------------------------------------------------

def create_document(inp: CreateDocumentInput) -> str:
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)

    doc = Document()

    if inp.title:
        doc.core_properties.title = inp.title
    if inp.author:
        doc.core_properties.author = inp.author
    if inp.subject:
        doc.core_properties.subject = inp.subject

    section_count = 0
    for section in inp.sections:
        _safe_add_heading(doc, section.heading, level=section.heading_level)
        if section.content:
            for para_text in section.content.split("\n"):
                stripped = para_text.strip()
                if not stripped:
                    continue
                if section.bullet_style != BulletStyle.NONE and _is_bullet_line(stripped):
                    item_text = _strip_bullet_prefix(stripped)
                    _make_bullet_paragraph(doc, item_text, section.bullet_style)
                else:
                    doc.add_paragraph(stripped)
        section_count += 1

    doc.save(path)

    para_count = len(doc.paragraphs)
    parts = [f"Document '{fname}' created"]
    if inp.title:
        parts.append(f"title='{inp.title}'")
    parts.append(f"{section_count} section(s)")
    parts.append(f"{para_count} paragraph(s)")
    summary = ". ".join(parts) + "."

    if para_count == 0:
        summary += (
            "\n\nWARNING: Document has no content. "
            "Use the intent tools to populate it."
        )

    return summary


# ---------------------------------------------------------------------------
# create_document_from_template
# ---------------------------------------------------------------------------

def create_document_from_template(inp: CreateDocumentFromTemplateInput) -> str:
    fname = sanitize_filename(inp.filename)
    out_path = workdir_path(fname)
    tpl_path = workdir_path(os.path.basename(inp.template_path.strip()))

    if not os.path.isfile(tpl_path):
        raise FileNotFoundError(
            f"Template '{inp.template_path}' not found in workdir"
        )

    shutil.copy2(tpl_path, out_path)
    doc = Document(out_path)

    if inp.title:
        doc.core_properties.title = inp.title
    if inp.author:
        doc.core_properties.author = inp.author
    if inp.subject:
        doc.core_properties.subject = inp.subject

    replaced_count = 0
    for key, value in inp.placeholders.items():
        tag = key if ("{{" in key and "}}" in key) else f"{{{{{key}}}}}"
        replaced_count += _find_and_replace(doc, tag, value, match_case=True)

    doc.save(out_path)

    parts = [f"Document '{fname}' created from template '{os.path.basename(tpl_path)}'"]
    if replaced_count:
        parts.append(f"{replaced_count} placeholder(s) replaced")
    return ". ".join(parts) + "."


# ---------------------------------------------------------------------------
# generate_executive_summary
# ---------------------------------------------------------------------------

def generate_executive_summary(inp: GenerateExecutiveSummaryInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    _add_heading(doc, inp.heading_text, level=1)

    for block in inp.summary_text.split("\n"):
        if block.strip():
            doc.add_paragraph(block)

    if inp.key_takeaways:
        callout = doc.add_paragraph()
        _set_paragraph_shading(callout, "E8F0FE")
        callout_run = callout.add_run("Key Takeaways")
        callout_run.bold = True
        callout_run.font.size = Pt(11)
        callout_run.font.color.rgb = _hex_to_rgb("1A73E8")

        for takeaway in inp.key_takeaways:
            item_para = doc.add_paragraph(style="List Bullet")
            _set_paragraph_shading(item_para, "E8F0FE")
            item_run = item_para.add_run(takeaway)
            item_run.font.size = Pt(10)

    doc.save(path)

    parts = [f"Executive summary added to '{fname}'"]
    if inp.key_takeaways:
        parts.append(f"{len(inp.key_takeaways)} key takeaway(s) in call-out box")
    return ". ".join(parts) + "."


# ---------------------------------------------------------------------------
# add_standard_legal_disclaimer
# ---------------------------------------------------------------------------

def add_standard_legal_disclaimer(inp: AddStandardLegalDisclaimerInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    if inp.style == DisclaimerStyle.FULL:
        _add_page_break(doc)

    _add_heading(doc, "Legal Disclaimer", level=2)

    disclaimer_text = inp.disclaimer_text
    if inp.include_date:
        disclaimer_text += f"\n\nDate: {date.today().isoformat()}"

    for block in disclaimer_text.split("\n"):
        if block.strip():
            para = doc.add_paragraph()
            run = para.add_run(block)
            run.font.size = Pt(9 if inp.style == DisclaimerStyle.COMPACT else 10)
            run.font.color.rgb = _hex_to_rgb("666666")
            run.italic = True

    doc.save(path)
    style_label = "full-page" if inp.style == DisclaimerStyle.FULL else "compact"
    return f"Legal disclaimer ({style_label}) added to '{fname}'."


# ---------------------------------------------------------------------------
# sync_structured_report
# ---------------------------------------------------------------------------

def sync_structured_report(inp: SyncStructuredReportInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    _add_heading(doc, inp.section_heading, level=inp.heading_level)

    if inp.introduction_text.strip():
        _add_paragraph(doc, inp.introduction_text)

    all_keys: list[str] = []
    for row_dict in inp.data:
        for k in row_dict:
            if k not in all_keys:
                all_keys.append(k)

    rows = [[str(row_dict.get(k, "")) for k in all_keys] for row_dict in inp.data]
    _add_table(doc, all_keys, rows, style=inp.table_style or "Table Grid")

    doc.save(path)
    return (
        f"Report section '{inp.section_heading}' added to '{fname}' "
        f"with {len(inp.data)} data row(s) across {len(all_keys)} column(s)."
    )


# ---------------------------------------------------------------------------
# insert_formatted_bi_table
# ---------------------------------------------------------------------------

def insert_formatted_bi_table(inp: InsertFormattedBiTableInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    if inp.title:
        _add_heading(doc, inp.title, level=2)

    num_cols = len(inp.headers)
    table = doc.add_table(rows=1, cols=num_cols)
    _safe_set_table_style(doc, table, "Table Grid")

    if inp.theme_name:
        theme = get_theme(inp.theme_name)
        header_bg = theme.table_header_bg or "2F5496"
        header_fg = theme.table_header_color
        alt_row_bg = "F2F2F2"
    else:
        header_bg = "2F5496"
        header_fg = "FFFFFF"
        alt_row_bg = "F2F2F2"

    for i, header in enumerate(inp.headers):
        cell = table.rows[0].cells[i]
        cell.text = header
        _set_cell_shading(cell, header_bg)
        for paragraph in cell.paragraphs:
            _set_keep_with_next(paragraph)
            for run in paragraph.runs:
                run.bold = True
                run.font.color.rgb = _hex_to_rgb(header_fg)

    for row_idx, row_data in enumerate(inp.rows):
        row_cells = table.add_row().cells
        for i, val in enumerate(row_data[:num_cols]):
            row_cells[i].text = str(val)

        if row_idx % 2 == 1:
            for cell in row_cells:
                _set_cell_shading(cell, alt_row_bg)

        for cell in row_cells:
            for paragraph in cell.paragraphs:
                _set_keep_with_next(paragraph)

    doc.save(path)
    return (
        f"Formatted table ({len(inp.rows)} rows x {num_cols} cols) "
        f"added to '{fname}' with alternating rows and smart pagination."
    )


# ---------------------------------------------------------------------------
# auto_generate_table_of_contents
# ---------------------------------------------------------------------------

def auto_generate_table_of_contents(inp: AutoGenerateTocInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    _add_heading(doc, inp.title, level=1)

    paragraph = doc.add_paragraph()
    run = paragraph.add_run()
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_char_begin)

    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f' TOC \\o "1-{inp.max_level}" \\h \\z \\u '
    run._r.append(instr)

    fld_char_separate = OxmlElement("w:fldChar")
    fld_char_separate.set(qn("w:fldCharType"), "separate")
    run._r.append(fld_char_separate)

    run2 = paragraph.add_run("[Table of Contents -- update field in Word to populate]")
    run2.font.color.rgb = _hex_to_rgb("808080")
    run2.font.italic = True

    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")
    run2._r.append(fld_char_end)

    doc.save(path)
    return (
        f"Table of Contents field inserted in '{fname}' "
        f"(heading levels 1-{inp.max_level}). "
        "Open the document in Word/LibreOffice and update the field to render page numbers."
    )


# ---------------------------------------------------------------------------
# apply_tracked_changes_review
# ---------------------------------------------------------------------------

def apply_tracked_changes_review(inp: ApplyTrackedChangesReviewInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    settings_part = doc.settings.element

    existing = settings_part.findall(qn("w:documentProtection"))
    for elem in existing:
        settings_part.remove(elem)

    if inp.enable:
        protection = OxmlElement("w:documentProtection")
        protection.set(qn("w:edit"), "trackedChanges")
        protection.set(qn("w:enforcement"), "1")
        settings_part.append(protection)

        doc.save(path)
        return (
            f"Tracked changes protection enabled on '{fname}' "
            f"(reviewer: {inp.author_name}). "
            "All subsequent edits will be recorded as revisions."
        )
    else:
        doc.save(path)
        return f"Tracked changes protection removed from '{fname}'."


# ---------------------------------------------------------------------------
# validate_document_accessibility
# ---------------------------------------------------------------------------

def validate_document_accessibility(inp: ValidateDocumentAccessibilityInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    issues: list[AccessibilityIssue] = []
    passed: list[str] = []

    # -- Check images for alt text --
    img_count = 0
    missing_alt = 0
    for rel in doc.part.rels.values():
        if "image" not in rel.reltype:
            continue
        img_count += 1

    for para in doc.paragraphs:
        for run in para.runs:
            drawing_elements = run._r.findall(qn("w:drawing"))
            for drawing in drawing_elements:
                doc_props = drawing.findall(f".//{qn('wp:docPr')}")
                for dp in doc_props:
                    desc = dp.get("descr", "").strip()
                    name = dp.get("name", "Image")
                    if not desc:
                        missing_alt += 1
                        issues.append(AccessibilityIssue(
                            severity="error",
                            category="alt_text",
                            message=f"Image '{name}' is missing alt text (descr attribute)",
                            location=f"Paragraph {para.text[:60]}...",
                        ))

    if img_count > 0 and missing_alt == 0:
        passed.append(f"All {img_count} image(s) have alt text")
    elif img_count == 0:
        passed.append("No images to check for alt text")

    # -- Check heading hierarchy --
    prev_level: int | None = None
    heading_issues = 0
    for para in doc.paragraphs:
        style_name = para.style.name if para.style else ""
        level = None
        if style_name == "Title":
            level = 0
        elif style_name.startswith("Heading "):
            try:
                level = int(style_name.split(" ")[1])
            except (IndexError, ValueError):
                pass

        if level is not None and prev_level is not None:
            if level > prev_level + 1:
                heading_issues += 1
                issues.append(AccessibilityIssue(
                    severity="error",
                    category="heading_hierarchy",
                    message=f"Heading level jump from {prev_level} to {level} (skipped level {prev_level + 1})",
                    location=f"Heading: '{para.text[:80]}'",
                ))
        if level is not None:
            prev_level = level

    if heading_issues == 0:
        passed.append("Heading hierarchy is valid (no level skips)")

    # -- Check for very small font sizes --
    small_font_count = 0
    for para in doc.paragraphs:
        for run in para.runs:
            if run.font.size and run.font.size < Pt(7):
                small_font_count += 1
                if small_font_count <= 3:
                    issues.append(AccessibilityIssue(
                        severity="warning",
                        category="font_size",
                        message=f"Font size {run.font.size.pt}pt is below 7pt minimum for readability",
                        location=f"Text: '{run.text[:60]}'",
                    ))

    if small_font_count == 0:
        passed.append("All text meets minimum font size requirements")

    report = AccessibilityReport(
        filename=fname,
        total_issues=len(issues),
        errors=sum(1 for i in issues if i.severity == "error"),
        warnings=sum(1 for i in issues if i.severity == "warning"),
        issues=issues,
        passed_checks=passed,
    )
    return report.model_dump_json(indent=2)


# ---------------------------------------------------------------------------
# extract_and_resolve_comments
# ---------------------------------------------------------------------------

def extract_and_resolve_comments(inp: ExtractAndResolveCommentsInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    comments: list[DocumentComment] = []

    try:
        from lxml import etree

        comments_part = None
        for rel in doc.part.rels.values():
            if "comments" in rel.reltype and hasattr(rel, "target_part"):
                comments_part = rel.target_part
                break

        if comments_part is None:
            return json.dumps({
                "filename": fname,
                "comment_count": 0,
                "comments": [],
                "message": "No comments found in the document.",
            }, indent=2)

        tree = etree.fromstring(comments_part.blob)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

        for comment_elem in tree.findall(".//w:comment", ns):
            cid = comment_elem.get(qn("w:id"), "")
            author = comment_elem.get(qn("w:author"), "Unknown")
            date_val = comment_elem.get(qn("w:date"), "")

            text_parts = []
            for p in comment_elem.findall(".//w:t", ns):
                if p.text:
                    text_parts.append(p.text)
            text = " ".join(text_parts)

            comments.append(DocumentComment(
                comment_id=cid,
                author=author,
                date=date_val or None,
                text=text,
            ))

    except Exception as exc:
        logger.warning("Failed to parse comments from '%s': %s", fname, exc)
        return json.dumps({
            "filename": fname,
            "comment_count": 0,
            "comments": [],
            "message": f"Could not parse comments: {exc}",
        }, indent=2)

    result = {
        "filename": fname,
        "comment_count": len(comments),
        "comments": [c.model_dump() for c in comments],
    }
    return json.dumps(result, indent=2)


# ---------------------------------------------------------------------------
# apply_smart_layout
# ---------------------------------------------------------------------------

def apply_smart_layout(inp: ApplySmartLayoutInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    width, height = _PAGE_DIMENSIONS[inp.page_size]
    margins = _MARGIN_PRESETS[inp.margin_preset]

    for section in doc.sections:
        section.page_width = width
        section.page_height = height
        section.top_margin = margins["top"]
        section.bottom_margin = margins["bottom"]
        section.left_margin = margins["left"]
        section.right_margin = margins["right"]

    if inp.line_spacing:
        normal_style = doc.styles["Normal"]
        normal_style.paragraph_format.line_spacing = inp.line_spacing

    doc.save(path)
    parts = [
        f"Layout applied to '{fname}'",
        f"page={inp.page_size.value}",
        f"margins={inp.margin_preset.value}",
    ]
    if inp.line_spacing:
        parts.append(f"line spacing={inp.line_spacing}")
    return ". ".join(parts) + "."


# ---------------------------------------------------------------------------
# find_and_replace_text
# ---------------------------------------------------------------------------

def find_and_replace_text(inp: FindAndReplaceInput) -> str:
    """Replace literal text everywhere (body, tables, headers, footers)."""
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    count = _find_and_replace(doc, inp.find_text, inp.replace_text, inp.match_case)

    doc.save(path)

    if count == 0:
        return (
            f"No occurrences of {inp.find_text!r} found in '{fname}'. "
            "Use word_summarize_structure_for_agent to inspect the document."
        )

    return f"Replaced {count} occurrence(s) of {inp.find_text!r} in '{fname}'."


# ---------------------------------------------------------------------------
# batch_replace_placeholders
# ---------------------------------------------------------------------------

def batch_replace_placeholders(inp: BatchReplacePlaceholdersInput) -> str:
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    total_replaced = 0
    details: list[str] = []

    for key, value in inp.replacements.items():
        tag = key if ("{{" in key and "}}" in key) else f"{{{{{key}}}}}"
        count = _find_and_replace(doc, tag, value, match_case=True)
        total_replaced += count
        if count:
            details.append(f"{tag}->{count}")

    doc.save(path)

    if total_replaced == 0:
        return f"No placeholders matched in '{fname}'. Searched for: {', '.join(inp.replacements.keys())}."

    return (
        f"Replaced {total_replaced} placeholder(s) in '{fname}': "
        f"{', '.join(details)}."
    )


# ---------------------------------------------------------------------------
# summarize_structure_for_agent
# ---------------------------------------------------------------------------

def summarize_structure_for_agent(inp: SummarizeStructureForAgentInput) -> str:
    fname = sanitize_filename(inp.filename)
    report = _inspect_document(fname)

    lines: list[str] = []
    lines.append(f"Document: {report.filename}")
    lines.append(f"Size: {report.file_size_bytes:,} bytes")

    meta_parts = []
    if report.title:
        meta_parts.append(f"title=\"{report.title}\"")
    if report.author:
        meta_parts.append(f"author=\"{report.author}\"")
    if meta_parts:
        lines.append(f"Metadata: {', '.join(meta_parts)}")

    lines.append(
        f"Stats: {report.paragraph_count} paragraphs, "
        f"{report.word_count} words, "
        f"{report.table_count} table(s), "
        f"{report.image_count} image(s)"
    )

    if report.has_header or report.has_footer:
        hf = []
        if report.has_header:
            hf.append("header")
        if report.has_footer:
            hf.append("footer")
        lines.append(f"Header/Footer: {', '.join(hf)} present")

    headings = [p for p in report.paragraphs if p.is_heading]
    if headings:
        lines.append("Heading outline:")
        for h in headings:
            indent = "  " * (h.heading_level or 0)
            level_tag = f"H{h.heading_level}" if h.heading_level else "Title"
            lines.append(f"  {indent}[{level_tag}] {h.text_preview}")

    if report.tables:
        lines.append("Tables:")
        for t in report.tables:
            lines.append(f"  Table {t.index}: {t.rows}x{t.columns} headers={t.headers}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# add_sections
# ---------------------------------------------------------------------------

def add_sections(inp: AddSectionsInput) -> str:
    """Insert one or more heading+content sections into an existing document."""
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    mode, ref_heading = _parse_position(inp.position)

    elements = _build_section_elements(doc, inp.sections)

    if mode == "end":
        _append_elements(doc, elements)
    elif mode == "start":
        if len(doc.paragraphs) > 0:
            _insert_elements_before(doc, elements, 0)
        else:
            _append_elements(doc, elements)
    elif mode == "before":
        if not ref_heading:
            raise ValueError("Position 'before:' requires a heading reference text")
        heading_idx, _, _ = _find_section_range(doc, ref_heading, "contains", True)
        _insert_elements_before(doc, elements, heading_idx)
    elif mode == "after":
        if not ref_heading:
            raise ValueError("Position 'after:' requires a heading reference text")
        _, _, content_end = _find_section_range(doc, ref_heading, "contains", True)
        if content_end >= len(doc.paragraphs):
            _append_elements(doc, elements)
        else:
            _insert_elements_before(doc, elements, content_end)
    else:
        _append_elements(doc, elements)

    doc.save(path)

    section_count = len(inp.sections)
    return (
        f"{section_count} section(s) added to '{fname}' at position '{inp.position}'. "
        f"Document now has {len(doc.paragraphs)} paragraph(s)."
    )


# ---------------------------------------------------------------------------
# replace_section_content
# ---------------------------------------------------------------------------

def replace_section_content(inp: ReplaceSectionContentInput) -> str:
    """Replace the body content of an existing section identified by heading."""
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    heading_idx, content_start, content_end = _find_section_range(
        doc, inp.heading_text, inp.match_mode.value, include_subsections=False,
    )

    body = doc.element.body
    elements_to_remove = []
    for i in range(content_start, content_end):
        elements_to_remove.append(doc.paragraphs[i]._p)

    for elem in elements_to_remove:
        body.remove(elem)

    new_paragraphs = []
    for para_text in inp.new_content.split("\n"):
        stripped = para_text.strip()
        if not stripped:
            continue
        if inp.bullet_style != BulletStyle.NONE and _is_bullet_line(stripped):
            item_text = _strip_bullet_prefix(stripped)
            p = _make_bullet_paragraph(doc, item_text, inp.bullet_style)
        else:
            p = doc.add_paragraph(stripped)
        new_paragraphs.append(p._p)

    for elem in new_paragraphs:
        body.remove(elem)

    heading_element = doc.paragraphs[heading_idx]._p
    insert_pos = list(body).index(heading_element) + 1
    for offset, elem in enumerate(new_paragraphs):
        body.insert(insert_pos + offset, elem)

    doc.save(path)

    removed_count = len(elements_to_remove)
    added_count = len(new_paragraphs)
    return (
        f"Section '{inp.heading_text}' content replaced in '{fname}'. "
        f"Removed {removed_count} paragraph(s), added {added_count} paragraph(s)."
    )


# ---------------------------------------------------------------------------
# delete_section
# ---------------------------------------------------------------------------

def delete_section(inp: DeleteSectionInput) -> str:
    """Delete a section (heading + body content) from the document."""
    fname = sanitize_filename(inp.filename)
    doc, path = _load_document(fname)

    heading_idx, content_start, content_end = _find_section_range(
        doc, inp.heading_text, inp.match_mode.value, inp.include_subsections,
    )

    body = doc.element.body
    elements_to_remove = []
    for i in range(heading_idx, content_end):
        elements_to_remove.append(doc.paragraphs[i]._p)

    for elem in elements_to_remove:
        body.remove(elem)

    doc.save(path)

    removed_count = len(elements_to_remove)
    return (
        f"Section '{inp.heading_text}' deleted from '{fname}'. "
        f"Removed {removed_count} element(s) (heading + content). "
        f"Document now has {len(doc.paragraphs)} paragraph(s)."
    )
