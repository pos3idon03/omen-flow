"""The parts that show how things hang together: tables, order and choice. Made like those in ``parts``."""

from __future__ import annotations

import re
from html import escape
from typing import Any

from pdf_mcp.designer import fitting
from pdf_mcp.designer.canvas import FONTS, Canvas
from pdf_mcp.designer.fields import Cell, Fields, Flag, Items, LabelOf, OneKind, Number, Report, Text
from pdf_mcp.designer.figures import decimals, told_rows, written
from pdf_mcp.designer.parts import PARTS, UNIT, compose, every, growth, part
from pdf_mcp.designer.stories import _cut
from pdf_mcp.designer.theme import WHITE

_NUMBER = re.compile(r"\W*\d[\d.,\s]*\W*\w{0,3}|-")  # a column with mostly such cells stands to the right


class Mark(Cell):
    """A short text, a number, or yes and no, which become signs."""

    def clean(self, value: Any, name: str, report: Report) -> Any:
        return ("✓" if value else "–") if isinstance(value, bool) else super().clean(value, name, report)


class Row(Items):
    """The cells of a table. One that is left empty, as beside a sum, is not a mistake."""

    def clean(self, value: Any, name: str, report: Report) -> list | None:
        return super().clean(["-" if v is None or v == "" else v for v in value] if isinstance(value, list) else value, name, report)


def _widths(c: Canvas, heads: list[str], rows: list[list[str]], size: float, pad: float) -> list[float]:
    """Each column as wide as its words ask for. No word is broken."""
    def wide(words: str, bold: bool) -> float:
        return fitting.width(words, size, c.theme.font, bold) * 72 / 0.95 + 2 * pad + 1

    least, most = [], []
    for i, head in enumerate(heads):
        cells = [(head, True), *((row[i], True) for row in rows)]
        least.append(max((wide(word, bold) for words, bold in cells for word in words.split() or [""]), default=0))
        most.append(max(wide(words, bold) for words, bold in cells))
    if sum(most) <= c.w:
        spare = (c.w - sum(most)) / len(heads)
        return [one + spare for one in most]
    if sum(least) > c.w:
        return least
    share = (c.w - sum(least)) / max(1, sum(most) - sum(least))
    return [a + (b - a) * share for a, b in zip(least, most)]


def draw_table(c: Canvas, heads: list[str], rows: list[list[str]], *, size: float, head_size: float, pad: float, right: list[bool],
               hot: int = -1, band: bool = True, total: bool = False, widths: list[float] | None = None, name: str = "rows") -> float:
    t, font = c.theme, c.theme.font
    size, head_size = max(7, size * c.k), max(7, head_size * c.k)
    if widths is None:
        widths = _widths(c, heads, rows, size, pad)
        while sum(widths) > c.w + 0.5 and size > 7:
            size = max(7, size - 0.5)
            head_size = min(head_size, size)
            widths = _widths(c, heads, rows, size, pad)
        if sum(widths) > c.w + 0.5:
            c.report(f'"{name}" has more columns, or longer words, than the width holds. Leave out a column or shorten words.')
            widths = [w * c.w / sum(widths) for w in widths]

    first = size if band else 11 * c.k  # the names of the rows

    def tall(cells: list[str], real: float, start: float = 0) -> float:
        sizes = [start or real] + [real] * (len(cells) - 1)
        highest = max(min(99, fitting.lines(words, one, max(1, w - 2 * pad) / 72, font, True)) * one
                      for words, one, w in zip(cells, sizes, widths))
        return highest * 1.3 + 2 * pad * (0.8 if band else 1)

    head = t.main if band else c.on
    heights = [tall(heads, head_size), *(tall(row, size, first) for row in rows)]
    extra = c.grow / len(rows)
    heights[1:] = [h + extra for h in heights[1:]]
    if band:
        c.box(0, 0, c.w, heights[0], head, corners="{0}pt {0}pt 0 0".format(min(5, c.radius())))
    y = 0.0
    for i, h in enumerate(heights):
        if i > 1 or i and not band:
            c.rule(0, y - 0.4, c.w, t.mute if total and i == len(rows) else "")
        y += h
    if band:
        c.rule(0, y - 0.4, c.w)
    if hot >= 0:
        c.box(sum(widths[:hot]), 0, widths[hot], y, t.main, min(6, c.radius()))

    def cell(tag: str, words: str, i: int, real: float, bold: bool, color: str, on: str) -> str:
        on = t.main if i == hot else on
        ink = t.readable(WHITE if i == hot else color, on, real >= 18 or bold and real >= 14)
        align = "right" if right[i] else "center" if hot >= -1 and not band and i else "start"
        scope = ' scope="col"' if tag == "th" and on == head and bold and color == head_ink else ' scope="row"' if tag == "th" else ""
        return (f'<{tag}{scope} dir="auto" style="padding:0 {pad:.1f}pt;font-size:{real:.2f}pt;font-weight:{700 if bold or i == hot else 400};'
                f'color:#{ink};text-align:{align}">{escape(words)}</{tag}>')

    head_ink = WHITE if band else t.faint(c.on)
    out = ["".join(cell("th", one, i, head_size, True, head_ink, head) if one else "<td></td>" for i, one in enumerate(heads))]
    for number, row in enumerate(rows, 1):
        last = total and number == len(rows)
        out.append("".join(cell("th" if not i else "td", one, i, (size if i else first), not i or last,
                                t.ink(c.on) if not i or last or not band else t.body(c.on), c.on) for i, one in enumerate(row)))
    cols = "".join(f'<col style="width:{w:.2f}pt">' for w in widths)
    trs = [f'<tr style="height:{h:.2f}pt">{one}</tr>' for h, one in zip(heights, out)]
    family = FONTS[font].replace('"', "'")
    c.out.append(f'<table style="left:0;top:0;width:{c.w:.2f}pt;height:{y:.2f}pt;font-family:{family}"><colgroup>{cols}</colgroup>'
                 f'<thead>{trs[0]}</thead><tbody>{"".join(trs[1:])}</tbody></table>')
    return y


def _told(c: Canvas, row: dict) -> list[str]:
    """The numbers of a row with the same decimals."""
    unit = row.get("unit", "")
    places = decimals([v for v in row["values"] if not isinstance(v, str)], unit or row["label"])
    return [v if isinstance(v, str) else written(v, c.language, unit, places) for v in row["values"]]


def _full_rows(p: dict, name: str, report: Report) -> None:
    for at, row in enumerate(p["rows"], 1):
        if len(row) != len(p["columns"]):
            report(f'"{name} rows {at}" needs {len(p["columns"])} cells, one for each column, not {len(row)}.')


def _split_rows(p: dict, fits) -> tuple[dict, dict] | None:
    count = _cut(p["rows"], lambda some: fits({**p, "rows": some, "total": False}))
    if count < 3:
        return None
    count = min(count, len(p["rows"]) - 2)  # never one row alone on the next page
    if count < 3:
        return None
    return ({**p, "rows": p["rows"][:count], "total": False},
            {**{key: value for key, value in p.items() if key not in ("title", "text")}, "rows": p["rows"][count:]})


@part("table", "Cells are texts or plain numbers, - for an empty one. total: the last row is the sum", {
    "columns": Items(2, 7, Text(20)), "rows": Items(1, 60, Row(2, 7, Cell(60))), "total": Flag()}, grows=30, split=_split_rows,
      check=_full_rows)
def table(c: Canvas, p: dict) -> float:
    rows = told_rows(p["columns"], p["rows"], c.language)
    right = [i > 0 and sum(bool(_NUMBER.fullmatch(row[i])) for row in rows) * 2 > len(rows) for i in range(len(p["columns"]))]
    return draw_table(c, p["columns"], rows, size=10, head_size=9.5, pad=6.5, right=right, total=p.get("total", False))


def _as_many_values(p: dict, name: str, report: Report) -> None:
    for at, row in enumerate(p["rows"], 1):
        if len(row["values"]) != len(p["columns"]):
            report(f'"{name} rows {at} values" needs one value for each column: {len(p["columns"])}, not {len(row["values"])}.')


@part("comparison", "Options against criteria, or a few measures over years; highlight the column that matters. A value is a number, a "
                    "word or two, or true/false", {
    "columns": Items(2, 4, Text(16)),
    "rows": Items(1, 8, Fields({"label": Text(30), "unit": UNIT, "values": Items(2, 4, Mark(18))})),
    "highlight": LabelOf("columns")}, grows=60, check=_as_many_values)
def comparison(c: Canvas, p: dict) -> float:
    told = [_told(c, row) for row in p["rows"]]
    first = min(c.w * 0.36, max(fitting.width(one, 11 * c.k, c.theme.font, True) * 80 for one in every(p["rows"], "label")) + 14)
    each = (c.w - first) / len(p["columns"])
    short = max(len(one) for row in told for one in row) <= 7
    size = c.size_for(sum(told, []), each - 12, 18 if short else 11.5, 8, bold=True, most=1 if short else 2) / c.k
    heads = c.size_for(p["columns"], each - 12, 11, 8, bold=True, most=2) / c.k
    return draw_table(c, ["", *p["columns"]], [[label, *row] for label, row in zip(every(p["rows"], "label"), told)], size=size,
                      head_size=heads, pad=6, right=[False] * 5, band=False, widths=[first] + [each] * len(p["columns"]),
                      hot=p["columns"].index(p["highlight"]) + 1 if "highlight" in p else -1)


@part("steps", "What to do, or how it works, in order", {"steps": Items(2, 6, Fields({
    "title": Text(30), "text": Text(130, optional=True)}))}, grows=40)
def steps(c: Canvas, p: dict) -> float:
    t, entries, gap = c.theme, p["steps"], 13
    if c.w < 330 or len(entries) == 5:
        return _numbered(c, entries)
    per = {2: 2, 3: 3, 4: 4 if c.w > 650 else 2, 6: 3}[len(entries)]
    w, rows, pad = (c.w - gap * (per - 1)) / per, -(-len(entries) // per), 17
    room, y = w - 2 * pad, 0.0
    tones = ([t.dark, t.main, t.pale] * 2 if per == 3 else [t.dark, t.main, t.pale, t.soft]) if t.mood == "bold" else t.shades(len(entries))
    size = c.size_for(every(entries, "title"), room, 13, 10, bold=True, most=3)
    for at in range(0, len(entries), per):
        made = []
        for i, entry in enumerate(entries[at:at + per], at + 1):
            d = c.inside(room, c.card(tones[i - 1]) if tones[i - 1] != WHITE else WHITE)
            tall = d.text(str(i), 0, 0, room, 34, bold=True, leading=1, color=t.label(d.on) if not t.mood == "bold" or d.on == t.pale else WHITE) + 9
            tall += d.text(entry["title"], 0, tall, room, size, exact=True, bold=True, tag="h3", color=t.ink(d.on), leading=1.25,
                           name=f"steps {i} title", most=4)
            if entry.get("text"):
                tall += 5 + d.text(entry["text"], 0, tall + 5, room, 10, name=f"steps {i} text")
            made.append((d, tall))
        h = max(tall for _, tall in made) + 2 * pad + c.grow / rows
        for i, (d, tall) in enumerate(made):
            c.block(i * (w + gap), y, w, h, d.on)
            c.put(d, i * (w + gap) + pad, y + pad, room, tall)
        y += h + gap
    return y - gap


def _numbered(c: Canvas, entries: list[dict]) -> float:
    t, y, side, more = c.theme, 0.0, 24, c.grow / len(entries)
    for i, entry in enumerate(entries, 1):
        on = c.card(t.main)
        c.box(0, y, side, side, on, side if t.radius else 0)
        c.text(str(i), 0, y + 4, side, 12 / c.k, bold=True, leading=1.3, color=WHITE, on=on, align="center")
        tall = c.text(entry["title"], side + 12, y + 3, c.w - side - 12, 12, bold=True, tag="h3", color=t.ink(c.on), leading=1.25,
                      name=f"steps {i} title") + 3
        if entry.get("text"):
            tall += 3 + c.text(entry["text"], side + 12, y + tall + 3, min(c.w - side - 12, 420), 10, name=f"steps {i} text")
        y += max(tall, side) + 13 + more
    return y - 13


def _split_events(p: dict, fits) -> tuple[dict, dict] | None:
    count = min(_cut(p["events"], lambda some: fits({**p, "events": some})), len(p["events"]) - 2)
    if count < 2:
        return None
    rest = {key: value for key, value in p.items() if key not in ("title", "text")}
    return {**p, "events": p["events"][:count]}, {**rest, "events": p["events"][count:]}


@part("timeline", "Dated milestones, or the programme of an event", {
    "events": Items(2, 10, Fields({"date": Text(16), "title": Text(50), "text": Text(130, optional=True)})),
    "highlight": LabelOf("events", "date")}, grows=90, split=_split_events)
def timeline(c: Canvas, p: dict) -> float:
    t, events = c.theme, p["events"]
    room = c.w * 0.3
    size = c.size_for(every(events, "date"), room, 13, 9, bold=True, most=2)
    first = min(room, max(fitting.width(one, size, t.font, True) * 78 for one in every(events, "date")) + 4)
    left, y, dots, more = first + 34, 0.0, [], c.grow / max(1, len(events) - 1)
    w = min(c.w - left, 400)
    for i, event in enumerate(events, 1):
        c.text(event["date"], 0, y, first, size, exact=True, bold=True, color=t.label(c.on), leading=1.25, name=f"events {i} date", most=2)
        hot = event["date"] == p.get("highlight")
        dots.append((y + size * 0.62, hot))
        tall = c.text(event["title"], left, y, w, 12, bold=True, tag="h3", color=t.ink(c.on), leading=1.3, name=f"events {i} title", most=3)
        if event.get("text"):
            tall += 2 + c.text(event["text"], left, y + tall + 2, w, 10, leading=1.4, name=f"events {i} text")
        y += max(tall, size * 1.3) + 13 + more
    c.box(first + 15, dots[0][0], 1.5, dots[-1][0] - dots[0][0], t.soft)
    for middle, hot in dots:
        r = 6.5 if hot else 4.5
        c.box(first + 15.75 - r, middle - r, 2 * r, 2 * r, t.accent if hot else t.main, r)
    return y - 13 - more


@part("pricing", "Plans or packages with their price", {
    "plans": Items(2, 4, Fields({"name": Text(20), "price": Text(14), "period": Text(24, optional=True),
                                 "items": Items(1, 6, Text(40))})), "highlight": LabelOf("plans", "name")}, grows=40, beside=False)
def pricing(c: Canvas, p: dict) -> float:
    t, plans, gap, pad, made = c.theme, p["plans"], 12, 16, []
    per = len(plans) if c.w / len(plans) > 135 else 2
    w, rows = (c.w - gap * (per - 1)) / per, -(-len(plans) // per)
    room = w - 2 * pad
    size = c.size_for(every(plans, "price"), room, 28, 13, bold=True)
    for i, plan in enumerate(plans, 1):
        hot = plan["name"] == p.get("highlight")
        d = c.inside(room, t.strong if hot else c.card(t.quiet) if t.quiet != WHITE else WHITE)
        y = d.text(plan["name"], 0, 0, room, 12, bold=True, tag="h3", color=t.label(d.on), leading=1.3, name=f"plans {i} name", most=2)
        y += 5 + d.text(plan["price"], 0, y + 5, room, size, exact=True, bold=True, color=t.ink(d.on), leading=1.1, role="huge",
                        name=f"plans {i} price", most=1)
        made.append([d, y + 2 + d.text(plan.get("period"), 0, y + 2, room, 9, color=t.faint(d.on), leading=1.3,
                                       name=f"plans {i} period", most=2)])
    top, tall = max(y for _, y in made) + 10, 0.0
    for i, (plan, (d, _)) in enumerate(zip(plans, made), 1):
        d.rule(0, top, room)
        tall = max(tall, top + 11 + d.bullets(plan["items"], 0, top + 11, room, 9.5, name=f"plans {i} items"))
    h = tall + 2 * pad + c.grow / rows
    for i, (d, _) in enumerate(made):
        x, y = i % per * (w + gap), i // per * (h + gap)
        c.block(x, y, w, h, d.on)
        c.put(d, x + pad, y + pad, room, tall)
    return rows * (h + gap) - gap


# Last, so that it knows all the others.
BESIDE = {name: Fields({**one.fields.fields, "width": Number(optional=True, lowest=1, highest=3)}, check=one.fields.check)
          for name, one in PARTS.items() if one.beside and name != "contents"}


@part("row", "2-3 parts side by side, such as a chart and a text; width is relative", {
    "parts": Items(2, 3, OneKind(BESIDE, "part"))}, grows=lambda p: min(130, max(map(growth, p["parts"]))), beside=False)
def row(c: Canvas, p: dict) -> float:
    entries, gap = p["parts"], 26
    shares = [entry.get("width", 1) for entry in entries]
    room, x, made = c.w - gap * (len(entries) - 1), 0.0, []
    for number, (entry, share) in enumerate(zip(entries, shares), 1):
        made.append((x, room * share / sum(shares), entry, f"parts {number}"))
        x += made[-1][1] + gap
    heights = [compose(c, entry, w, 0, name)[1] for _, w, entry, name in made]
    h = max(heights) + c.grow
    titled = any(entry.get("title") for entry in entries)
    for (x, w, entry, name), tall in zip(made, heights):
        d, tall = compose(c, entry, w, min(h - tall, growth(entry)), name)
        c.put(d, x, 0 if titled else (h - tall) / 2, w, tall)
    return h
