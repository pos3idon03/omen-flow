"""Professional PowerPoint presentation theme definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PptxTheme:
    """A complete visual theme for a PowerPoint presentation."""

    name: str
    # Title slide
    title_font: str
    title_size_pt: float
    title_color: str
    title_bold: bool
    subtitle_font: str
    subtitle_size_pt: float
    subtitle_color: str
    # Body / content
    body_font: str
    body_size_pt: float
    body_color: str
    # Heading on content slides
    heading_font: str
    heading_size_pt: float
    heading_color: str
    heading_bold: bool
    # Backgrounds
    title_slide_bg: str
    content_slide_bg: str
    # Accent colors for shapes and charts
    accent_colors: tuple[str, ...]
    # Table styling
    table_header_bg: str
    table_header_color: str
    table_row_alt_bg: str | None
    table_border_color: str
    # Shape defaults
    shape_fill: str
    shape_border: str
    shape_text_color: str

    # --- Enhanced styling fields ---
    # Text formatting
    line_spacing_pt: float = 18.0
    paragraph_spacing_before_pt: float = 6.0
    paragraph_spacing_after_pt: float = 4.0
    bullet_indent_per_level_emu: int = 457200  # 0.5in

    # Shape effects
    shape_shadow: bool = True
    shape_shadow_color: str = "000000"
    shape_shadow_blur_pt: float = 4.0
    shape_shadow_offset_pt: float = 3.0
    shape_corner_radius_emu: int = 91440  # ~0.1in

    # Text box margins (inches)
    text_margin_left: float = 0.15
    text_margin_top: float = 0.1
    text_margin_right: float = 0.15
    text_margin_bottom: float = 0.1

    # Background gradients (None = solid fill)
    title_slide_gradient: tuple[str, str] | None = None
    content_slide_gradient: tuple[str, str] | None = None

    extra: dict[str, Any] = field(default_factory=dict)


THEMES: dict[str, PptxTheme] = {
    "corporate_blue": PptxTheme(
        name="Corporate Blue",
        title_font="Calibri",
        title_size_pt=40,
        title_color="FFFFFF",
        title_bold=True,
        subtitle_font="Calibri",
        subtitle_size_pt=22,
        subtitle_color="D6E4F0",
        body_font="Calibri",
        body_size_pt=18,
        body_color="333333",
        heading_font="Calibri",
        heading_size_pt=32,
        heading_color="1F3864",
        heading_bold=True,
        title_slide_bg="2F5496",
        content_slide_bg="FFFFFF",
        accent_colors=("2F5496", "4472C4", "5B9BD5", "8FAADC", "BDD7EE", "1F3864"),
        table_header_bg="2F5496",
        table_header_color="FFFFFF",
        table_row_alt_bg="D6E4F0",
        table_border_color="8FAADC",
        shape_fill="4472C4",
        shape_border="2F5496",
        shape_text_color="FFFFFF",
        line_spacing_pt=21.6,
        paragraph_spacing_before_pt=6.0,
        paragraph_spacing_after_pt=4.0,
        shape_shadow=True,
        shape_shadow_color="1F3864",
        shape_shadow_blur_pt=4.0,
        shape_shadow_offset_pt=3.0,
        shape_corner_radius_emu=91440,
        text_margin_left=0.15,
        text_margin_top=0.1,
        text_margin_right=0.15,
        text_margin_bottom=0.1,
        title_slide_gradient=("1F3864", "2F5496"),
        content_slide_gradient=None,
    ),
    "modern_dark": PptxTheme(
        name="Modern Dark",
        title_font="Aptos",
        title_size_pt=44,
        title_color="F2F2F2",
        title_bold=True,
        subtitle_font="Aptos",
        subtitle_size_pt=24,
        subtitle_color="AAAAAA",
        body_font="Aptos",
        body_size_pt=18,
        body_color="E0E0E0",
        heading_font="Aptos",
        heading_size_pt=34,
        heading_color="F2F2F2",
        heading_bold=True,
        title_slide_bg="1A1A1A",
        content_slide_bg="2D2D2D",
        accent_colors=("00B4D8", "0096C7", "48CAE4", "90E0EF", "CAF0F8", "023E8A"),
        table_header_bg="1A1A1A",
        table_header_color="F2F2F2",
        table_row_alt_bg="3A3A3A",
        table_border_color="555555",
        shape_fill="00B4D8",
        shape_border="0096C7",
        shape_text_color="FFFFFF",
        line_spacing_pt=21.6,
        paragraph_spacing_before_pt=8.0,
        paragraph_spacing_after_pt=4.0,
        shape_shadow=True,
        shape_shadow_color="000000",
        shape_shadow_blur_pt=6.0,
        shape_shadow_offset_pt=4.0,
        shape_corner_radius_emu=137160,  # ~0.15in — larger rounding
        text_margin_left=0.18,
        text_margin_top=0.12,
        text_margin_right=0.18,
        text_margin_bottom=0.12,
        title_slide_gradient=("111111", "1A1A1A"),
        content_slide_gradient=None,
    ),
    "pitch_deck": PptxTheme(
        name="Pitch Deck",
        title_font="Montserrat",
        title_size_pt=44,
        title_color="FFFFFF",
        title_bold=True,
        subtitle_font="Open Sans",
        subtitle_size_pt=22,
        subtitle_color="FFD166",
        body_font="Open Sans",
        body_size_pt=18,
        body_color="333333",
        heading_font="Montserrat",
        heading_size_pt=36,
        heading_color="EF476F",
        heading_bold=True,
        title_slide_bg="073B4C",
        content_slide_bg="FFFFFF",
        accent_colors=("EF476F", "FFD166", "06D6A0", "118AB2", "073B4C", "F78C6B"),
        table_header_bg="073B4C",
        table_header_color="FFFFFF",
        table_row_alt_bg="E8F8F5",
        table_border_color="118AB2",
        shape_fill="EF476F",
        shape_border="073B4C",
        shape_text_color="FFFFFF",
        line_spacing_pt=21.6,
        paragraph_spacing_before_pt=8.0,
        paragraph_spacing_after_pt=6.0,
        shape_shadow=True,
        shape_shadow_color="073B4C",
        shape_shadow_blur_pt=6.0,
        shape_shadow_offset_pt=4.0,
        shape_corner_radius_emu=114300,  # ~0.125in
        text_margin_left=0.2,
        text_margin_top=0.12,
        text_margin_right=0.2,
        text_margin_bottom=0.12,
        title_slide_gradient=("041E29", "073B4C"),
        content_slide_gradient=None,
    ),
    "minimal_clean": PptxTheme(
        name="Minimal Clean",
        title_font="Aptos",
        title_size_pt=40,
        title_color="222222",
        title_bold=False,
        subtitle_font="Aptos",
        subtitle_size_pt=20,
        subtitle_color="888888",
        body_font="Aptos",
        body_size_pt=18,
        body_color="444444",
        heading_font="Aptos",
        heading_size_pt=30,
        heading_color="333333",
        heading_bold=True,
        title_slide_bg="FAFAFA",
        content_slide_bg="FFFFFF",
        accent_colors=("555555", "888888", "AAAAAA", "CCCCCC", "E0E0E0", "333333"),
        table_header_bg="F5F5F5",
        table_header_color="333333",
        table_row_alt_bg="FAFAFA",
        table_border_color="DDDDDD",
        shape_fill="EEEEEE",
        shape_border="CCCCCC",
        shape_text_color="333333",
        line_spacing_pt=21.6,
        paragraph_spacing_before_pt=4.0,
        paragraph_spacing_after_pt=2.0,
        shape_shadow=False,
        shape_corner_radius_emu=45720,  # ~0.05in — subtle rounding
        text_margin_left=0.12,
        text_margin_top=0.08,
        text_margin_right=0.12,
        text_margin_bottom=0.08,
        title_slide_gradient=None,
        content_slide_gradient=None,
    ),
}


# ---------------------------------------------------------------------------
# Logo position constants (inches from slide edges)
# ---------------------------------------------------------------------------

LOGO_POSITIONS: dict[str, dict[str, float]] = {
    "top_right": {"right_margin": 0.3, "top_margin": 0.3},
    "top_left": {"left_margin": 0.3, "top_margin": 0.3},
    "bottom_right": {"right_margin": 0.3, "bottom_margin": 0.3},
    "bottom_left": {"left_margin": 0.3, "bottom_margin": 0.3},
}


def get_theme(name: str) -> PptxTheme:
    """Look up a theme by name. Raises ValueError if not found."""
    theme = THEMES.get(name)
    if theme is None:
        available = ", ".join(sorted(THEMES.keys()))
        raise ValueError(f"Unknown theme '{name}'. Available: {available}")
    return theme


def list_themes() -> list[str]:
    """Return sorted list of available theme names."""
    return sorted(THEMES.keys())


def get_accent_palette(theme_name: str, count: int) -> list[str]:
    """Return a list of `count` accent colors from the named theme.

    If count exceeds available accents, cycles through them.
    Colors are returned as hex strings without '#'.
    """
    theme = get_theme(theme_name)
    accents = theme.accent_colors
    if not accents:
        return ["4472C4"] * count
    return [accents[i % len(accents)] for i in range(count)]


def compute_logo_position(
    position: str,
    logo_width: float,
    logo_height: float,
    slide_width: float = 13.333,
    slide_height: float = 7.5,
) -> tuple[float, float]:
    """Compute (left, top) in inches for a logo at the given position.

    Returns:
        Tuple of (left_inches, top_inches).
    """
    pos_config = LOGO_POSITIONS.get(position, LOGO_POSITIONS["top_right"])

    if "right_margin" in pos_config:
        left = slide_width - logo_width - pos_config["right_margin"]
    else:
        left = pos_config.get("left_margin", 0.3)

    if "bottom_margin" in pos_config:
        top = slide_height - logo_height - pos_config["bottom_margin"]
    else:
        top = pos_config.get("top_margin", 0.3)

    return (left, top)
