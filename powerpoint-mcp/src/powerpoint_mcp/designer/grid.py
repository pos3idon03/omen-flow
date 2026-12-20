"""The slide for all that no ready element shows: 1 to 6 blocks in rows.

To add a block, write a function that draws it in a box and put it here with ``@block``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from powerpoint_mcp.designer import fitting
from powerpoint_mcp.designer.canvas import CHART_KINDS, LEFT, ROOM, Canvas
from powerpoint_mcp.designer.elements import BOTTOM, TOP, UNIT, element
from powerpoint_mcp.designer.fields import Cell, Choice, Fields, Flag, Items, Number, OneKind, Report, Text
from powerpoint_mcp.designer.figures import decimals, told_rows, written
from powerpoint_mcp.designer.theme import WHITE, is_dark

GAP, PAD, HEAD = 0.3, 0.3, 0.45
LOWEST_CHART, SLACK = 1.3, 0.05
SMALLEST_QUOTE, QUOTE_MARK, QUOTE_BY = 14, 0.55, 0.45  # its words, and the heights of its mark and of who said it
LARGEST, SMALLEST, BETWEEN = 20, 13, 0.4  # sizes of the running text, and the space between its paragraphs
EVERY = {"title": Text(40, optional=True), "width": Number(optional=True, lowest=1, highest=3), "emphasis": Flag()}


@dataclass(frozen=True)
class Box:
    """The place of a block inside its panel."""

    x: float
    y: float
    w: float
    h: float
    on: str
    size: int  # of the running text, the same for all blocks of the slide
    name: str


@dataclass(frozen=True)
class Block:
    draw: Callable[[Canvas, dict, Box], None]
    line: str
    fields: Fields
    running: Callable[[dict], tuple[list[str], float]] | None  # its running text, and how far that stands in
    tall: float  # the height it should have, for a block without running text
    grows: bool  # takes the height that others leave


BLOCKS: dict[str, Block] = {}


def block(kind: str, line: str, fields: dict[str, Any], *, running=None, tall: float = 2, grows: bool = False,
          check: Callable[[dict, str, Report], None] | None = None):
    def register(draw):
        BLOCKS[kind] = Block(draw, line, Fields({**EVERY, **fields}, check=check), running, tall, grows)
        return draw
    return register


@block("text", "", {"text": Text(300)}, running=lambda b: (b["text"].split("\n"), 0))
def text(c: Canvas, b: dict, at: Box) -> None:
    c.text(b["text"], at.x, at.y, at.w, at.h, at.size, least=SMALLEST, on=at.on, name=f"{at.name} text", gap=BETWEEN)


@block("bullets", "", {"items": Items(2, 6, Text(80))}, running=lambda b: (b["items"], 0.25))
def bullets(c: Canvas, b: dict, at: Box) -> None:
    c.bullets(b["items"], at.x, at.y, at.w, at.h, at.size, least=SMALLEST, on=at.on, name=f"{at.name} items",
              gap=BETWEEN)


@block("number", "", {"number": Text(10), "label": Text(60)}, tall=1.5)
def number(c: Canvas, b: dict, at: Box) -> None:
    tall = min(at.h * 0.55, 1)
    y = at.y if b.get("title") else at.y + max(0, (at.h - tall - 0.8) / 2)
    c.text(b["number"], at.x, y, at.w, tall, 54, least=24, bold=True, on=at.on, valign="middle", name=f"{at.name} number",
           color=WHITE if is_dark(at.on) else c.theme.main)
    c.text(b["label"], at.x, y + tall + 0.05, at.w, at.y + at.h - y - tall - 0.05, 17, least=12, on=at.on,
           name=f"{at.name} label")


@block("quote", "", {"text": Text(160), "by": Text(50, optional=True)}, tall=1.7)
def quote(c: Canvas, b: dict, at: Box) -> None:
    t, by, mark = c.theme, QUOTE_BY if b.get("by") else 0, QUOTE_MARK
    room, large = at.h - mark - by, 36 if at.w > 8 else 24
    tall = c.height([b["text"]], at.w, room, c.size_for([b["text"]], at.w, room, large, SMALLEST_QUOTE))
    y = at.y if b.get("title") else at.y + (room - tall) / 2
    c.quote_mark(at.x, y, 0.22, at.on)
    c.text(b["text"], at.x, y + mark, at.w, tall, large, least=SMALLEST_QUOTE, on=at.on, name=f"{at.name} text", color=t.ink(at.on))
    c.text(b.get("by"), at.x, y + mark + tall + 0.1, at.w, 0.35, 14, least=11, bold=True, on=at.on,
           color=t.faint(at.on), valign="middle", name=f"{at.name} by")


def _full_rows(b: dict, name: str, report: Report) -> None:
    for at, row in enumerate(b["rows"], 1):
        if len(row) != len(b["columns"]):
            report(f'"{name} rows {at}" needs {len(b["columns"])} cells, one for each column, not {len(row)}.')


_NUMBER = re.compile(r"\W*\d[\d.,\s]*\W*\w{0,3}|-")  # a column with mostly such cells stands to the right


@block("table", "Cells are texts or plain numbers, - for an empty one; in a full table about 15 characters each", {
    "columns": Items(2, 6, Text(15)), "rows": Items(1, 8, Items(2, 6, Cell(40)))}, grows=True, check=_full_rows)
def table(c: Canvas, b: dict, at: Box) -> None:
    rows = told_rows(b["columns"], b["rows"], c.language)
    right = [i > 0 and sum(bool(_NUMBER.fullmatch(row[i])) for row in rows) * 2 > len(rows) for i in range(len(b["columns"]))]
    c.table(b["columns"], rows, right, at.x, at.y, at.w, at.h, at.on, at.name)


def _full_series(b: dict, name: str, report: Report) -> None:
    for at, series in enumerate(b["series"], 1):
        if len(series["values"]) != len(b["labels"]):
            report(f'"{name} series {at} values" needs one value for each label: {len(b["labels"])}, '
                   f'not {len(series["values"])}.')
    values = [value for series in b["series"] for value in series["values"]]
    if b["chart"] in ("pie", "stacked") and (min(values) < 0 or not any(values)):
        report(f'"{name}": a {b["chart"]} chart cannot show negative values, or only zeros. Use a column chart.')
    if b["chart"] == "pie" and (len(b["series"]) > 1 or len(b["labels"]) > 6):
        report(f'"{name}": a pie chart shows one series with at most 6 labels.')


@block("chart", "pie: one series, at most 6 labels", {
    "chart": Choice(CHART_KINDS), "unit": UNIT, "labels": Items(2, 12, Text(14)),
    "series": Items(1, 4, Fields({"name": Text(25), "values": Items(2, 12, Number())}))}, grows=True, check=_full_series)
def chart(c: Canvas, b: dict, at: Box) -> None:
    if at.h < LOWEST_CHART or at.w < 2.3:
        return c.report(f'"{at.name}" is too small for a chart. Use at most 2 rows on this slide, at most 2 blocks beside '
                        'the chart, or an own slide for it.')
    if b["chart"] == "pie":
        return _pie(c, b, at)
    c.chart(b["chart"], b["labels"], [(s["name"], s["values"]) for s in b["series"]], at.x, at.y, at.w, at.h,
            alt=b.get("title") or b["series"][0]["name"], unit=b.get("unit", ""), on=at.on, largest=16, label_size=14,
            name=f"{at.name} labels")


def _pie(c: Canvas, b: dict, at: Box) -> None:
    """The names and the numbers stand close to the pie, so that those of small slices never touch."""
    labels, values, colors = b["labels"], b["series"][0]["values"], c.series_colors(at.on)
    side, font = min(at.h, at.w * 0.45, 4), c.theme.font
    told = [written(v, c.language, b.get("unit", ""), decimals(values, b.get("unit", ""))) for v in values]
    room, row = at.w - side - 0.35, min(at.h / len(labels), 0.62)

    def widths(size: int) -> tuple[float, float]:
        return (max(fitting.width(label, size, font) for label in labels) / 0.95 + 0.5,
                max(fitting.width(one, size, font, True) for one in told) / 0.95)

    size = next((s for s in range(min(18, int(row * 50)), 11, -1) if sum(widths(s)) <= room), min(12, int(row * 50)))
    names, numbers = widths(size)
    names = min(names, room - numbers)
    x, y = at.x + max(0, (at.w - side - 0.35 - names - numbers) / 2), at.y + (at.h - row * len(labels)) / 2
    c.chart("pie", labels, [(b["series"][0]["name"], values)], x, at.y + (at.h - side) / 2, side, side,
            alt=b.get("title") or b["series"][0]["name"], unit=b.get("unit", ""), on=at.on)
    for i, (label, one) in enumerate(zip(labels, told)):
        top, left = y + i * row, x + side + 0.35
        c.box(left, top + row / 2 - 0.08, 0.16, 0.16, colors[i])
        c.text(label, left + 0.3, top, names - 0.4, row, size, least=9, on=at.on, valign="middle", name=f"{at.name} labels {i + 1}")
        c.text(one, left + names, top, numbers, row, size, least=9, bold=True, on=at.on, valign="middle", align="right",
               name=f"{at.name} values {i + 1}")


@block("image", "A PNG or JPEG file, cut to fill its place; whole for a diagram or screenshot", {
    "image_path": Text(), "alt": Text(150), "whole": Flag()}, grows=True)
def image(c: Canvas, b: dict, at: Box) -> None:
    c.picture(b["image_path"], b["alt"], at.x, at.y, at.w, at.h, b.get("whole", False), middle=True)


def _at_most_six(p: dict, name: str, report: Report) -> None:
    count = sum(map(len, p["rows"]))
    if count > 6:
        report(f'"rows" may hold 6 blocks in all, not {count}.')


def _left(c: Canvas, b: dict) -> float:
    """How far a block stands in. One on white stands at the margin, under its line."""
    return PAD if b.get("emphasis") or c.theme.card != WHITE else 0


def _inner(c: Canvas, b: dict, w: float, h: float) -> tuple[float, float]:
    """The room inside the panel of a block, below its title."""
    right = PAD if _left(c, b) or not BLOCKS[b["kind"]].grows else 0
    return w - _left(c, b) - right, h - 2 * PAD - (HEAD if b.get("title") else 0)


def _heights(c: Canvas, rows: list[list[dict]], widths: list[list[float]]) -> list[float]:
    """Running text gets what it needs. Pictures, charts and tables get the rest."""
    def need(b: dict, w: float, size: int, share: float) -> float:
        tall = BLOCKS[b["kind"]].tall * share
        if running := BLOCKS[b["kind"]].running:
            words, indent = running(b)
            tall = min(4, fitting.height(words, size, _inner(c, b, w, 0)[0] - indent, c.theme.font, gap=BETWEEN) + 0.05)
        return tall - _inner(c, b, w, 0)[1]

    def need_all(size: int, share: float = 1) -> list[float]:
        return [max(need(b, w, size, share) for b, w in zip(row, room)) for row, room in zip(rows, widths)]

    room = BOTTOM - TOP - GAP * (len(rows) - 1)
    # First the text becomes smaller, then the rest lower.
    tries = [(size, 1) for size in range(17, SMALLEST - 1, -1)] + [(SMALLEST, 0.85), (SMALLEST, 0.7)]
    needs = next((needs for size, share in tries if sum(needs := need_all(size, share)) <= room), need_all(SMALLEST, 0.7))
    heights = _spread(rows, needs, room) if sum(needs) <= room else [tall * room / sum(needs) for tall in needs]
    least = [[_least(c, b, w) for b, w in zip(row, room)] for row, room in zip(rows, widths)]
    if all(one <= tall for row, tall in zip(least, heights) for one, exact in row if exact):
        return heights
    needs = [max(one for one, _ in row) + SLACK for row in least]
    if sum(needs) <= room:
        return _spread(rows, needs, room)
    return _tell_limits(c, rows, widths, needs, room)


def _spread(rows: list[list[dict]], needs: list[float], room: float) -> list[float]:
    grows = [any(BLOCKS[b["kind"]].grows for b in row) for row in rows]
    share = grows if any(grows) else [True] * len(rows)
    return [tall + (room - sum(needs)) * takes / sum(share) for tall, takes in zip(needs, share)]


def _least(c: Canvas, b: dict, w: float) -> tuple[float, bool]:
    """The least height of a block in its panel, and whether it surely does not fit in less."""
    wide, frame = _inner(c, b, w, 0)
    if running := BLOCKS[b["kind"]].running:
        words, indent = running(b)
        return fitting.height(words, SMALLEST, wide - indent, c.theme.font, gap=BETWEEN) - 0.01 - frame, True  # as ``fitting.fits``
    if b["kind"] == "table":
        return c.least_table(b["columns"], told_rows(b["columns"], b["rows"], c.language), wide) - frame, True
    if b["kind"] == "chart":
        return LOWEST_CHART - frame, True
    if b["kind"] == "quote":
        words = fitting.height(b["text"].split("\n"), SMALLEST_QUOTE, wide, c.theme.font)
        return QUOTE_MARK + words + QUOTE_BY * bool(b.get("by")) - 0.01 - frame, True
    return BLOCKS[b["kind"]].tall * 0.7 - frame, False


def _tell_limits(c: Canvas, rows: list[list[dict]], widths: list[list[float]], needs: list[float], room: float) -> list[float]:
    """Reports what to shorten or to move, so that all of it fits after one correction: each limit counts with those of the
    others. The deck is refused then, so the heights are those that each row needs, and only what else is wrong is reported."""
    def floor(b: dict, w: float) -> float:
        """What a block needs when its text is as short as we may ask for: three lines, or one for each item."""
        least = _least(c, b, w)[0]
        if not BLOCKS[b["kind"]].running:
            return least
        words, _ = BLOCKS[b["kind"]].running(b)
        short = (max(3, len(words)) * fitting.LINE + BETWEEN * (len(words) - 1)) * SMALLEST / 72
        return min(least, short - _inner(c, b, w, 0)[1])

    floors = [min(room, max(map(floor, row, wide)) + SLACK) for row, wide in zip(rows, widths)]
    kept = list(range(len(rows)))
    left = room
    while sum(floors[r] for r in kept) > left:  # ends with one row at the latest
        largest = max(kept, key=lambda r: floors[r])
        kept.remove(largest)
        left += GAP
        c.report(f'"rows {largest + 1}" has no room beside the others. Put it on a slide of its own.')

    def heights(level: float) -> list[float]:
        return [max(floors[r], min(needs[r], level)) if r in kept else min(needs[r], room) for r in range(len(rows))]

    low, high = 0.0, max(needs)
    while high - low > 0.01:
        middle = (low + high) / 2
        low, high = (middle, high) if sum(heights(middle)[r] for r in kept) <= left else (low, middle)
    fits = len(kept) == len(rows)
    for r, tall in enumerate(heights(low)):
        for i, (b, w) in enumerate(zip(rows[r], widths[r]), 1):
            if _least(c, b, w)[0] <= tall - SLACK / 2:
                continue
            fits = False
            wide, high = _inner(c, b, w, tall - SLACK)
            if not BLOCKS[b["kind"]].running:
                alone = _least(c, b, ROOM)[0] <= BOTTOM - TOP
                c.report(f'"rows {r + 1} {i}" is a {b["kind"]} too large for ' + (
                    "its place. Put it on a slide of its own." if alone else
                    f'a slide. Use fewer {"rows, columns or " * (b["kind"] == "table")}words.'))
                continue
            words, indent = BLOCKS[b["kind"]].running(b)
            whole, each = "\n".join(words), ""
            if b["kind"] == "bullets":  # the same number of lines for each, so that no item has to go
                lines = (high * 72 / SMALLEST - BETWEEN * (len(words) - 1)) / fitting.LINE
                most = fitting.longest(max(words, key=len), wide - indent, max(1, lines // len(words)) * fitting.LINE * SMALLEST / 72,
                                       SMALLEST, c.theme.font)
                each = " for each item"
            else:
                most = fitting.longest(whole, wide, high, SMALLEST, c.theme.font, gap=BETWEEN)
            field = "items" if each else "text"
            c.report(f'"rows {r + 1} {i} {field}" is too long ({len(whole)} characters). Use at most {most}{each}.')
    return heights(low) if fits else needs


@element("grid", "Free layout, when no other element suits: the program arranges the blocks.", {
    "rows": Items(1, 3, Items(1, 3, OneKind({kind: b.fields for kind, b in BLOCKS.items()}, "block")))},
    check=_at_most_six)
def grid(c: Canvas, p: dict) -> None:
    rows = p["rows"]
    parts = [[b.get("width", 1) for b in row] for row in rows]
    widths = [[(ROOM - GAP * (len(row) - 1)) * part / sum(row) for part in row] for row in parts]
    placed, y = [], TOP
    for r, (row, tall) in enumerate(zip(rows, _heights(c, rows, widths)), 1):
        x = LEFT
        for i, (b, w) in enumerate(zip(row, widths[r - 1]), 1):
            placed.append((b, x, y, w, tall, f"rows {r} {i}"))
            x += w + GAP
        y += tall + GAP

    size = LARGEST
    for b, _, _, w, tall, _ in placed:
        if running := BLOCKS[b["kind"]].running:
            words, indent = running(b)
            inner_w, inner_h = _inner(c, b, w, tall)
            size = min(size, fitting.best_size(words, inner_w - indent, inner_h, size, SMALLEST, c.theme.font,
                                               gap=BETWEEN) or SMALLEST)
    for b, x, y, w, tall, name in placed:
        _panel(c, b, x, y, w, tall, size, name)
    c.source(p.get("source"))


def _panel(c: Canvas, b: dict, x: float, y: float, w: float, h: float, size: int, name: str) -> None:
    t, on, draw = c.theme, c.theme.strong if b.get("emphasis") else c.theme.card, BLOCKS[b["kind"]].draw
    if b["kind"] == "image" and not b.get("title") and not b.get("whole"):
        return draw(c, b, Box(x, y, w, h, on, size, name))
    c.panel(x, y, w, h, on)
    left = x + _left(c, b)
    c.text(b.get("title"), left, y + PAD - 0.05, w - 2 * PAD, 0.35, 17, least=12, bold=True, on=on,
           color=t.label(on), name=f"{name} title")
    inner_w, inner_h = _inner(c, b, w, h)
    draw(c, b, Box(left, y + h - PAD - inner_h, inner_w, inner_h, on, size, name))
