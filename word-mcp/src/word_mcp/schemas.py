"""Pydantic models for Word MCP tool inputs and outputs."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class Alignment(str, Enum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    JUSTIFY = "justify"


class ListType(str, Enum):
    BULLET = "bullet"
    NUMBER = "number"


class DisclaimerStyle(str, Enum):
    COMPACT = "compact"
    FULL = "full"


class BulletStyle(str, Enum):
    NONE = "none"
    CHECKMARK = "checkmark"
    BULLET = "bullet"


class PageSize(str, Enum):
    A4 = "A4"
    LETTER = "letter"


class MarginPreset(str, Enum):
    NORMAL = "normal"
    NARROW = "narrow"
    WIDE = "wide"


# ---------------------------------------------------------------------------
# create_document
# ---------------------------------------------------------------------------

class SectionDefinition(BaseModel):
    heading: str = Field(..., description="Section heading text")
    heading_level: int = Field(
        default=1, ge=0, le=9, description="Heading level (0 = Title, 1-9 = Heading 1-9)",
    )
    content: str = Field(
        default="", description="Body text for this section (can contain newlines for multiple paragraphs)",
    )
    bullet_style: BulletStyle = Field(
        default=BulletStyle.NONE,
        description=(
            "How to render lines starting with '- ': "
            "'none' = plain paragraphs (default), "
            "'checkmark' = red ✔ prefix with ListParagraph style, "
            "'bullet' = standard Word bullet list"
        ),
    )


class CreateDocumentInput(BaseModel):
    filename: str = Field(..., description="Output filename ending in .docx")
    title: str | None = Field(default=None, description="Document metadata: title")
    author: str | None = Field(default=None, description="Document metadata: author")
    subject: str | None = Field(default=None, description="Document metadata: subject")
    sections: list[SectionDefinition] = Field(
        ..., min_length=1, description="Document content sections with headings and body text",
    )


# ---------------------------------------------------------------------------
# add_heading
# ---------------------------------------------------------------------------

class AddHeadingInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    text: str = Field(..., description="Heading text")
    level: int = Field(default=1, ge=0, le=9, description="Heading level (0 = Title)")


# ---------------------------------------------------------------------------
# add_paragraph
# ---------------------------------------------------------------------------

class AddParagraphInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    text: str = Field(..., description="Paragraph text (newlines create separate paragraphs)")
    style: str | None = Field(default=None, description="Named Word style to apply (e.g. 'Quote', 'Intense Quote')")
    bold: bool | None = Field(default=None, description="Bold formatting")
    italic: bool | None = Field(default=None, description="Italic formatting")
    underline: bool | None = Field(default=None, description="Underline formatting")
    font_name: str | None = Field(default=None, description="Font family name (e.g. 'Calibri', 'Arial')")
    font_size: float | None = Field(default=None, gt=0, description="Font size in points")
    font_color: str | None = Field(default=None, description="Hex color string (e.g. '333333', 'FF0000')")
    alignment: Alignment | None = Field(default=None, description="Paragraph alignment")


# ---------------------------------------------------------------------------
# add_table
# ---------------------------------------------------------------------------

class AddTableInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    headers: list[str] = Field(..., min_length=1, description="Column header names")
    rows: list[list[str]] = Field(default_factory=list, description="Row data as list of lists")
    style: str | None = Field(
        default=None,
        description="Word table style name (e.g. 'Table Grid', 'Light Shading Accent 1')",
    )


# ---------------------------------------------------------------------------
# add_image
# ---------------------------------------------------------------------------

class AddImageInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    image_path: str = Field(..., description="Image filename in the shared workdir")
    width_inches: float | None = Field(default=None, gt=0, description="Image width in inches")
    height_inches: float | None = Field(default=None, gt=0, description="Image height in inches")


# ---------------------------------------------------------------------------
# add_page_break
# ---------------------------------------------------------------------------

class AddPageBreakInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")


# ---------------------------------------------------------------------------
# add_list
# ---------------------------------------------------------------------------

class AddListInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    items: list[str] = Field(..., min_length=1, description="List items")
    list_type: ListType = Field(default=ListType.BULLET, description="'bullet' or 'number'")


# ---------------------------------------------------------------------------
# edit_styles
# ---------------------------------------------------------------------------

class EditStylesInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    default_font: str | None = Field(default=None, description="Default body font name")
    default_size: float | None = Field(default=None, gt=0, description="Default body font size in points")
    heading_font: str | None = Field(default=None, description="Font for headings 1-3")
    heading_color: str | None = Field(default=None, description="Hex color for headings (e.g. '2F5496')")
    line_spacing: float | None = Field(default=None, gt=0, description="Line spacing multiplier (e.g. 1.15)")
    space_before: float | None = Field(default=None, ge=0, description="Space before paragraphs in points")
    space_after: float | None = Field(default=None, ge=0, description="Space after paragraphs in points")


# ---------------------------------------------------------------------------
# add_header_footer
# ---------------------------------------------------------------------------

class AddHeaderFooterInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    header_text: str | None = Field(default=None, description="Text for the document header")
    footer_text: str | None = Field(default=None, description="Text for the document footer")
    add_page_numbers: bool = Field(default=False, description="Add page numbers to the footer")


# ---------------------------------------------------------------------------
# apply_pro_theme
# ---------------------------------------------------------------------------

class ApplyThemeInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    theme_name: str = Field(
        ...,
        description="Theme identifier: corporate_blue, modern_dark, legal_brief, or minimal_clean",
    )


# ---------------------------------------------------------------------------
# find_and_replace
# ---------------------------------------------------------------------------

class FindAndReplaceInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    find_text: str = Field(..., min_length=1, description="Text to search for")
    replace_text: str = Field(..., description="Replacement text")
    match_case: bool = Field(default=True, description="Case-sensitive matching")


# ---------------------------------------------------------------------------
# inspect_document
# ---------------------------------------------------------------------------

class InspectDocumentInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")


# ===========================================================================
# Intent-based tool inputs
# ===========================================================================

# ---------------------------------------------------------------------------
# create_document_from_template
# ---------------------------------------------------------------------------

class CreateDocumentFromTemplateInput(BaseModel):
    filename: str = Field(..., description="Output filename ending in .docx")
    template_path: str = Field(..., description="Template filename (.docx or .dotx) in the shared workdir")
    placeholders: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of placeholder key -> replacement value (e.g. {'CLIENT_NAME': 'Acme Corp'})",
    )
    title: str | None = Field(default=None, description="Document metadata: title")
    author: str | None = Field(default=None, description="Document metadata: author")
    subject: str | None = Field(default=None, description="Document metadata: subject")


# ---------------------------------------------------------------------------
# generate_executive_summary
# ---------------------------------------------------------------------------

class GenerateExecutiveSummaryInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    summary_text: str = Field(..., description="The executive summary body text")
    key_takeaways: list[str] = Field(
        default_factory=list,
        description="Bullet-point key takeaways shown in a highlighted call-out box",
    )
    heading_text: str = Field(default="Executive Summary", description="Heading text for the summary section")


# ---------------------------------------------------------------------------
# add_standard_legal_disclaimer
# ---------------------------------------------------------------------------

class AddStandardLegalDisclaimerInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    disclaimer_text: str = Field(..., description="The legal disclaimer body text")
    style: DisclaimerStyle = Field(
        default=DisclaimerStyle.FULL,
        description="'compact' for a smaller inline block, 'full' for a page-break-separated section",
    )
    include_date: bool = Field(default=True, description="Append the current date to the disclaimer")


# ---------------------------------------------------------------------------
# sync_structured_report
# ---------------------------------------------------------------------------

class SyncStructuredReportInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    section_heading: str = Field(..., description="Heading text for the report section")
    introduction_text: str = Field(default="", description="Introductory paragraph before the data table")
    data: list[dict[str, Any]] = Field(
        ..., min_length=1, description="List of dicts representing rows (keys become column headers)",
    )
    table_style: str | None = Field(default=None, description="Word table style name (optional)")
    heading_level: int = Field(default=1, ge=1, le=9, description="Heading level for the section")


# ---------------------------------------------------------------------------
# insert_formatted_bi_table
# ---------------------------------------------------------------------------

class InsertFormattedBiTableInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    headers: list[str] = Field(..., min_length=1, description="Column header names")
    rows: list[list[str]] = Field(default_factory=list, description="Row data as list of lists")
    title: str | None = Field(default=None, description="Optional table title inserted as a heading above the table")
    theme_name: str | None = Field(
        default=None,
        description="Theme for header/row colors (corporate_blue, modern_dark, legal_brief, minimal_clean)",
    )


# ---------------------------------------------------------------------------
# auto_generate_table_of_contents
# ---------------------------------------------------------------------------

class AutoGenerateTocInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    title: str = Field(default="Table of Contents", description="Heading text above the TOC")
    max_level: int = Field(default=3, ge=1, le=9, description="Maximum heading level to include in the TOC")


# ---------------------------------------------------------------------------
# apply_tracked_changes_review
# ---------------------------------------------------------------------------

class ApplyTrackedChangesReviewInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    author_name: str = Field(default="AI Reviewer", description="Reviewer identity recorded in tracked changes")
    enable: bool = Field(default=True, description="True to enable tracked-changes protection, False to remove it")


# ---------------------------------------------------------------------------
# validate_document_accessibility
# ---------------------------------------------------------------------------

class ValidateDocumentAccessibilityInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")


# ---------------------------------------------------------------------------
# extract_and_resolve_comments
# ---------------------------------------------------------------------------

class ExtractAndResolveCommentsInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")


# ---------------------------------------------------------------------------
# apply_smart_layout
# ---------------------------------------------------------------------------

class ApplySmartLayoutInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    page_size: PageSize = Field(default=PageSize.A4, description="Page size: 'A4' or 'letter'")
    margin_preset: MarginPreset = Field(
        default=MarginPreset.NORMAL, description="Margin preset: 'normal', 'narrow', or 'wide'",
    )
    line_spacing: float | None = Field(default=None, gt=0, description="Line spacing multiplier (e.g. 1.15)")


# ---------------------------------------------------------------------------
# batch_replace_placeholders
# ---------------------------------------------------------------------------

class BatchReplacePlaceholdersInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    replacements: dict[str, str] = Field(
        ..., min_length=1,
        description="Mapping of placeholder key -> replacement value (keys are auto-wrapped in {{ }})",
    )


# ---------------------------------------------------------------------------
# summarize_structure_for_agent
# ---------------------------------------------------------------------------

class SummarizeStructureForAgentInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")


# ---------------------------------------------------------------------------
# add_sections (insert into existing document)
# ---------------------------------------------------------------------------

class InsertPosition(str, Enum):
    END = "end"
    START = "start"


class AddSectionsInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    sections: list[SectionDefinition] = Field(
        ..., min_length=1, description="Sections to insert (heading + body text each)",
    )
    position: str = Field(
        default="end",
        description=(
            "Where to insert: 'end' (append), 'start' (prepend), "
            "'before:<Heading Text>' (insert before matching heading), "
            "'after:<Heading Text>' (insert after that heading's section)"
        ),
    )


# ---------------------------------------------------------------------------
# replace_section_content
# ---------------------------------------------------------------------------

class MatchMode(str, Enum):
    EXACT = "exact"
    CONTAINS = "contains"


class ReplaceSectionContentInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    heading_text: str = Field(..., min_length=1, description="Heading text to locate the target section")
    new_content: str = Field(
        ..., description="Replacement body text (newlines create separate paragraphs)",
    )
    match_mode: MatchMode = Field(
        default=MatchMode.EXACT, description="How to match heading: 'exact' or 'contains'",
    )
    bullet_style: BulletStyle = Field(
        default=BulletStyle.NONE,
        description=(
            "How to render lines starting with '- ': "
            "'none' = plain paragraphs, "
            "'checkmark' = red ✔ prefix with ListParagraph style, "
            "'bullet' = standard Word bullet list"
        ),
    )


# ---------------------------------------------------------------------------
# delete_section
# ---------------------------------------------------------------------------

class DeleteSectionInput(BaseModel):
    filename: str = Field(..., description="Existing .docx filename")
    heading_text: str = Field(..., min_length=1, description="Heading text of the section to remove")
    match_mode: MatchMode = Field(
        default=MatchMode.EXACT, description="How to match heading: 'exact' or 'contains'",
    )
    include_subsections: bool = Field(
        default=True,
        description="If true, also removes sub-headings and their content under the matched heading",
    )


# ---------------------------------------------------------------------------
# Accessibility report structures
# ---------------------------------------------------------------------------

class AccessibilityIssue(BaseModel):
    severity: str = Field(description="'error' or 'warning'")
    category: str = Field(description="Issue category (e.g. 'alt_text', 'heading_hierarchy', 'font_size')")
    message: str = Field(description="Human-readable description of the issue")
    location: str | None = Field(default=None, description="Where in the document the issue was found")


class AccessibilityReport(BaseModel):
    filename: str
    total_issues: int
    errors: int
    warnings: int
    issues: list[AccessibilityIssue]
    passed_checks: list[str] = Field(default_factory=list, description="Checks that passed without issues")


# ---------------------------------------------------------------------------
# Comment extraction structures
# ---------------------------------------------------------------------------

class DocumentComment(BaseModel):
    comment_id: str
    author: str
    date: str | None = None
    text: str
    paragraph_text_preview: str | None = Field(
        default=None, description="Preview of the paragraph the comment is attached to",
    )


# ---------------------------------------------------------------------------
# Inspection report structures
# ---------------------------------------------------------------------------

class ParagraphInfo(BaseModel):
    index: int
    style: str
    text_preview: str = Field(description="First 120 chars of the paragraph text")
    is_heading: bool = False
    heading_level: int | None = None


class TableInfo(BaseModel):
    index: int
    rows: int
    columns: int
    headers: list[str]
    style: str | None = None


class ImageInfo(BaseModel):
    index: int
    name: str
    content_type: str
    width: str | None = None
    height: str | None = None


class StyleUsage(BaseModel):
    name: str
    count: int


class InspectionReport(BaseModel):
    filename: str
    file_size_bytes: int
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    paragraph_count: int
    word_count: int
    table_count: int
    image_count: int
    section_count: int
    has_header: bool
    has_footer: bool
    styles_used: list[StyleUsage]
    paragraphs: list[ParagraphInfo]
    tables: list[TableInfo]
    images: list[ImageInfo]
