"""FastMCP server exposing intent-based PowerPoint presentation tools.

Only high-level, business-intent tools are exposed. Low-level atomic
operations (add_shape, move_shape, etc.) remain as internal helpers in
the presentation_manager module.
"""

from __future__ import annotations

import logging
from typing import Any

import anyio
import anyio.to_thread
from mcp.server.fastmcp import FastMCP

from powerpoint_mcp.schemas import (
    AddExecutiveSummarySlideInput,
    ApplyCorporateScaffoldingInput,
    AutoAlignAndDistributeInput,
    CreateDeckFromOutlineInput,
    CreatePresentationInput,
    GenerateProcessDiagramInput,
    GenerateProSpeakerNotesInput,
    InspectPresentationInput,
    OutlineSlide,
    RebrandPresentationInput,
    SlideDefinition,
    SyncDataToChartInput,
    ValidatePresentationIntegrityInput,
)
from powerpoint_mcp import presentation_manager
from powerpoint_mcp.designer import deck
from powerpoint_mcp.designer.plan import describe

_logger = logging.getLogger(__name__)


class _Server(FastMCP):
    async def list_tools(self) -> list[Any]:
        """Without the tool that only the backend calls, so that no model is offered it."""
        return [tool for tool in await super().list_tools() if tool.name != "check_presentation"]


mcp = _Server("powerpoint-mcp")

_FEW = anyio.CapacityLimiter(4)  # a large file takes hundreds of MB while it is drawn, and the container has 1 GB
_LOOKS = anyio.CapacityLimiter(1)  # of these, so that there is always a place for who makes a file


# ===========================================================================
# Designed decks: the model writes a plan, and the program draws it
# ===========================================================================

@mcp.tool(description=describe())
async def design_presentation(
    filename: str,
    title: str,
    language: str,
    slides: list[dict[str, Any]],
    theme: dict[str, Any] | None = None,
) -> str:
    return await anyio.to_thread.run_sync(deck.design_presentation, filename, title, language, slides, theme, limiter=_FEW)


@mcp.tool(description=f"""Change a deck that design_presentation made. Read it first with read_presentation_plan.

changes is a list of:
{deck.describe_changes()}
All numbers mean the slides as they were before this call. The whole deck is drawn again, with the same look.
A deck that somebody changed by hand is refused, so that their work is not lost.""")
async def revise_presentation(filename: str, changes: list[dict[str, Any]]) -> str:
    return await anyio.to_thread.run_sync(deck.revise_presentation, filename, changes, limiter=_FEW)


@mcp.tool()
async def check_presentation(
    filename: str,
    title: str = "",
    language: str = "",
    slides: list[dict[str, Any]] | None = None,
    theme: dict[str, Any] | None = None,
    changes: list[dict[str, Any]] | None = None,
) -> str:
    """For the backend, not for a model: what design_presentation would refuse, or with ``changes`` revise_presentation.

    It never writes a file.
    """
    async with _LOOKS:
        return await anyio.to_thread.run_sync(
            deck.check_presentation, filename, title, language, slides, theme, changes, limiter=_FEW)


@mcp.tool()
async def read_presentation_plan(filename: str) -> str:
    """Read the plan of a deck that design_presentation made: title, language, theme and each slide by its number.

    Use it before revise_presentation.
    """
    return await anyio.to_thread.run_sync(deck.read_presentation_plan, filename, limiter=_FEW)


# ===========================================================================
# Foundational tools (already intent-level)
# ===========================================================================

@mcp.tool()
async def create_presentation(
    filename: str,
    slides: list[dict[str, Any]],
    title: str | None = None,
    subtitle: str | None = None,
    author: str | None = None,
    subject: str | None = None,
    dimensions: str = "widescreen",
    width_inches: float | None = None,
    height_inches: float | None = None,
) -> str:
    """Create a new PowerPoint presentation (.pptx) with slides and content.

    IMPORTANT: You MUST provide the 'slides' parameter with ALL the
    presentation slides. Each entry becomes a slide with the chosen layout,
    title, and body text. Do NOT create an empty presentation -- always
    include slides with meaningful content.

    Args:
        filename: Output filename ending in .pptx (e.g. 'report.pptx').
        slides: List of slide definitions with ALL presentation content.
            Each dict should have:
            - layout (str, optional): 'title' for title slides,
              'title_content' for heading + body (default), 'section_header',
              'title_only', or 'blank'.
            - title (str): Slide heading/title text.
            - body (str): Slide body/content text. Use newlines for bullet
              points. ALWAYS include meaningful content.
        title: Presentation metadata title (shown in file properties).
        subtitle: Subtitle text for the first slide (if it uses a title layout).
        author: Presentation metadata: author.
        subject: Presentation metadata: subject.
        dimensions: Slide dimensions: 'widescreen' (13.33x7.5, default),
                    'standard' (10x7.5), or 'custom'.
        width_inches: Custom slide width in inches (required when dimensions='custom').
        height_inches: Custom slide height in inches (required when dimensions='custom').

    Returns:
        Success message with presentation summary including slide count.
        Use inspect_presentation afterwards to verify correctness.
    """
    inp = CreatePresentationInput(
        filename=filename,
        slides=[SlideDefinition(**s) for s in slides],
        title=title,
        subtitle=subtitle,
        author=author,
        subject=subject,
        dimensions=dimensions,
        width_inches=width_inches,
        height_inches=height_inches,
    )
    return presentation_manager.create_presentation(inp)


@mcp.tool()
async def inspect_presentation(filename: str) -> str:
    """Inspect a PowerPoint presentation and produce a detailed report.

    !IMPORTANT: Use this tool after creating or editing a presentation to
    verify correctness before delivering to the user.

    The report is returned as structured JSON containing:
    - Presentation metadata (title, author, subject)
    - Slide count, dimensions (width x height)
    - Per-slide details: layout, shapes, placeholders, notes
    - All tables with dimensions, headers, and slide location
    - All charts with type, title, and slide location
    - All embedded images with names and content types

    Args:
        filename: Existing .pptx filename (e.g. 'report.pptx').

    Returns:
        JSON inspection report with presentation details.
    """
    inp = InspectPresentationInput(filename=filename)
    return presentation_manager.inspect_presentation(inp)


# ===========================================================================
# Category 1: Narrative & Structure Tools
# ===========================================================================

@mcp.tool()
async def create_deck_from_outline(
    filename: str,
    outline: list[dict[str, Any]],
    theme_name: str = "corporate_blue",
    author: str | None = None,
    subject: str | None = None,
) -> str:
    """Create an entire presentation from a high-level JSON outline.

    Instead of adding slides individually, provide the full story structure.
    The tool automatically selects the best slide layout for each entry
    (e.g. TITLE_CONTENT for bullets, TWO_CONTENT for comparisons) and
    applies a professional theme.

    Args:
        filename: Output filename ending in .pptx (e.g. 'strategy_deck.pptx').
        outline: Ordered list of slide definitions. Each dict should have:
            - title (str): Slide heading text (required).
            - bullets (list[str], optional): Key bullet points for the slide.
            - visual_type (str, optional): Layout hint. One of:
              'bullets' (default, heading + body), 'two_column' (side-by-side),
              'chart' (title-only with space for chart), 'diagram' (title-only with
              space for a diagram), 'image_only' (blank for images), 'blank'.
            - speaker_notes (str, optional): Notes for the presenter.
        theme_name: Professional theme to apply across all slides.
            Options: 'corporate_blue', 'modern_dark', 'pitch_deck', 'minimal_clean'.
        author: Presentation metadata author.
        subject: Presentation metadata subject.

    Returns:
        Confirmation with slide count and applied theme.
    """
    inp = CreateDeckFromOutlineInput(
        filename=filename,
        outline=[OutlineSlide(**s) for s in outline],
        theme_name=theme_name,
        author=author,
        subject=subject,
    )
    return presentation_manager.create_deck_from_outline(inp)


@mcp.tool()
async def add_executive_summary_slide(
    filename: str,
    summary_text: str,
    key_takeaways: list[str] | None = None,
    title: str = "Executive Summary",
    insert_at: int | None = None,
) -> str:
    """Add a professionally formatted executive summary slide.

    Creates a slide with the summary body text and a highlighted "Key
    Takeaways" box at the bottom with bullet points on a blue background.
    The layout is computed automatically -- no coordinates needed.

    Args:
        filename: Existing .pptx filename.
        summary_text: Main summary body text. Use newlines for paragraphs.
        key_takeaways: Key points shown in a highlighted call-out box.
            Each string becomes a bullet point.
        title: Slide title text (default: 'Executive Summary').
        insert_at: 0-based position to insert the slide (None = append).

    Returns:
        Confirmation of slide added with takeaway count.
    """
    inp = AddExecutiveSummarySlideInput(
        filename=filename,
        summary_text=summary_text,
        key_takeaways=key_takeaways or [],
        title=title,
        insert_at=insert_at,
    )
    return presentation_manager.add_executive_summary_slide(inp)


@mcp.tool()
async def apply_corporate_scaffolding(
    filename: str,
    presentation_title: str,
    subtitle: str | None = None,
    author_name: str | None = None,
    contact_info: str | None = None,
    theme_name: str = "corporate_blue",
) -> str:
    """Add standard corporate structure to an existing presentation.

    Automatically prepends a Title slide and Table of Contents slide
    (populated from existing slide titles), and appends a professional
    "Thank You / Contact" closing slide. Also applies the specified theme.

    Use this AFTER building content slides to wrap them in a polished
    corporate structure.

    Args:
        filename: Existing .pptx filename.
        presentation_title: Main title shown on the title slide.
        subtitle: Subtitle text on the title slide.
        author_name: Author name shown on title and closing slides.
        contact_info: Contact details for the closing slide (email, phone, etc.).
        theme_name: Theme to apply. Options: 'corporate_blue', 'modern_dark',
            'pitch_deck', 'minimal_clean'.

    Returns:
        Confirmation with TOC entry count and theme applied.
    """
    inp = ApplyCorporateScaffoldingInput(
        filename=filename,
        presentation_title=presentation_title,
        subtitle=subtitle,
        author_name=author_name,
        contact_info=contact_info,
        theme_name=theme_name,
    )
    return presentation_manager.apply_corporate_scaffolding(inp)


# ===========================================================================
# Category 2: Intelligent Visualization Tools
# ===========================================================================

@mcp.tool()
async def generate_process_diagram(
    filename: str,
    slide_index: int,
    steps: list[str],
    title: str | None = None,
    direction: str = "horizontal",
    style: str = "chevron",
    color_scheme: str = "corporate_primary",
) -> str:
    """Create a professional process/flow diagram from a list of steps.

    Instead of manually placing shapes and arrows, describe the process
    and the tool computes exact spacing, alignment, and connections.

    Example: "Create a 4-step horizontal process for Procurement using
    blue chevrons" -> steps=["Request", "Approve", "Order", "Receive"],
    direction="horizontal", style="chevron".

    Args:
        filename: Existing .pptx filename.
        slide_index: 0-based index of a blank slide to draw on.
        steps: Ordered list of process step labels (at least 2).
        title: Optional diagram title at the top of the slide.
        direction: Layout direction: 'horizontal' (left-to-right) or
            'vertical' (top-to-bottom).
        style: Shape style for steps: 'chevron' (pointed arrows),
            'circle' (ovals), 'rectangle' (rounded boxes), 'arrow' (arrows).
        color_scheme: Color scheme from theme accents. Use 'corporate_primary'
            for the default theme palette.

    Returns:
        Confirmation with step count and layout details.
    """
    inp = GenerateProcessDiagramInput(
        filename=filename,
        slide_index=slide_index,
        steps=steps,
        title=title,
        direction=direction,
        style=style,
        color_scheme=color_scheme,
    )
    return presentation_manager.generate_process_diagram(inp)


@mcp.tool()
async def sync_data_to_chart(
    filename: str,
    slide_index: int,
    data: list[dict[str, Any]],
    title: str | None = None,
    chart_type: str | None = None,
    color_scheme: str = "corporate_primary",
) -> str:
    """Insert a chart from structured data with intelligent type selection.

    Provide a JSON dataset and the tool will:
    1. Auto-detect the best chart type (or use your override)
    2. Prevent misuse (e.g. no pie chart for 50 items)
    3. Apply a professional color palette from the theme
    4. Position the chart optimally on the slide

    The first key in each data dict is the category; remaining keys are
    series values.

    Args:
        filename: Existing .pptx filename.
        slide_index: 0-based slide index.
        data: Rows of data as dicts. Example:
            [{"Quarter": "Q1", "Revenue": 100, "Costs": 80},
             {"Quarter": "Q2", "Revenue": 120, "Costs": 85}]
            First key ("Quarter") = categories, rest = data series.
        title: Chart title displayed above the chart.
        chart_type: Force a specific chart type: 'bar', 'column', 'line',
            'pie', 'area', 'scatter', 'doughnut'. None = auto-detect best fit.
        color_scheme: Color scheme from theme (default: 'corporate_primary').

    Returns:
        Confirmation with chart type, series count, and category count.
    """
    inp = SyncDataToChartInput(
        filename=filename,
        slide_index=slide_index,
        data=data,
        title=title,
        chart_type=chart_type,
        color_scheme=color_scheme,
    )
    return presentation_manager.sync_data_to_chart(inp)


@mcp.tool()
async def auto_align_and_distribute_elements(
    filename: str,
    slide_index: int,
    strategy: str = "grid",
    exclude_title: bool = True,
) -> str:
    """Automatically align and distribute all elements on a slide.

    Instead of calling move_shape multiple times, call this once to
    "clean up" a slide. The tool detects all shapes and applies uniform
    alignment with proper spacing.

    Args:
        filename: Existing .pptx filename.
        slide_index: 0-based slide index to clean up.
        strategy: Alignment strategy:
            - 'grid': Arrange shapes in a balanced grid layout.
            - 'center_all': Center all shapes in the middle of the slide.
            - 'distribute_horizontal': Space shapes evenly left-to-right.
            - 'distribute_vertical': Space shapes evenly top-to-bottom.
        exclude_title: If true (default), leave title placeholders in place
            and only align content shapes.

    Returns:
        Confirmation with count of shapes aligned and strategy used.
    """
    inp = AutoAlignAndDistributeInput(
        filename=filename,
        slide_index=slide_index,
        strategy=strategy,
        exclude_title=exclude_title,
    )
    return presentation_manager.auto_align_and_distribute_elements(inp)


# ===========================================================================
# Category 3: Professional Polish & Compliance
# ===========================================================================

@mcp.tool()
async def rebrand_presentation(
    filename: str,
    theme_name: str,
    logo_path: str | None = None,
    logo_position: str = "top_right",
    logo_width_inches: float = 1.2,
) -> str:
    """Rebrand a presentation with a new theme, fonts, colors, and logo.

    Goes beyond simple theming: updates font pairings across all slides,
    ensures shape fills match the corporate palette, and optionally places
    a logo on every slide in a consistent position.

    Args:
        filename: Existing .pptx filename.
        theme_name: Target brand theme: 'corporate_blue', 'modern_dark',
            'pitch_deck', 'minimal_clean'.
        logo_path: Logo image filename in the shared workdir (e.g. 'logo.png').
            If provided, the logo is placed on every slide.
        logo_position: Corner for the logo: 'top_right' (default),
            'top_left', 'bottom_right', 'bottom_left'.
        logo_width_inches: Logo display width in inches (height scales
            proportionally). Default: 1.2.

    Returns:
        Confirmation with theme applied and logo status.
    """
    inp = RebrandPresentationInput(
        filename=filename,
        theme_name=theme_name,
        logo_path=logo_path,
        logo_position=logo_position,
        logo_width_inches=logo_width_inches,
    )
    return presentation_manager.rebrand_presentation(inp)


@mcp.tool()
async def generate_pro_speaker_notes(
    filename: str,
    style: str = "talk_track",
    overwrite_existing: bool = False,
) -> str:
    """Auto-generate professional speaker notes for all slides.

    Summarizes each slide's visible content into structured presenter
    notes. Useful for preparing a deck for delivery.

    Args:
        filename: Existing .pptx filename.
        style: Notes format style:
            - 'talk_track': Actionable "Discuss:" bullet points.
            - 'key_points': Concise bullet-point summary of content.
            - 'timing_cues': Includes timing estimates and transition cues.
        overwrite_existing: If true, replace existing notes. If false
            (default), skip slides that already have notes.

    Returns:
        Confirmation with count of slides updated and skipped.
    """
    inp = GenerateProSpeakerNotesInput(
        filename=filename,
        style=style,
        overwrite_existing=overwrite_existing,
    )
    return presentation_manager.generate_pro_speaker_notes(inp)


@mcp.tool()
async def validate_presentation_integrity(filename: str) -> str:
    """Scan a presentation for common professional errors.

    Checks for issues that would make a deck look unprofessional in
    client-facing situations:
    - Overlapping text boxes or shapes
    - Shapes extending beyond slide boundaries
    - Empty title placeholders
    - Inconsistent font sizes (too many variations)
    - Missing speaker notes

    Returns a structured JSON report with severity levels (error,
    warning, info) and a pass/fail summary.

    Args:
        filename: Existing .pptx filename.

    Returns:
        JSON integrity report with issues found and pass/fail status.
    """
    inp = ValidatePresentationIntegrityInput(filename=filename)
    return presentation_manager.validate_presentation_integrity(inp)
