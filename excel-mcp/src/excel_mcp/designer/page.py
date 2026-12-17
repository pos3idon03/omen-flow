"""One worksheet: writes cells, charts and pictures at places in rows and columns, and remembers what it wrote."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from typing import Any

from xlsxwriter import Workbook
from xlsxwriter.utility import xl_rowcol_to_cell

from excel_mcp.designer import fitting
from excel_mcp.designer.formulas import Err
from excel_mcp.designer.theme import WHITE, Theme, mix

PT = 0.75  # points in a pixel
PAD = 9  # pixels that an indent takes
_ROOM = 0.95  # of the width: Excel breaks the lines of a text a little earlier than we measure, above all on paper
_LINE = 1.35  # height of a line in sizes of its font, enough for all fonts that we know
_HIGHEST = 540  # pixels that a row of Excel can have
GAP = 18


@dataclass(frozen=True)
class Live:
    """A formula with the value that a program shows which does not calculate."""

    formula: str
    value: Any


@dataclass
class Area:
    """The place of a block."""

    page: Page
    row: int
    spans: list[tuple[int, int]]  # first and last column; one for a block, and one for each card of a row of cards
    widths: list[int]  # of the columns of a table, or of the spans
    lines: list[int]  # heights

    @property
    def col(self) -> int:
        return self.spans[0][0]

    @property
    def last(self) -> int:
        return self.spans[-1][1]


class Pen:
    """The formats of a workbook. The same wish gives the same format."""

    def __init__(self, book: Workbook, theme: Theme):
        self.book, self.theme, self._made = book, theme, {}

    def format(self, **wish: Any) -> Any:
        key = tuple(sorted(wish.items()))
        if key not in self._made:
            look = {"font_name": self.theme.font, "font_size": 10, "font_color": self.theme.text, "valign": "vcenter", **wish}
            large = look["font_size"] >= 18 or bool(look.get("bold")) and look["font_size"] >= 14
            look["font_color"] = self.theme.readable(look["font_color"], look.get("bg_color", WHITE), large)
            form = look.get("num_format")
            if form and look.get("align") == "right":  # room at the right that every program keeps
                look["num_format"] = ";".join(part + "_0" for part in form.split(";"))
            elif look.get("align", "left") == "left" and look.get("indent"):
                look["align"] = "left"
            self._made[key] = self.book.add_format({
                name: f"#{value}" if "color" in name and isinstance(value, str) else value for name, value in look.items()})
        return self._made[key]


@dataclass
class Page:
    pen: Pen
    sheet: Any
    name: str
    last: int = 0  # column of the page
    cells: dict[str, str] = field(default_factory=dict)  # what each cell outside the typed data holds
    inputs: dict[str, str] = field(default_factory=dict)  # the name of the input in a cell
    tables: list[dict[str, Any]] = field(default_factory=list)
    drawings: int = 0

    @property
    def theme(self) -> Theme:
        return self.pen.theme

    def put(self, row: int, first: int, last: int, value: Any, *, mark: bool = True, **look: Any) -> None:
        """Texts are always written as texts: what begins with = + - or @ never becomes a formula."""
        form = self.pen.format(**look)
        if last > first:
            self.sheet.merge_range(row, first, row, last, "", form)
        self._write(row, first, value, form)
        if mark and value is not None and value != "":
            self.cells[xl_rowcol_to_cell(row, first)] = content(value)

    def block(self, row: int, last_row: int, first: int, last: int, value: Any, **look: Any) -> None:
        """One cell over some rows."""
        form = self.pen.format(**look)
        if last > first or last_row > row:
            self.sheet.merge_range(row, first, last_row, last, "", form)
        self._write(row, first, value, form)
        if value is not None and value != "":
            self.cells[xl_rowcol_to_cell(row, first)] = content(value)

    def _write(self, row: int, col: int, value: Any, form: Any) -> None:
        if value is None or value == "":
            self.sheet.write_blank(row, col, None, form)
        elif isinstance(value, Live):
            shown = value.value
            self.sheet.write_formula(row, col, "=" + value.formula, form, "" if shown is None else shown)
        elif isinstance(value, bool):
            self.sheet.write_boolean(row, col, value, form)
        elif isinstance(value, (int, float)):
            self.sheet.write_number(row, col, value, form)
        else:
            self.sheet.write_string(row, col, value, form)

    def fill(self, row: int, first: int, last: int, color: str, **look: Any) -> None:
        for col in range(first, last + 1):
            self.sheet.write_blank(row, col, None, self.pen.format(bg_color=color, **look))

    def height(self, row: int, pixels: int, color: str | None = None) -> None:
        """With a colour, the band goes on to the edge of the window."""
        self.sheet.set_row_pixels(row, min(_HIGHEST, round(pixels)), self.pen.format(bg_color=color) if color else None)

    def table(self, row: int, col: int, last_row: int, last_col: int, about: dict[str, Any]) -> None:
        self.sheet.add_table(row, col, last_row, last_col, about)
        self.tables.append({"name": about["name"], "row": row, "col": col, "count": last_row - row - about["total_row"],
                            "total": about["total_row"], "formulas": [
                                content(Live(entry["formula"][1:], None)) if "formula" in entry else None for entry in about["columns"]]})

    def chart(self, row: int, col: int, chart: Any, about: dict[str, Any]) -> None:
        self.sheet.insert_chart(row, col, chart, about)
        self.drawings += 1

    def picture(self, row: int, col: int, blob: bytes, width: float, height: float, size: tuple[int, int], x: float, y: float,
                alt: str = "") -> None:
        self.drawings += 1
        self.sheet.insert_image(row, col, "picture.png", {
            "image_data": io.BytesIO(blob), "x_offset": x, "y_offset": y, "x_scale": width / size[0], "y_scale": height / size[1],
            "object_position": 3, **({"description": alt} if alt else {"decorative": True})})

    @property
    def line(self) -> str:
        return mix(self.theme.main, WHITE, 0.75)


def content(value: Any) -> str:
    """A short mark of what a cell holds, the same after another program saved the file."""
    if isinstance(value, Live):
        words = "=" + value.formula
    elif isinstance(value, Err) or value is None:
        words = str(value)
    elif isinstance(value, (int, float)):
        words = f"{float(value):.11g}"
    else:
        words = str(value).replace("\r\n", "\n")
    if words.startswith("="):
        words = words.replace(" ", "").replace("_xlfn.", "").replace("_xlws.", "").casefold()
    return hashlib.sha256(words.encode()).hexdigest()[:10]


def width(text: str, size: float, font: str, bold: bool = False) -> float:
    """In pixels."""
    return fitting.width(text, size, font, bold) * 96


def _lines(text: str, size: float, pixels: float, font: str, bold: bool) -> int:
    """Of a paragraph. A word wider than its place is broken."""
    room = max(pixels, 20) * _ROOM
    count = fitting.lines(text, size, room / 96, font, bold)
    return count if count < 999 else int(width(text, size, font, bold) / room * 1.15) + 1


def tall(text: str, size: float, pixels: float, font: str, bold: bool = False) -> int:
    """The height of a text in pixels."""
    count = sum(_lines(part, size, pixels, font, bold) for part in text.split("\n"))
    return min(_HIGHEST, round(count * size * _LINE / PT))
