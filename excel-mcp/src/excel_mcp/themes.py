"""Professional Excel theme definitions using openpyxl styles."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


@dataclass(frozen=True)
class ExcelTheme:
    """A complete visual theme for an Excel worksheet."""

    name: str
    header_font: Font
    header_fill: PatternFill
    header_alignment: Alignment
    header_border: Border
    body_font: Font
    body_alignment: Alignment
    body_border: Border
    alt_row_fill: PatternFill
    freeze_panes: str = "A2"
    extra: dict[str, Any] = field(default_factory=dict)


_thin_side = Side(style="thin", color="CCCCCC")
_thin_border = Border(
    left=_thin_side, right=_thin_side, top=_thin_side, bottom=_thin_side,
)
_medium_bottom = Border(
    left=_thin_side,
    right=_thin_side,
    top=_thin_side,
    bottom=Side(style="medium", color="333333"),
)

THEMES: dict[str, ExcelTheme] = {
    "corporate_blue": ExcelTheme(
        name="Corporate Blue",
        header_font=Font(name="Calibri", size=11, bold=True, color="FFFFFF"),
        header_fill=PatternFill(start_color="2F5496", end_color="2F5496", fill_type="solid"),
        header_alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
        header_border=Border(
            left=Side(style="thin", color="1F3864"),
            right=Side(style="thin", color="1F3864"),
            top=Side(style="thin", color="1F3864"),
            bottom=Side(style="medium", color="1F3864"),
        ),
        body_font=Font(name="Calibri", size=10, color="333333"),
        body_alignment=Alignment(vertical="center", wrap_text=False),
        body_border=_thin_border,
        alt_row_fill=PatternFill(start_color="D6E4F0", end_color="D6E4F0", fill_type="solid"),
    ),
    "modern_dark": ExcelTheme(
        name="Modern Dark",
        header_font=Font(name="Aptos", size=11, bold=True, color="F2F2F2"),
        header_fill=PatternFill(start_color="2D2D2D", end_color="2D2D2D", fill_type="solid"),
        header_alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
        header_border=Border(
            left=Side(style="thin", color="404040"),
            right=Side(style="thin", color="404040"),
            top=Side(style="thin", color="404040"),
            bottom=Side(style="medium", color="00B0F0"),
        ),
        body_font=Font(name="Aptos", size=10, color="262626"),
        body_alignment=Alignment(vertical="center"),
        body_border=Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        ),
        alt_row_fill=PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid"),
    ),
    "financial_report": ExcelTheme(
        name="Financial Report",
        header_font=Font(name="Calibri", size=10, bold=True, color="FFFFFF"),
        header_fill=PatternFill(start_color="1B3A4B", end_color="1B3A4B", fill_type="solid"),
        header_alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
        header_border=Border(
            left=Side(style="thin", color="0D1B2A"),
            right=Side(style="thin", color="0D1B2A"),
            top=Side(style="thin", color="0D1B2A"),
            bottom=Side(style="double", color="0D1B2A"),
        ),
        body_font=Font(name="Calibri", size=10, color="1B1B1B"),
        body_alignment=Alignment(vertical="center"),
        body_border=Border(
            left=Side(style="hair", color="BBBBBB"),
            right=Side(style="hair", color="BBBBBB"),
            top=Side(style="hair", color="BBBBBB"),
            bottom=Side(style="hair", color="BBBBBB"),
        ),
        alt_row_fill=PatternFill(start_color="EDF2F4", end_color="EDF2F4", fill_type="solid"),
        extra={"number_format_currency": '#,##0.00', "number_format_pct": "0.00%"},
    ),
    "minimal_clean": ExcelTheme(
        name="Minimal Clean",
        header_font=Font(name="Aptos", size=11, bold=True, color="333333"),
        header_fill=PatternFill(start_color="F5F5F5", end_color="F5F5F5", fill_type="solid"),
        header_alignment=Alignment(horizontal="left", vertical="center", wrap_text=True),
        header_border=Border(
            bottom=Side(style="medium", color="333333"),
        ),
        body_font=Font(name="Aptos", size=10, color="444444"),
        body_alignment=Alignment(vertical="center"),
        body_border=Border(
            bottom=Side(style="thin", color="E0E0E0"),
        ),
        alt_row_fill=PatternFill(start_color="FAFAFA", end_color="FAFAFA", fill_type="solid"),
    ),
}


def get_theme(name: str) -> ExcelTheme:
    """Look up a theme by name. Raises ValueError if not found."""
    theme = THEMES.get(name)
    if theme is None:
        available = ", ".join(sorted(THEMES.keys()))
        raise ValueError(f"Unknown theme '{name}'. Available: {available}")
    return theme


def list_themes() -> list[str]:
    """Return sorted list of available theme names."""
    return sorted(THEMES.keys())
