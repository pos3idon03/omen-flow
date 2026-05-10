"""Pydantic models for PowerPoint MCP tool inputs and outputs."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class SlideLayout(str, Enum):
    TITLE = "title"
    TITLE_CONTENT = "title_content"
    SECTION_HEADER = "section_header"
    TWO_CONTENT = "two_content"
    COMPARISON = "comparison"
    TITLE_ONLY = "title_only"
    BLANK = "blank"


class Alignment(str, Enum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"


class ChartType(str, Enum):
    BAR = "bar"
    COLUMN = "column"
    LINE = "line"
    PIE = "pie"
    AREA = "area"
    SCATTER = "scatter"
    DOUGHNUT = "doughnut"


class ShapeType(str, Enum):
    RECTANGLE = "rectangle"
    ROUNDED_RECTANGLE = "rounded_rectangle"
    OVAL = "oval"
    TRIANGLE = "triangle"
    RIGHT_ARROW = "right_arrow"
    LEFT_ARROW = "left_arrow"
    UP_ARROW = "up_arrow"
    DOWN_ARROW = "down_arrow"
    STAR_5_POINT = "star_5_point"
    STAR_6_POINT = "star_6_point"
    DIAMOND = "diamond"
    HEXAGON = "hexagon"
    CHEVRON = "chevron"
    PENTAGON = "pentagon"
    CROSS = "cross"
    HEART = "heart"
    CLOUD = "cloud"


class SlideDimensions(str, Enum):
    WIDESCREEN = "widescreen"
    STANDARD = "standard"
    CUSTOM = "custom"


class ShapeAlignment(str, Enum):
    LEFT = "left"
    CENTER_H = "center_h"
    RIGHT = "right"
    TOP = "top"
    CENTER_V = "center_v"
    BOTTOM = "bottom"


class DistributeDirection(str, Enum):
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


class DiagramDirection(str, Enum):
    TOP_TO_BOTTOM = "top_to_bottom"
    LEFT_TO_RIGHT = "left_to_right"


class VisualType(str, Enum):
    BULLETS = "bullets"
    TWO_COLUMN = "two_column"
    CHART = "chart"
    DIAGRAM = "diagram"
    IMAGE_ONLY = "image_only"
    BLANK = "blank"


class ProcessStyle(str, Enum):
    CHEVRON = "chevron"
    CIRCLE = "circle"
    RECTANGLE = "rectangle"
    ARROW = "arrow"


class ProcessDirection(str, Enum):
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


class AlignStrategy(str, Enum):
    GRID = "grid"
    CENTER_ALL = "center_all"
    DISTRIBUTE_HORIZONTAL = "distribute_horizontal"
    DISTRIBUTE_VERTICAL = "distribute_vertical"


class LogoPosition(str, Enum):
    TOP_RIGHT = "top_right"
    TOP_LEFT = "top_left"
    BOTTOM_RIGHT = "bottom_right"
    BOTTOM_LEFT = "bottom_left"


class SpeakerNotesStyle(str, Enum):
    TALK_TRACK = "talk_track"
    KEY_POINTS = "key_points"
    TIMING_CUES = "timing_cues"


class ValidationSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


# ---------------------------------------------------------------------------
# Internal atomic models (used as building blocks, NOT exposed as MCP tools)
# ---------------------------------------------------------------------------

class SlideDefinition(BaseModel):
    layout: SlideLayout = Field(
        default=SlideLayout.TITLE_CONTENT,
        description="Slide layout type",
    )
    title: str | None = Field(default=None, description="Slide title text")
    body: str | None = Field(
        default=None,
        description="Slide body/content text. Use newlines for bullet points.",
    )


class ChartSeries(BaseModel):
    name: str = Field(..., description="Series name")
    values: list[float] = Field(..., min_length=1, description="Data values")


class DiagramNode(BaseModel):
    id: str = Field(..., description="Unique node identifier used in edge references")
    label: str = Field(..., description="Display text inside the node shape")
    shape: ShapeType = Field(default=ShapeType.RECTANGLE, description="Shape type for this node")
    fill_color: str | None = Field(default=None, description="Hex fill color without '#'")
    border_color: str | None = Field(default=None, description="Hex border color without '#'")
    font_color: str | None = Field(default=None, description="Hex font color without '#'")
    font_size: float | None = Field(default=None, gt=0, description="Font size in points")


class DiagramEdge(BaseModel):
    from_id: str = Field(..., description="Source node id")
    to_id: str = Field(..., description="Target node id")
    label: str | None = Field(default=None, description="Optional edge label")
    line_color: str | None = Field(default=None, description="Hex line color without '#'")


# ---------------------------------------------------------------------------
# Internal atomic input models (private engine layer)
# ---------------------------------------------------------------------------

class CreatePresentationInput(BaseModel):
    filename: str = Field(..., description="Output filename ending in .pptx")
    slides: list[SlideDefinition] = Field(
        ..., min_length=1,
        description="Slide definitions with layout, title, and body content",
    )
    title: str | None = Field(default=None, description="Presentation metadata title")
    subtitle: str | None = Field(default=None, description="Subtitle for the first slide")
    author: str | None = Field(default=None, description="Presentation metadata: author")
    subject: str | None = Field(default=None, description="Presentation metadata: subject")
    dimensions: SlideDimensions = Field(default=SlideDimensions.WIDESCREEN)
    width_inches: float | None = Field(default=None, gt=0)
    height_inches: float | None = Field(default=None, gt=0)


class AddSlideInput(BaseModel):
    filename: str = Field(..., description="Existing .pptx filename")
    layout: SlideLayout = Field(default=SlideLayout.BLANK)
    title: str | None = Field(default=None)
    body: str | None = Field(default=None)


class AddTextBoxInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    text: str = Field(...)
    left: float = Field(default=1.0, ge=0)
    top: float = Field(default=1.0, ge=0)
    width: float = Field(default=5.0, gt=0)
    height: float = Field(default=1.5, gt=0)
    font_name: str | None = Field(default=None)
    font_size: float | None = Field(default=None, gt=0)
    font_color: str | None = Field(default=None)
    bold: bool | None = Field(default=None)
    italic: bool | None = Field(default=None)
    alignment: Alignment | None = Field(default=None)
    word_wrap: bool = Field(default=True)


class EditPlaceholderInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    placeholder_index: int = Field(..., ge=0)
    text: str = Field(...)
    font_name: str | None = Field(default=None)
    font_size: float | None = Field(default=None, gt=0)
    font_color: str | None = Field(default=None)
    bold: bool | None = Field(default=None)
    italic: bool | None = Field(default=None)
    alignment: Alignment | None = Field(default=None)


class AddImageInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    image_path: str = Field(...)
    left: float = Field(default=1.0, ge=0)
    top: float = Field(default=1.0, ge=0)
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)


class AddTableInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    headers: list[str] = Field(..., min_length=1)
    rows: list[list[str]] = Field(default_factory=list)
    left: float = Field(default=1.0, ge=0)
    top: float = Field(default=2.0, ge=0)
    width: float = Field(default=8.0, gt=0)
    height: float = Field(default=3.0, gt=0)


class AddChartInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    chart_type: ChartType = Field(...)
    categories: list[str] = Field(..., min_length=1)
    series: list[dict[str, Any]] = Field(..., min_length=1)
    title: str | None = Field(default=None)
    left: float = Field(default=1.0, ge=0)
    top: float = Field(default=1.5, ge=0)
    width: float = Field(default=8.0, gt=0)
    height: float = Field(default=5.0, gt=0)


class AddShapeInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    shape_type: ShapeType = Field(...)
    left: float = Field(default=2.0, ge=0)
    top: float = Field(default=2.0, ge=0)
    width: float = Field(default=3.0, gt=0)
    height: float = Field(default=2.0, gt=0)
    fill_color: str | None = Field(default=None)
    border_color: str | None = Field(default=None)
    border_width: float | None = Field(default=None, gt=0)
    text: str | None = Field(default=None)
    font_size: float | None = Field(default=None, gt=0)
    font_color: str | None = Field(default=None)


class AddConnectorInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    from_shape_index: int = Field(..., ge=0)
    to_shape_index: int = Field(..., ge=0)
    line_color: str | None = Field(default=None)
    line_width: float | None = Field(default=None, gt=0)
    arrow_head: bool = Field(default=True)
    label: str | None = Field(default=None)
    label_font_size: float | None = Field(default=None, gt=0)


class MoveShapeInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    shape_index: int = Field(..., ge=0)
    left: float | None = Field(default=None, ge=0)
    top: float | None = Field(default=None, ge=0)
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)


class AlignShapesInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    shape_indices: list[int] = Field(..., min_length=2)
    alignment: ShapeAlignment = Field(...)


class DistributeShapesInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    shape_indices: list[int] = Field(..., min_length=3)
    direction: DistributeDirection = Field(...)


class CreateDiagramInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    title: str | None = Field(default=None)
    nodes: list[DiagramNode] = Field(..., min_length=1)
    edges: list[DiagramEdge] = Field(default_factory=list)
    direction: DiagramDirection = Field(default=DiagramDirection.TOP_TO_BOTTOM)
    node_width: float = Field(default=2.5, gt=0)
    node_height: float = Field(default=1.2, gt=0)
    spacing_x: float = Field(default=1.0, gt=0)
    spacing_y: float = Field(default=1.0, gt=0)
    margin_top: float = Field(default=1.0, ge=0)
    margin_left: float = Field(default=0.5, ge=0)


class SetSlideBackgroundInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    color: str | None = Field(default=None)
    gradient_color_1: str | None = Field(default=None)
    gradient_color_2: str | None = Field(default=None)
    image_path: str | None = Field(default=None)


class AddSpeakerNotesInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)
    notes: str = Field(...)


class DuplicateSlideInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)


class DeleteSlideInput(BaseModel):
    filename: str = Field(...)
    slide_index: int = Field(..., ge=0)


class MoveSlideInput(BaseModel):
    filename: str = Field(...)
    from_index: int = Field(..., ge=0)
    to_index: int = Field(..., ge=0)


class ApplyThemeInput(BaseModel):
    filename: str = Field(...)
    theme_name: str = Field(...)


class SetSlideDimensionsInput(BaseModel):
    filename: str = Field(...)
    dimensions: SlideDimensions = Field(...)
    width_inches: float | None = Field(default=None, gt=0)
    height_inches: float | None = Field(default=None, gt=0)


class InspectPresentationInput(BaseModel):
    filename: str = Field(..., description="Existing .pptx filename")


# ---------------------------------------------------------------------------
# Intent-based tool inputs (exposed as MCP tools)
# ---------------------------------------------------------------------------

class OutlineSlide(BaseModel):
    """A single slide in a deck outline."""
    title: str = Field(..., description="Slide heading text")
    bullets: list[str] = Field(
        default_factory=list,
        description="Bullet points for the slide content",
    )
    visual_type: VisualType = Field(
        default=VisualType.BULLETS,
        description="Type of visual layout for this slide",
    )
    speaker_notes: str | None = Field(
        default=None,
        description="Optional speaker notes for this slide",
    )


class CreateDeckFromOutlineInput(BaseModel):
    """Create an entire presentation from a high-level outline."""
    filename: str = Field(..., description="Output filename ending in .pptx")
    outline: list[OutlineSlide] = Field(
        ..., min_length=1,
        description="Ordered slide outline with titles, bullets, and visual types",
    )
    theme_name: str = Field(
        default="corporate_blue",
        description="Theme to apply: corporate_blue, modern_dark, pitch_deck, minimal_clean",
    )
    author: str | None = Field(default=None, description="Presentation metadata author")
    subject: str | None = Field(default=None, description="Presentation metadata subject")


class AddExecutiveSummarySlideInput(BaseModel):
    """Add a professional executive summary slide."""
    filename: str = Field(..., description="Existing .pptx filename")
    summary_text: str = Field(
        ...,
        description="Main summary body text",
    )
    key_takeaways: list[str] = Field(
        default_factory=list,
        description="Key points shown in a highlighted box at the bottom",
    )
    title: str = Field(
        default="Executive Summary",
        description="Slide title text",
    )
    theme_name: str = Field(
        default="corporate_blue",
        description="Theme name for styling the slide",
    )
    insert_at: int | None = Field(
        default=None,
        ge=0,
        description="Slide index to insert at (None = append to end)",
    )


class ApplyCorporateScaffoldingInput(BaseModel):
    """Add title, TOC, and closing slides to an existing presentation."""
    filename: str = Field(..., description="Existing .pptx filename")
    presentation_title: str = Field(..., description="Main title for the title slide")
    subtitle: str | None = Field(default=None, description="Subtitle on the title slide")
    author_name: str | None = Field(default=None, description="Author name for title/closing slides")
    contact_info: str | None = Field(
        default=None,
        description="Contact information for the closing slide (e.g. email, phone)",
    )
    theme_name: str = Field(
        default="corporate_blue",
        description="Theme to apply: corporate_blue, modern_dark, pitch_deck, minimal_clean",
    )


class GenerateProcessDiagramInput(BaseModel):
    """Create a process/flow diagram from a list of steps."""
    filename: str = Field(..., description="Existing .pptx filename")
    slide_index: int = Field(..., ge=0, description="0-based slide index (use a blank slide)")
    steps: list[str] = Field(
        ..., min_length=2,
        description="Ordered list of process step labels",
    )
    title: str | None = Field(default=None, description="Diagram title at the top")
    direction: ProcessDirection = Field(
        default=ProcessDirection.HORIZONTAL,
        description="Layout direction: horizontal or vertical",
    )
    style: ProcessStyle = Field(
        default=ProcessStyle.CHEVRON,
        description="Shape style: chevron, circle, rectangle, arrow",
    )
    color_scheme: str = Field(
        default="corporate_primary",
        description="Color scheme from the active theme's accent palette",
    )


class SyncDataToChartInput(BaseModel):
    """Insert a chart from structured data with intelligent type selection."""
    filename: str = Field(..., description="Existing .pptx filename")
    slide_index: int = Field(..., ge=0, description="0-based slide index")
    data: list[dict[str, Any]] = Field(
        ..., min_length=1,
        description="Rows of data as dicts. First key = category, rest = series values",
    )
    title: str | None = Field(default=None, description="Chart title")
    chart_type: ChartType | None = Field(
        default=None,
        description="Force chart type (None = auto-detect best fit)",
    )
    color_scheme: str = Field(
        default="corporate_primary",
        description="Color scheme from the active theme",
    )


class AutoAlignAndDistributeInput(BaseModel):
    """Auto-align and distribute all elements on a slide."""
    filename: str = Field(..., description="Existing .pptx filename")
    slide_index: int = Field(..., ge=0, description="0-based slide index")
    strategy: AlignStrategy = Field(
        default=AlignStrategy.GRID,
        description="Alignment strategy: grid, center_all, distribute_horizontal, distribute_vertical",
    )
    exclude_title: bool = Field(
        default=True,
        description="Exclude title placeholder from alignment",
    )


class RebrandPresentationInput(BaseModel):
    """Rebrand a presentation with a new theme, logo, and font pairings."""
    filename: str = Field(..., description="Existing .pptx filename")
    theme_name: str = Field(
        ...,
        description="Theme to apply: corporate_blue, modern_dark, pitch_deck, minimal_clean",
    )
    logo_path: str | None = Field(
        default=None,
        description="Logo image filename in the shared workdir",
    )
    logo_position: LogoPosition = Field(
        default=LogoPosition.TOP_RIGHT,
        description="Corner position for the logo",
    )
    logo_width_inches: float = Field(
        default=1.2,
        gt=0,
        description="Logo width in inches (height scales proportionally)",
    )


class GenerateProSpeakerNotesInput(BaseModel):
    """Auto-generate professional speaker notes from slide content."""
    filename: str = Field(..., description="Existing .pptx filename")
    style: SpeakerNotesStyle = Field(
        default=SpeakerNotesStyle.TALK_TRACK,
        description="Notes style: talk_track, key_points, timing_cues",
    )
    overwrite_existing: bool = Field(
        default=False,
        description="If true, overwrite existing notes; if false, skip slides with notes",
    )


class ValidatePresentationIntegrityInput(BaseModel):
    """Validate a presentation for common professional errors."""
    filename: str = Field(..., description="Existing .pptx filename")


# ---------------------------------------------------------------------------
# Inspection and validation report structures
# ---------------------------------------------------------------------------

class PlaceholderInfo(BaseModel):
    index: int
    name: str
    placeholder_type: str
    text_preview: str = Field(description="First 120 chars of the placeholder text")
    width_inches: float | None = None
    height_inches: float | None = None


class ShapeInfo(BaseModel):
    index: int
    name: str
    shape_type: str
    left_inches: float | None = None
    top_inches: float | None = None
    width_inches: float | None = None
    height_inches: float | None = None
    has_text: bool = False
    text_preview: str = ""


class TableInfoReport(BaseModel):
    slide_index: int
    rows: int
    columns: int
    headers: list[str]


class ChartInfoReport(BaseModel):
    slide_index: int
    chart_type: str
    has_title: bool
    title: str | None = None


class ImageInfoReport(BaseModel):
    slide_index: int
    name: str
    content_type: str
    width_inches: float | None = None
    height_inches: float | None = None


class SlideInfo(BaseModel):
    index: int
    layout_name: str
    shapes_count: int
    has_notes: bool
    notes_preview: str = ""
    placeholders: list[PlaceholderInfo]
    shapes: list[ShapeInfo]


class InspectionReport(BaseModel):
    filename: str
    file_size_bytes: int
    author: str | None = None
    subject: str | None = None
    title: str | None = None
    slide_count: int
    slide_width_inches: float
    slide_height_inches: float
    slides: list[SlideInfo]
    tables: list[TableInfoReport]
    charts: list[ChartInfoReport]
    images: list[ImageInfoReport]


class ValidationIssue(BaseModel):
    """A single issue found during integrity validation."""
    slide_index: int | None = Field(
        default=None,
        description="Slide index where the issue occurs (None = presentation-level)",
    )
    severity: ValidationSeverity = Field(...)
    category: str = Field(..., description="Issue category (e.g. 'overlap', 'font', 'missing')")
    message: str = Field(..., description="Human-readable description of the issue")


class IntegrityReport(BaseModel):
    """Full integrity validation report."""
    filename: str
    slide_count: int
    issues: list[ValidationIssue]
    passed: bool = Field(description="True if no errors found (warnings are OK)")
    summary: str = Field(description="One-line summary of validation results")
