"""Professional Word document theme definitions using python-docx styles."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DocTheme:
    """A complete visual theme for a Word document."""

    name: str
    # Body
    body_font: str
    body_size_pt: float
    body_color: str
    line_spacing: float
    space_after_pt: float
    # Headings
    heading_font: str
    heading1_size_pt: float
    heading2_size_pt: float
    heading3_size_pt: float
    heading_color: str
    heading_bold: bool
    # Title
    title_size_pt: float
    title_color: str
    title_bold: bool
    # Table
    table_style: str | None
    table_header_bg: str | None
    table_header_color: str
    # Header/footer
    header_footer_font: str
    header_footer_size_pt: float
    header_footer_color: str
    extra: dict[str, Any] = field(default_factory=dict)


THEMES: dict[str, DocTheme] = {
    "corporate_blue": DocTheme(
        name="Corporate Blue",
        body_font="Calibri",
        body_size_pt=11,
        body_color="333333",
        line_spacing=1.15,
        space_after_pt=8,
        heading_font="Calibri",
        heading1_size_pt=20,
        heading2_size_pt=16,
        heading3_size_pt=13,
        heading_color="2F5496",
        heading_bold=True,
        title_size_pt=26,
        title_color="1F3864",
        title_bold=True,
        table_style="Table Grid",
        table_header_bg="2F5496",
        table_header_color="FFFFFF",
        header_footer_font="Calibri",
        header_footer_size_pt=9,
        header_footer_color="808080",
    ),
    "modern_dark": DocTheme(
        name="Modern Dark",
        body_font="Aptos",
        body_size_pt=11,
        body_color="262626",
        line_spacing=1.2,
        space_after_pt=10,
        heading_font="Aptos",
        heading1_size_pt=22,
        heading2_size_pt=17,
        heading3_size_pt=14,
        heading_color="2D2D2D",
        heading_bold=True,
        title_size_pt=28,
        title_color="1A1A1A",
        title_bold=True,
        table_style="Table Grid",
        table_header_bg="2D2D2D",
        table_header_color="F2F2F2",
        header_footer_font="Aptos",
        header_footer_size_pt=8,
        header_footer_color="999999",
    ),
    "legal_brief": DocTheme(
        name="Legal Brief",
        body_font="Times New Roman",
        body_size_pt=12,
        body_color="000000",
        line_spacing=1.5,
        space_after_pt=12,
        heading_font="Times New Roman",
        heading1_size_pt=16,
        heading2_size_pt=14,
        heading3_size_pt=13,
        heading_color="000000",
        heading_bold=True,
        title_size_pt=18,
        title_color="000000",
        title_bold=True,
        table_style="Table Grid",
        table_header_bg="1B3A4B",
        table_header_color="FFFFFF",
        header_footer_font="Times New Roman",
        header_footer_size_pt=10,
        header_footer_color="666666",
    ),
    "minimal_clean": DocTheme(
        name="Minimal Clean",
        body_font="Aptos",
        body_size_pt=11,
        body_color="444444",
        line_spacing=1.15,
        space_after_pt=6,
        heading_font="Aptos",
        heading1_size_pt=18,
        heading2_size_pt=15,
        heading3_size_pt=13,
        heading_color="333333",
        heading_bold=True,
        title_size_pt=24,
        title_color="222222",
        title_bold=False,
        table_style="Table Grid",
        table_header_bg="F5F5F5",
        table_header_color="333333",
        header_footer_font="Aptos",
        header_footer_size_pt=8,
        header_footer_color="AAAAAA",
    ),
}


def get_theme(name: str) -> DocTheme:
    """Look up a theme by name. Raises ValueError if not found."""
    theme = THEMES.get(name)
    if theme is None:
        available = ", ".join(sorted(THEMES.keys()))
        raise ValueError(f"Unknown theme '{name}'. Available: {available}")
    return theme


def list_themes() -> list[str]:
    """Return sorted list of available theme names."""
    return sorted(THEMES.keys())
