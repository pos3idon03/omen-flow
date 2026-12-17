"""FastMCP server exposing intent-based Word document tools."""

from __future__ import annotations

import logging
from typing import Any

import anyio
import anyio.to_thread
from mcp.server.fastmcp import FastMCP

from word_mcp.schemas import (
    AddSectionsInput,
    AddStandardLegalDisclaimerInput,
    ApplySmartLayoutInput,
    ApplyTrackedChangesReviewInput,
    AutoGenerateTocInput,
    BatchReplacePlaceholdersInput,
    BulletStyle,
    CreateDocumentFromTemplateInput,
    CreateDocumentInput,
    DeleteSectionInput,
    ExtractAndResolveCommentsInput,
    FindAndReplaceInput,
    GenerateExecutiveSummaryInput,
    InsertFormattedBiTableInput,
    MatchMode,
    ReplaceSectionContentInput,
    SectionDefinition,
    SummarizeStructureForAgentInput,
    SyncStructuredReportInput,
    ValidateDocumentAccessibilityInput,
)
from word_mcp import document_manager
from word_mcp.designer import document
from word_mcp.designer.plan import describe

_logger = logging.getLogger(__name__)

mcp = FastMCP("word-mcp")

_FEW = anyio.CapacityLimiter(4)  # a large file takes hundreds of MB while it is drawn, and the container has 1 GB


# ===========================================================================
# Designed documents: the model writes a plan, and the program draws it
# ===========================================================================

@mcp.tool(description=describe())
async def design_document(
    filename: str,
    title: str,
    language: str,
    parts: list[dict[str, Any]],
    theme: dict[str, Any] | None = None,
    page_size: str = "A4",
) -> str:
    return await anyio.to_thread.run_sync(document.design_document, filename, title, language, parts, theme, page_size,
                                         limiter=_FEW)


@mcp.tool(description=f"""Change a document that design_document made. Read it first with read_document_plan.

changes is a list of:
{document.describe_changes()}
All numbers mean the parts as they were before this call. The whole document is drawn again, with the same look.
A document that somebody changed by hand is refused, so that their work is not lost.""")
async def revise_document(filename: str, changes: list[dict[str, Any]]) -> str:
    return await anyio.to_thread.run_sync(document.revise_document, filename, changes, limiter=_FEW)


@mcp.tool()
async def read_document_plan(filename: str) -> str:
    """Read the plan of a document that design_document made: title, language, page size, theme and each part by its number.

    Use it before revise_document.
    """
    return await anyio.to_thread.run_sync(document.read_document_plan, filename, limiter=_FEW)


# ===========================================================================
# Category 0: Document creation (kept from original -- already intent-level)
# ===========================================================================

@mcp.tool()
async def create_document(
    filename: str,
    sections: list[dict[str, Any]],
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
) -> str:
    """Create a new Word document (.docx) with content sections.

    IMPORTANT: You MUST provide the 'sections' parameter with ALL the
    document content. Each section becomes a heading + body text in the
    document. Do NOT create an empty document -- always include sections
    with the full text content the user requested.

    Args:
        filename: Output filename ending in .docx (e.g. 'report.docx').
        sections: List of section definitions with the document content.
            Each dict should have:
            - heading (str): Section heading text.
            - heading_level (int, optional): 0 = Title, 1-9 = Heading level.
              Default 1.
            - content (str): Body text for this section. Use newlines to
              create multiple paragraphs. ALWAYS include meaningful content.
        title: Document metadata title (shown in file properties).
        author: Document metadata author.
        subject: Document metadata subject.

    Returns:
        Success message with document summary.
    """
    inp = CreateDocumentInput(
        filename=filename,
        title=title,
        author=author,
        subject=subject,
        sections=[SectionDefinition(**s) for s in sections],
    )
    return document_manager.create_document(inp)


# ===========================================================================
# Category 1: Document Architecture & Scaffolding
# ===========================================================================

@mcp.tool()
async def create_document_from_template(
    filename: str,
    template_path: str,
    placeholders: dict[str, str] | None = None,
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
) -> str:
    """Create a new Word document from an existing template (.docx or .dotx).

    Copies the template file, sets metadata, and optionally replaces
    placeholders like {{CLIENT_NAME}} throughout the document (body,
    headers, footers, tables).

    Args:
        filename: Output filename ending in .docx.
        template_path: Template filename in the shared workdir (e.g. 'corporate_template.docx').
        placeholders: Mapping of placeholder key -> replacement value.
            Keys are automatically wrapped in {{ }} if not already.
        title: Document metadata title.
        author: Document metadata author.
        subject: Document metadata subject.

    Returns:
        Success message with placeholder replacement count.
    """
    inp = CreateDocumentFromTemplateInput(
        filename=filename,
        template_path=template_path,
        placeholders=placeholders or {},
        title=title,
        author=author,
        subject=subject,
    )
    return document_manager.create_document_from_template(inp)


@mcp.tool()
async def generate_executive_summary(
    filename: str,
    summary_text: str,
    key_takeaways: list[str] | None = None,
    heading_text: str = "Executive Summary",
) -> str:
    """Add an executive summary section to an existing document.

    Creates a heading, body text, and a highlighted call-out box with
    key takeaways formatted as bullet points on a blue background.

    Args:
        filename: Existing .docx filename.
        summary_text: The executive summary body text. Use newlines for
            multiple paragraphs.
        key_takeaways: List of key points shown in a highlighted call-out
            box. Each string becomes a bullet point.
        heading_text: Heading text for the summary section.

    Returns:
        Confirmation of summary added.
    """
    inp = GenerateExecutiveSummaryInput(
        filename=filename,
        summary_text=summary_text,
        key_takeaways=key_takeaways or [],
        heading_text=heading_text,
    )
    return document_manager.generate_executive_summary(inp)


@mcp.tool()
async def add_standard_legal_disclaimer(
    filename: str,
    disclaimer_text: str,
    style: str = "full",
    include_date: bool = True,
) -> str:
    """Append a legal disclaimer section to the end of a document.

    Adds mandatory legal or compliance text in a distinctive style
    (smaller, gray, italic) to ensure required language is always present.

    Args:
        filename: Existing .docx filename.
        disclaimer_text: The legal disclaimer body text.
        style: 'full' adds a page break before the disclaimer for a
            dedicated page. 'compact' adds it inline without a page break.
        include_date: If true, appends the current date to the disclaimer.

    Returns:
        Confirmation of disclaimer added.
    """
    inp = AddStandardLegalDisclaimerInput(
        filename=filename,
        disclaimer_text=disclaimer_text,
        style=style,
        include_date=include_date,
    )
    return document_manager.add_standard_legal_disclaimer(inp)


# ===========================================================================
# Category 2: High-Level Content Orchestration
# ===========================================================================

@mcp.tool()
async def sync_structured_report(
    filename: str,
    section_heading: str,
    data: list[dict[str, Any]],
    introduction_text: str = "",
    table_style: str | None = None,
    heading_level: int = 1,
) -> str:
    """Generate a complete report section from structured data.

    Takes a JSON dataset and creates a heading, an introductory paragraph,
    and a professionally formatted data table. Column headers are
    automatically extracted from the dictionary keys.

    Args:
        filename: Existing .docx filename.
        section_heading: Heading text for the report section.
        data: List of dicts representing rows. Dict keys become column
            headers (e.g. [{"Name": "Alice", "Score": "95"}]).
        introduction_text: Optional introductory paragraph before the table.
        table_style: Word table style name (defaults to 'Table Grid').
        heading_level: Heading level for the section (1-9).

    Returns:
        Summary of section added with row/column counts.
    """
    inp = SyncStructuredReportInput(
        filename=filename,
        section_heading=section_heading,
        introduction_text=introduction_text,
        data=data,
        table_style=table_style,
        heading_level=heading_level,
    )
    return document_manager.sync_structured_report(inp)


@mcp.tool()
async def insert_formatted_bi_table(
    filename: str,
    headers: list[str],
    rows: list[list[str]] | None = None,
    title: str | None = None,
    theme_name: str | None = None,
) -> str:
    """Insert a professionally formatted business intelligence table.

    Creates a table with alternating row colors, bold headers with
    background shading, and smart pagination (keepWithNext) to prevent
    awkward page-break splits.

    Args:
        filename: Existing .docx filename.
        headers: Column header names.
        rows: Data rows as a list of lists.
        title: Optional heading above the table.
        theme_name: Theme for colors (corporate_blue, modern_dark,
            legal_brief, minimal_clean). Defaults to corporate_blue colors.

    Returns:
        Summary of table added with formatting details.
    """
    inp = InsertFormattedBiTableInput(
        filename=filename,
        headers=headers,
        rows=rows or [],
        title=title,
        theme_name=theme_name,
    )
    return document_manager.insert_formatted_bi_table(inp)


@mcp.tool()
async def auto_generate_table_of_contents(
    filename: str,
    title: str = "Table of Contents",
    max_level: int = 3,
) -> str:
    """Insert a native Word Table of Contents field.

    Scans the document for heading styles and inserts a TOC field code.
    The TOC auto-populates with page numbers when the document is opened
    in Word or LibreOffice (requires field update).

    Args:
        filename: Existing .docx filename.
        title: Heading text above the TOC.
        max_level: Maximum heading level to include (1-9, default 3).

    Returns:
        Confirmation with note about field update requirement.
    """
    inp = AutoGenerateTocInput(
        filename=filename,
        title=title,
        max_level=max_level,
    )
    return document_manager.auto_generate_table_of_contents(inp)


# ===========================================================================
# Category 3: Review & Compliance
# ===========================================================================

@mcp.tool()
async def apply_tracked_changes_review(
    filename: str,
    author_name: str = "AI Reviewer",
    enable: bool = True,
) -> str:
    """Enable or disable tracked changes (redline) protection on a document.

    When enabled, all subsequent edits are recorded as revisions that a
    human reviewer can accept or reject. Critical for legal and business
    review workflows.

    Args:
        filename: Existing .docx filename.
        author_name: Reviewer identity recorded in tracked changes.
        enable: True to enable protection, False to remove it.

    Returns:
        Confirmation of protection state change.
    """
    inp = ApplyTrackedChangesReviewInput(
        filename=filename,
        author_name=author_name,
        enable=enable,
    )
    return document_manager.apply_tracked_changes_review(inp)


@mcp.tool()
async def validate_document_accessibility(filename: str) -> str:
    """Check a document for accessibility issues.

    Validates:
    - Images have alt text (descr attribute)
    - Heading hierarchy is correct (no skipped levels like H1 -> H3)
    - Font sizes meet minimum readability requirements (>= 7pt)

    Returns a JSON report with errors, warnings, and passed checks.

    Args:
        filename: Existing .docx filename.

    Returns:
        JSON accessibility report with issues and passed checks.
    """
    inp = ValidateDocumentAccessibilityInput(filename=filename)
    return document_manager.validate_document_accessibility(inp)


@mcp.tool()
async def extract_and_resolve_comments(filename: str) -> str:
    """Extract all comments from a Word document.

    Reads margin comments left by human reviewers and returns them as
    structured JSON with author, date, and text. The agent can then
    use this data to apply the requested changes programmatically.

    Args:
        filename: Existing .docx filename.

    Returns:
        JSON with comment count and comment details (author, date, text).
    """
    inp = ExtractAndResolveCommentsInput(filename=filename)
    return document_manager.extract_and_resolve_comments(inp)


# ===========================================================================
# Category 4: Advanced Professional Polish
# ===========================================================================

@mcp.tool()
async def apply_smart_layout(
    filename: str,
    page_size: str = "A4",
    margin_preset: str = "normal",
    line_spacing: float | None = None,
) -> str:
    """Apply professional page layout to a document.

    Sets page dimensions, margins, and line spacing to ensure the document
    fits the target format perfectly without overflow.

    Args:
        filename: Existing .docx filename.
        page_size: 'A4' or 'letter'.
        margin_preset: 'normal' (1" top/bottom, 1.25" sides),
            'narrow' (0.5" all around), or 'wide' (1" top/bottom, 2" sides).
        line_spacing: Optional line spacing multiplier (e.g. 1.15, 1.5).

    Returns:
        Summary of layout changes applied.
    """
    inp = ApplySmartLayoutInput(
        filename=filename,
        page_size=page_size,
        margin_preset=margin_preset,
        line_spacing=line_spacing,
    )
    return document_manager.apply_smart_layout(inp)


@mcp.tool()
async def find_and_replace_text(
    filename: str,
    find_text: str,
    replace_text: str,
    match_case: bool = True,
) -> str:
    """Replace plain text everywhere in the document (not only {{placeholders}}).

    Searches the document body, all table cells, headers, and footers.
    Use this when the template uses literal boilerplate such as the word
    ``Title`` instead of ``{{PROGRAM_TITLE}}``.

    Args:
        filename: Existing .docx filename.
        find_text: Substring to search for.
        replace_text: Replacement string (may be empty to delete occurrences).
        match_case: Case-sensitive matching (default True).

    Returns:
        Count of replacements or a message if nothing matched.
    """
    inp = FindAndReplaceInput(
        filename=filename,
        find_text=find_text,
        replace_text=replace_text,
        match_case=match_case,
    )
    return document_manager.find_and_replace_text(inp)


@mcp.tool()
async def batch_replace_placeholders(
    filename: str,
    replacements: dict[str, str],
) -> str:
    """Replace placeholder tags throughout the entire document.

    Replaces tags like {{CLIENT_NAME}} or {{DATE}} across the body,
    headers, footers, and tables in a single pass. Keys are automatically
    wrapped in {{ }} if not already present.

    Args:
        filename: Existing .docx filename.
        replacements: Mapping of placeholder key -> replacement value
            (e.g. {"CLIENT_NAME": "Acme Corp", "DATE": "2024-01-15"}).

    Returns:
        Count of replacements made per placeholder.
    """
    inp = BatchReplacePlaceholdersInput(
        filename=filename,
        replacements=replacements,
    )
    return document_manager.batch_replace_placeholders(inp)


@mcp.tool()
async def summarize_structure_for_agent(filename: str) -> str:
    """Produce a compact text summary of a document's structure.

    Returns a minimal-token summary including heading outline, paragraph
    count, word count, table dimensions, and image count. Designed for
    agent self-inspection before delivering to the user.

    !IMPORTANT: Use this tool after creating or editing a document to
    verify correctness before delivering to the user.

    Args:
        filename: Existing .docx filename.

    Returns:
        Compact text summary of document structure (not JSON).
    """
    inp = SummarizeStructureForAgentInput(filename=filename)
    return document_manager.summarize_structure_for_agent(inp)


# ===========================================================================
# Category 5: Document Section Editing
# ===========================================================================

@mcp.tool()
async def add_sections(
    filename: str,
    sections: list[dict[str, Any]],
    position: str = "end",
) -> str:
    """Insert one or more heading+content sections into an existing document.

    Use this tool to ADD new structured content to an existing document
    without overwriting it. This is the primary tool for filling templates
    or appending new material.

    Args:
        filename: Existing .docx filename.
        sections: List of section definitions to insert. Each dict should have:
            - heading (str): Section heading text.
            - heading_level (int, optional): 0 = Title, 1-9 = Heading level.
              Default 1.
            - content (str): Body text for this section. Use newlines for
              multiple paragraphs.
            - bullet_style (str, optional): How to render lines starting with
              '- ' or '• ': 'none' (default, plain text), 'checkmark' (red ✔
              with ListParagraph style), or 'bullet' (standard Word bullets).
        position: Where to insert the sections:
            - 'end' (default): Append after all existing content.
            - 'start': Insert before the first paragraph.
            - 'before:<Heading Text>': Insert before the named heading.
            - 'after:<Heading Text>': Insert after the named heading's section.

    Returns:
        Confirmation with section count and new paragraph total.
    """
    inp = AddSectionsInput(
        filename=filename,
        sections=[SectionDefinition(**s) for s in sections],
        position=position,
    )
    return document_manager.add_sections(inp)


@mcp.tool()
async def replace_section_content(
    filename: str,
    heading_text: str,
    new_content: str,
    match_mode: str = "exact",
    bullet_style: str = "none",
) -> str:
    """Replace the body content of an existing section identified by its heading.

    Finds the heading in the document and replaces all paragraphs between it
    and the next heading (of same or higher level) with the new content.
    The heading itself is preserved.

    Use this tool when you need to UPDATE or FILL IN content under an existing
    heading in a document.

    Args:
        filename: Existing .docx filename.
        heading_text: The heading text to locate (must match an existing heading).
        new_content: The replacement body text. Use newlines to create
            multiple paragraphs.
        match_mode: How to match the heading:
            - 'exact' (default): Heading text must match exactly.
            - 'contains': Heading text must contain the search string.
        bullet_style: How to render lines starting with '- ' or '• ':
            - 'none' (default): Plain paragraphs.
            - 'checkmark': Red ✔ prefix with ListParagraph style.
            - 'bullet': Standard Word bullet list.

    Returns:
        Confirmation with removed and added paragraph counts.
    """
    inp = ReplaceSectionContentInput(
        filename=filename,
        heading_text=heading_text,
        new_content=new_content,
        match_mode=MatchMode(match_mode),
        bullet_style=BulletStyle(bullet_style),
    )
    return document_manager.replace_section_content(inp)


@mcp.tool()
async def delete_section(
    filename: str,
    heading_text: str,
    match_mode: str = "exact",
    include_subsections: bool = True,
) -> str:
    """Delete a section (heading + all body content) from the document.

    Finds the heading and removes it along with all paragraphs belonging
    to that section. Optionally removes sub-headings and their content too.

    Args:
        filename: Existing .docx filename.
        heading_text: The heading text of the section to delete.
        match_mode: How to match the heading:
            - 'exact' (default): Heading text must match exactly.
            - 'contains': Heading text must contain the search string.
        include_subsections: If true (default), also removes any sub-headings
            and their content within the section. If false, only removes
            content up to the first child heading.

    Returns:
        Confirmation with count of removed elements.
    """
    inp = DeleteSectionInput(
        filename=filename,
        heading_text=heading_text,
        match_mode=MatchMode(match_mode),
        include_subsections=include_subsections,
    )
    return document_manager.delete_section(inp)
