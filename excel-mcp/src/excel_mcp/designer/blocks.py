"""The blocks of a sheet. To add one, write a function that measures it and returns how to draw it, with ``@block``.

The function gets a ``Kit`` with the values of the whole workbook and returns a ``Part``: the widths and heights it needs,
and a function that writes it into the place that the layout found.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from xlsxwriter.utility import xl_rowcol_to_cell as _cell

from excel_mcp.designer import charts, formulas
from excel_mcp.designer.book import PERIODS, Circle, Column, Named, Skip, Table, alike, escaped, finish, gives
from excel_mcp.designer.content import TOTALS, Content, Kept
from excel_mcp.designer.fields import Cell, Choice, Fields, Flag, Items, Number, Report, Text, clean_text
from excel_mcp.designer.figures import _COMMA
from excel_mcp.designer.formulas import BRACES, Err, FormulaError, fold, quoted
from excel_mcp.designer.layout import Part
from excel_mcp.designer.names import ONE_WORD
from excel_mcp.designer.numbers import DAYS, YEAR, is_money, is_no_day, number_format, shown, stored
from excel_mcp.designer.page import PAD, Area, Live, Pen, content, tall, width
from excel_mcp.designer.theme import READABLE, WHITE, contrast, is_dark, mix
from excel_mcp.designer.words import BETWEEN, CHOOSE, NUMBER, TOTAL, say

MAX_ROWS, MAX_INPUT_LIST = 300, 250
LONG = 60  # rows; such a table comes last on its sheet
EVERY = {"title": Text(60, optional=True), "note": Text(140, optional=True), "width": Number(optional=True, lowest=1, highest=3)}


# -- fields that only workbooks have --------------------------------------------------------------------------------


class Name(Text):
    """One word, because formulas use it. ``names.repair`` has been here before."""

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        if isinstance(value, str) and ONE_WORD.fullmatch(clean_text(value)):
            return clean_text(value)
        return report(f'"{name}" must be one word of letters, digits and _, such as net_income.')

    def describe(self) -> str:
        return " (one word)"


class Fixed(Text):
    """Words that Excel shows as they are, in a place that holds no formula: the name of a sheet or a column, a unit, the foot of a page."""

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        text = super().clean(value, name, report)
        if text and BRACES.search(text):
            return report(f'"{name}" cannot hold a formula in braces. Write only words there, and the number in a title, label, note or text.')
        return text


class Heading(Fixed):
    """The name of a column."""

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        text = super().clean(value, name, report)
        if text and (re.search(r'[\[\]@"\n]', text) or len(text) > 80):
            return report(f'"{name}" may have at most 80 characters, and none of [ ] @ ".')
        return text


class Formula(Text):
    def describe(self) -> str:
        return " (formula)"


class Value(Cell):
    """A formula, or a number."""

    def describe(self) -> str:
        return " (formula)"


@dataclass(frozen=True)
class Rows:
    """Lists of cells. They are many, so they are checked without a name for each."""

    optional: bool = True

    def clean(self, value: Any, name: str, report: Report) -> Any:
        if isinstance(value, Kept):
            return value
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_ROWS:
            return report(f'"{name}" must be a list of 1 to {MAX_ROWS} rows. For more, use source_filename.')
        found = []
        for number, row in enumerate(value, 1):
            cells = [self._cell(cell) for cell in row] if isinstance(row, list) and len(row) <= 40 else [...]
            if ... in cells:
                return report(f'"{name} {number}" must be a list of texts, plain numbers or null.')
            found.append(cells)
        return found

    @staticmethod
    def _cell(cell: Any) -> Any:
        if cell is None or isinstance(cell, bool) or isinstance(cell, (int, float)) and abs(cell) < 1e15:
            return cell
        return clean_text(cell) or None if isinstance(cell, str) and len(cell) <= 1000 else ...

    def describe(self) -> str:
        return f" [1-{MAX_ROWS}: list of cells]"


# -- the registry ---------------------------------------------------------------------------------------------------


class Kit:
    """What a block needs to measure and draw itself."""

    def __init__(self, content: Content, pen: Pen, language: str, name: str, report: Report):
        self.content, self.book, self.pen, self.theme, self.language = content, content.book, pen, pen.theme, language
        self.name, self.report = name, report

    def about(self, *keys: Any) -> Report:
        name = " ".join(map(str, (self.name, *keys)))
        return lambda sentence: self.report(f'"{name}": {sentence}')

    def wide(self, words: str, size: float, bold: bool = False) -> float:
        return width(words, size, self.theme.font, bold)

    def tall(self, words: str, size: float, pixels: float, bold: bool = False) -> int:
        return tall(words, size, pixels, self.theme.font, bold)

    def show(self, value: Any, thing: Column | Named) -> str:
        return shown(value, thing.unit, thing.places, self.language)

    def form(self, thing: Column | Named) -> dict[str, str]:
        return {"num_format": number_format(thing.unit, thing.places, self.language)} if thing.unit or not isinstance(
            getattr(thing, "value", 0), str) else {}

    def number(self, words: Any, report: Report, unit: str | None, decimals: int | None) -> Named | None:
        """A value that a block shows: worked out from a formula, or as it was written."""
        thing = Named("", "", report, unit=unit)
        if isinstance(words, (int, float)):
            thing.value, thing.excel = stored(words, unit), ""
        else:
            found = self.work(words, report)
            if not found:
                return None
            node, thing.value = found
            thing.node = node
            thing.unit = unit if unit is not None else self.book.unit(node)
            if is_no_day(thing.value, thing.unit):
                return report(gives(formulas.NUM))
        if decimals is None and thing.node and thing.node[0] == "ref" and thing.node[1].unit == thing.unit:
            decimals = thing.node[1].places  # as in its own cell
        finish(thing, [thing.value], thing.node is None, decimals)
        return thing

    def work(self, words: str, report: Report, table: Table | None = None, row: bool = False) -> tuple[tuple, Any] | None:
        try:
            node = self.book.bind(words, table, row)
            value = self.book.work(node, 0 if row else -1) if not table or table.count else None
        except FormulaError as exc:
            report(f"the formula {exc}.")
            return None
        except (Skip, Circle):  # reported where it comes from
            return None
        if isinstance(value, Err):
            report(gives(value))
            return None
        return node, value

    def live(self, thing: Named) -> Any:
        return Live(self.book.excel(thing.node), thing.value) if thing.node else thing.value

    def label_column(self, chart: dict) -> Column | None:
        """The column that the labels of a chart come from."""
        if "table" not in chart or "rows" in chart:
            return None
        made = self.book.table(chart["table"])
        return self.book.column(made, chart["labels"]) if "labels" in chart else made.columns[0]

    def words(self, text: str | None, *keys: Any) -> Any:
        """A text in which {formulas} stay live. Every text that people read goes through here, or is ``Fixed``."""
        return self._live_words(text, self.about(*keys))

    def label(self, thing: Named) -> Any:
        """The label of an input or a result, which charts and the answer use too."""
        thing.label = self._live_words(thing.label, thing.report)
        return thing.label

    def _live_words(self, text: Any, report: Report) -> Any:
        if not isinstance(text, str) or "{" not in text:
            return text
        pieces = BRACES.split(text)  # words and formulas by turns
        if any("{" in words for words in pieces[::2]):
            report('it has a "{" without its "}". Braces are only for formulas.')
            return text
        things = [self.number(formula, report, None, None) for formula in pieces[1::2]]
        if None in things:
            return text
        for at, thing in enumerate(things):
            pieces[2 * at], pieces[2 * at + 2] = _unit_once(pieces[2 * at], thing, pieces[2 * at + 2], at == 0)
        parts, told = [], []
        for at, words in enumerate(pieces):
            if at % 2:
                thing = things[at // 2]
                parts.append(self._spoken(self.book.excel(thing.node), thing))
                told.append(self._told(thing))
            elif words:
                parts.append(quoted(words))
                told.append(words)
        formula = "&".join(parts)
        if len(formula) > 8000:
            report("it has too many formulas in braces.")
        return Live(formula, "".join(told))

    def _told(self, thing: Named) -> str:
        if thing.unit in DAYS and not isinstance(thing.value, (str, bool)):
            day = formulas.day_of(thing.value or 0)
            return f"{day.day}/{day.month}/{day.year}"
        return self.show(thing.value, thing)

    def _spoken(self, formula: str, thing: Named) -> str:
        """A number inside a sentence, written as the language does, whatever the settings of the computer are."""
        if isinstance(thing.value, (str, bool)):
            return formula if re.fullmatch(r"\w+|[A-Z]+\(.*\)", formula) else f"({formula})"
        if thing.unit in DAYS:
            return f'DAY({formula})&"/"&MONTH({formula})&"/"&YEAR({formula})'
        if thing.unit == YEAR:
            return f'({formula})&""'
        value = f"({formula})*100" if thing.unit == "%" else formula
        places, apart = thing.places, _COMMA.get(self.language, ("", ","))[1]
        whole = f"INT(ROUND(ABS({value}),{places}))" if places else f"ABS({value})"
        words = f"FIXED({whole},0,FALSE)"
        for sign in {",", "."} - {apart}:
            words = f'SUBSTITUTE({words},"{sign}","{apart}")'
        if places:
            point = "," if self.language in _COMMA else "."
            words += f'&"{point}"&RIGHT(FIXED(ABS({value}),{places},TRUE),{places})'
        before, _, after = shown(1, thing.unit, 0, self.language).partition("100" if thing.unit == "%" else "1")
        sign = f'IF(ROUND({value},{places})<0,"−","")'
        return "&".join(filter(None, [sign, quoted(before) if before else "", words, quoted(after) if after else ""]))


def _unit_once(before: str, thing: Named, after: str, first: bool) -> tuple[str, str]:
    """The words around a value without its unit, as in "{cost} €" and "€ {cost}": the value brings it."""
    if not thing.unit or thing.unit in (*DAYS, YEAR) or isinstance(thing.value, (str, bool)):
        return before, after
    unit = re.escape(thing.unit)
    after = re.sub(rf"^[^\S\n]*{unit}(?!\w)", "", after)
    if is_money(thing.unit) and (found := re.search(rf"{unit}[^\S\n]*$", before)):
        rest = before[:found.start()].rstrip()
        if not rest[-1:].isdigit() and (rest or first):  # else it belongs to the number before
            before = before[:found.start()]
    return before, after


@dataclass(frozen=True)
class Block:
    make: Callable[[Kit, dict], Part | None]
    line: str
    fields: Fields


BLOCKS: dict[str, Block] = {}


def block(kind: str, line: str, fields: dict[str, Any], *, check: Callable[[dict, str, Report], None] | None = None):
    def register(make):
        BLOCKS[kind] = Block(make, line, Fields({**EVERY, **fields}, check=check))
        return make
    return register


def text_of(value: Any) -> str:
    return str(value.value) if isinstance(value, Live) else value or ""


# -- cards ----------------------------------------------------------------------------------------------------------

UNIT, DECIMALS = Fixed(12, optional=True), Number(optional=True, lowest=0, highest=4)


@block("figures", "Cards in a row of their own; emphasis marks the one that matters", {"items": Items(1, 5, Fields({
    "label": Text(50), "value": Value(), "unit": UNIT, "decimals": DECIMALS, "note": Text(90, optional=True),
    "emphasis": Flag()}))})
def figures(k: Kit, b: dict) -> Part | None:
    """The largest number on the sheet, with what it means."""
    t, cards = k.theme, []
    for at, item in enumerate(b["items"], 1):
        thing = k.number(item["value"], k.about("items", at, "value"), item.get("unit"), item.get("decimals"))
        cards.append((k.words(item["label"], "items", at, "label"), thing, k.words(item.get("note"), "items", at, "note")))
    if any(thing is None for _, thing, _ in cards):
        return None
    alike((thing, item) for (_, thing, _), item in zip(cards, b["items"]))
    k.content.figures += [(text_of(label), thing) for label, thing, _ in cards]
    marked = any(item.get("emphasis") for item in b["items"])
    grounds = [t.strong if item.get("emphasis") else t.main if t.mood == "bold" and at == 0 else t.quiet
               for at, item in enumerate(b["items"])] if marked or t.mood == "bold" else t.shades(len(cards))
    inner = 2 * PAD + 10

    def lines(widths: list[int]) -> list[int]:
        label = max(k.tall(text_of(label), 10, w - inner, True) for (label, _, _), w in zip(cards, widths))
        note = max(k.tall(text_of(note), 9, w - inner) if note else 0 for (_, _, note), w in zip(cards, widths))
        return [label + 20, 54, note + 16 if note else 12]

    def draw(at: Area) -> None:
        told = [k.show(thing.value, thing) for _, thing, _ in cards]
        size = min(next((s for s in range(32, 13, -1) if k.wide(words, s, True) <= (w - inner) * 0.95), 14)
                   for words, w in zip(told, at.widths))
        for (label, thing, note), on, (first, last) in zip(cards, grounds, at.spans):
            ink = t.readable(t.label(on) if not is_dark(on) else t.faint(on), on)
            big = t.readable(t.ink(on), on, large=True)
            look: dict[str, Any] = {"bg_color": on, "indent": 1, "align": "left"}
            if last < at.last and at.spans[at.spans.index((first, last)) + 1][0] == last + 1:
                look |= {"right": 5, "right_color": WHITE}  # no free column between them
            top = {"top": 2, "top_color": t.dark} if on == WHITE else {}
            at.page.put(at.row, first, last, label, bold=True, font_color=ink, text_wrap=True, valign="vcenter", **look, **top)
            at.page.put(at.row + 1, first, last, k.live(thing), bold=True, font_size=size, font_color=big, **look, **k.form(thing))
            at.page.put(at.row + 2, first, last, note, font_size=9, font_color=t.readable(t.body(on), on), text_wrap=True,
                        **{**look, "valign": "top"})

    return Part(draw, lines, cards=len(cards))


@block("takeaways", "What the numbers mean, in a row of its own", {
    "items": Items(1, 4, Fields({"title": Text(50), "text": Text(180)}))})
def takeaways(k: Kit, b: dict) -> Part | None:
    t, on = k.theme, k.theme.strong
    items = [(k.words(item["title"], "items", at, "title"), k.words(item["text"], "items", at, "text")) for at, item in enumerate(b["items"], 1)]
    inner = 2 * PAD + 14

    def lines(widths: list[int]) -> list[int]:
        return [max(k.tall(text_of(title), 12, w - inner, True) for (title, _), w in zip(items, widths)) + 24,
                max(k.tall(text_of(text), 10, w - inner) for (_, text), w in zip(items, widths)) + 18]

    def draw(at: Area) -> None:
        for line in (0, 1):
            at.page.fill(at.row + line, at.col, at.last, on)
        for (title, text), (first, last) in zip(items, at.spans):
            at.page.put(at.row, first, last, title, bold=True, font_size=12, font_color=t.readable(t.ink(on), on), bg_color=on,
                        indent=1, text_wrap=True)
            at.page.put(at.row + 1, first, last, text, font_color=t.readable(t.body(on), on), bg_color=on, indent=1,
                        text_wrap=True, valign="top")

    return Part(draw, lines, cards=len(items))


@block("text", "Notes, conditions or sources", {"text": Text(600), "emphasis": Flag()})
def text(k: Kit, b: dict) -> Part | None:
    t, value = k.theme, k.words(b["text"], "text")
    on = t.strong if b.get("emphasis") else WHITE
    look = {"indent": 1, "bg_color": on} if b.get("emphasis") else {}

    def needs(widths: list[int]) -> list[int]:
        high = k.tall(text_of(value), 10, sum(widths) - (2 * PAD + 14 if look else 6))
        return [20] * max(1, math.ceil((high + (20 if look else 4)) / 20))

    def draw(at: Area) -> None:
        at.page.block(at.row, at.row + len(at.lines) - 1, at.col, at.last, value, text_wrap=True,
                      valign="vcenter" if look else "top", font_color=t.readable(t.body(on), on), **look)

    return Part(draw, needs, least=220)


# -- tables ---------------------------------------------------------------------------------------------------------

STATES = {"good": "main", "busy": "soft", "quiet": "pale", "bad": "accent"}
COLUMN = Fields({
    "name": Heading(40), "unit": UNIT, "decimals": DECIMALS, "formula": Formula(optional=True), "source": Text(optional=True),
    "total": Text(optional=True), "mark": Text(optional=True), "input": Flag(),
    "options": Items(2, 20, Fixed(30), optional=True),
    "states": Fields({key: Items(1, 5, Fixed(25), optional=True) for key in STATES}, optional=True)})


def _enough(b: dict, name: str, report: Report) -> None:
    for key in ("period", "sort_by", "top"):
        if key in b and "group_by" not in b:
            report(f'"{name} {key}" works only together with "group_by".')


@block("table", "", {
    "name": Name(optional=True), "columns": Items(1, 30, COLUMN, optional=True), "rows": Rows(),
    "source_filename": Text(optional=True), "source_sheet": Text(optional=True), "group_by": Text(optional=True),
    "period": Choice(PERIODS, optional=True), "sort_by": Text(optional=True), "top": Number(optional=True, lowest=1, highest=100),
    "highlight": Formula(optional=True)}, check=_enough)
def table(k: Kit, b: dict) -> Part | None:
    made = k.content.tables[id(b)]
    specs = b.get("columns") or []
    if not made.count or any(column.broken or column.values is None for column in made.columns):
        return None
    marks = [_mark(k, made, column, spec) for column, spec in zip(made.columns, specs)]
    totals = [_total(k, made, column, spec) for column, spec in zip(made.columns, specs)]
    k.content.totals += [total[1] for total in totals if total and made.source]
    strong = k.work(b["highlight"], k.about("highlight"), made, True) if "highlight" in b else None
    lists = [_options(k, column, spec) for column, spec in zip(made.columns, specs)]
    filled, filters = any(totals), made.count >= 12
    t, right = k.theme, [_right(column) for column in made.columns]
    long, plain = made.count > LONG, 10 if made.count > 12 else 10.5
    needs, wraps = [], []
    for column, spec, total in zip(made.columns, specs, totals):
        words = {k.show(value, column) for value in column.values}
        widest = max((k.wide(word, plain, not right[0]) for word in sorted(words, key=len)[-40:]), default=0)
        if total:
            widest = max(widest, k.wide(k.show(total[1].value, total[1]), plain, True))
        head = max(max(k.wide(word, 10, True) for word in column.name.split()) + 4, min(k.wide(column.name, 10, True), 150) * 0.62) \
            + (18 if filters else 0)
        need = max(widest * 1.04, head) + 2 * PAD + 8
        wraps.append(need > 330)
        needs.append(round(min(330, max(need, 62))))

    def lines(widths: list[int]) -> list[int]:
        room = [w - 2 * PAD - 8 for w in widths]
        head = max(k.tall(column.name, 10, w - (18 if filters else 0), True) for column, w in zip(made.columns, room))
        base = 24 if made.count > 12 else 30
        found = [base] * made.count
        for column, w, wrap in zip(made.columns, room, wraps):
            if wrap:
                for at, value in enumerate(column.values):
                    if isinstance(value, str) and len(value) > 12:
                        found[at] = max(found[at], k.tall(value, plain, w, column is made.columns[0]) + 8)
        return [max(34, head + 14), *found, *([base + 4] if filled else [])]

    def place(at: Area) -> None:
        made.sheet, made.first_row, made.first_col = at.page.name, at.row + 1, at.col

    def draw(at: Area) -> None:
        page, first, count = at.page, at.row + 1, made.count
        header = {"bold": True, "font_color": t.readable(WHITE, t.main), "bg_color": t.main, "text_wrap": True}
        about, column_cells = [], []
        for i, (column, spec, total) in enumerate(zip(made.columns, specs, totals)):
            col, side = at.col + i, "right" if right[i] else "left"
            head = page.pen.format(**header, align=side, **(
                {"num_format": "@"} if right[i] and k.wide(column.name, 10, True) < at.widths[i] - 3 * PAD - 18 * filters else {"indent": 1}))
            page.cells[_cell(at.row, col)] = content(column.name)
            look: dict[str, Any] = {"align": side, "font_size": plain, "bottom": 1, "bottom_color": page.line, **k.form(column)}
            if side == "left":
                look["indent"] = 1
            if wraps[i]:
                look["text_wrap"] = True
            if i == 0 and not right[0] and not long:
                look |= {"bold": True, "font_color": t.dark if contrast(t.dark, WHITE) >= READABLE else t.text}
            if spec.get("input"):
                look |= {"font_color": "0000FF"}
            formula = k.book.excel(column.node) if column.node else None
            entry: dict[str, Any] = {"header": column.name, "header_format": head}
            if formula:
                entry["formula"] = "=" + formula
            if total:
                entry |= {"total_function": total[0], "total_value": total[1].value}
            elif filled and i == 0:
                entry["total_string"] = say(k.language, TOTAL)
            about.append(entry)
            kept = made.rows is not None  # the groups are ours, and nobody types over them without being noticed
            cells = [(first + r, value if formula is None else Live(formula, value)) for r, value in enumerate(column.values)]
            column_cells.append((col, look, cells, kept))
        page.table(at.row, at.col, first + count - 1 + filled, at.col + len(about) - 1, {
            "name": made.name, "style": None, "autofilter": filters, "columns": about, "total_row": filled})
        for col, look, cells, kept in column_cells:
            form = page.pen.format(**look)
            for row, value in cells:
                page._write(row, col, value, form)
                if kept and not isinstance(value, Live):
                    page.cells[_cell(row, col)] = content(value)
        if filled:
            _draw_totals(k, at, made, totals, first + count, plain)
        _conditions(k, at, made, marks, specs, b["highlight"] if strong else None)
        for i, (options, spec) in enumerate(zip(lists, specs)):
            if options:
                page.sheet.data_validation(first, at.col + i, first + count - 1, at.col + i, {
                    "validate": "list", "source": options, "error_title": made.columns[i].name[:32],
                    "error_message": say(k.language, CHOOSE), "error_type": "warning"})
            elif spec.get("input") and right[i] and made.columns[i].unit not in DAYS:
                page.sheet.data_validation(first, at.col + i, first + count - 1, at.col + i, {
                    "validate": "decimal", "criteria": "between", "minimum": -1e15, "maximum": 1e15,
                    "error_title": made.columns[i].name[:32], "error_message": say(k.language, NUMBER)})
        page.sheet.ignore_errors({"number_stored_as_text": f"{_cell(at.row, at.col)}:{_cell(first + count, at.last)}"})

    airy = (1, made.count, 46) if made.count <= 12 else None
    return Part(draw, lines, columns=needs, place=place, airy=airy)


def _right(column: Column) -> bool:
    """Numbers stand to the right. Days and years read better at the left."""
    numbers = [v for v in column.values if v is not None]
    return column.unit not in (*DAYS, YEAR) and any(isinstance(v, (int, float)) for v in numbers) and not any(
        isinstance(v, str) and v for v in numbers) or not numbers and column.unit not in (None, *DAYS)


def _total(k: Kit, made: Table, column: Column, spec: dict) -> tuple[str, Named] | None:
    words = spec.get("total")
    if not words:
        return None
    report = lambda sentence: column.report(f"total: {sentence}")  # noqa: E731
    simple = words.lower() in TOTALS
    if simple and words.lower() != "count" and not any(isinstance(v, (int, float)) for v in column.values):
        report("the column holds no numbers. Use count.")
        return None
    name = column.name
    found = k.work(f"{words.upper()}([{name}])" if simple else words, report, made)
    if not found:
        return None
    unit = None if words.lower() == "count" else column.unit
    if is_no_day(found[1], unit):
        return report(gives(formulas.NUM))
    thing = Named("", "", report, unit=unit, value=found[1], node=found[0])
    if unit not in DAYS:
        finish(thing, [found[1]], False, column.places if words.lower() != "count" else 0)
    return (words.lower() if simple else "=" + k.book.excel(found[0])), thing


def _draw_totals(k: Kit, at: Area, made: Table, totals: list, row: int, size: float) -> None:
    t = k.theme
    first = next((i for i, total in enumerate(totals) if not total), None)
    functions = {"sum": 109, "average": 101, "min": 105, "max": 104, "count": 103}
    for i, total in enumerate(totals):
        look: dict[str, Any] = {"bold": True, "bg_color": t.pale, "font_color": t.readable(t.dark, t.pale), "font_size": size,
                                "top": 1, "top_color": t.main}
        if total:
            formula = total[0][1:] if total[0][0] == "=" else \
                f"SUBTOTAL({functions[total[0]]},{made.name}[{escaped(made.columns[i].name)}])"
            side = "right" if _right(made.columns[i]) or made.columns[i].unit != total[1].unit else "left"
            at.page.put(row, at.col + i, at.col + i, Live(formula, total[1].value), align=side, **look, **k.form(total[1]))
        else:
            word = say(k.language, TOTAL) if i == first == 0 else None
            at.page.put(row, at.col + i, at.col + i, word, indent=1, **look)


def _spoils_a_list(words: list[str]) -> bool:
    """Excel keeps the words of a list in one text in quotes, with commas between them."""
    return any(sign in word for word in words for sign in ',"') or len(",".join(words)) > MAX_INPUT_LIST


def _options(k: Kit, column: Column, spec: dict) -> list[str] | None:
    words = [w for w in spec.get("options") or [w for group in (spec.get("states") or {}).values() for w in group] if w]
    if not words or "formula" in spec:
        return None
    if _spoils_a_list(words):
        column.report(f'"options" and "states" may have no commas and no ", and at most {MAX_INPUT_LIST} characters in all.')
    missing = {v for v in column.values if isinstance(v, str)} - set(words)
    if missing:
        column.report(f'the rows hold "{sorted(missing)[0]}", which is not one of: {", ".join(words)}.')
    return words


def _mark(k: Kit, made: Table, column: Column, spec: dict) -> tuple[str, str] | None:
    """The look and the condition of the cells that stand out."""
    words = spec.get("mark")
    if not words:
        return None
    report = lambda sentence: column.report(f"mark: {sentence}")  # noqa: E731
    simple = words.lower().strip()
    if simple in ("bars", "largest", "smallest") and not any(isinstance(v, (int, float)) for v in column.values):
        report("the column holds no numbers.")
        return None
    if simple == "bars":
        return "bars", ""
    if simple in ("largest", "smallest"):
        return simple, f"[{column.name}]={'MAX' if simple == 'largest' else 'MIN'}([{column.name}])"
    found = k.work(words, report, made, True)
    return ("condition", words) if found else None


def _conditions(k: Kit, at: Area, made: Table, marks: list, specs: list[dict], strong: str | None) -> None:
    t, sheet, first, last = k.theme, at.page.sheet, made.first_row, made.first_row + made.count - 1

    def look(on: str) -> Any:
        return k.pen.book.add_format({"bg_color": f"#{on}", "font_color": f"#{t.readable(t.ink(on), on)}", "bold": True})

    def when(words: str) -> str:
        return "=" + k.book.excel(k.book.bind(words, made, True), cells=True)

    for i, (mark, spec) in enumerate(zip(marks, specs)):
        col = at.col + i
        for state, words in (spec.get("states") or {}).items():
            for word in filter(None, words):
                sheet.conditional_format(first, col, last, col, {
                    "type": "cell", "criteria": "==", "value": quoted(word), "format": look(getattr(t, STATES[state]))})
        if mark and mark[0] == "bars":
            sheet.conditional_format(first, col, last, col, {
                "type": "data_bar", "bar_solid": True, "bar_color": f"#{mix(t.main, WHITE, 0.7)}", "data_bar_2010": True,
                "bar_negative_color": f"#{mix(t.accent, WHITE, 0.6)}", "min_type": "num" if min(
                    (v for v in made.columns[i].values if isinstance(v, (int, float))), default=0) >= 0 else "min", "min_value": 0})
        elif mark:
            sheet.conditional_format(first, col, last, col, {
                "type": "formula", "criteria": when(mark[1]), "format": look(t.soft if mark[0] == "condition" else t.accent)})
    if strong:
        sheet.conditional_format(first, at.col, last, at.last, {
            "type": "formula", "criteria": when(strong), "format": look(t.pale)})


# -- inputs and results ---------------------------------------------------------------------------------------------


@block("inputs", "Blue cells to fill in, which formulas use by name", {"items": Items(1, 15, Fields({
    "name": Name(), "label": Text(50), "value": Cell(60), "unit": UNIT, "decimals": DECIMALS, "lowest": Number(optional=True),
    "highest": Number(optional=True), "options": Items(2, 20, Fixed(30), optional=True), "hint": Text(90, optional=True)}))})
def inputs(k: Kit, b: dict) -> Part | None:
    things, items = k.content.named[id(b)], b["items"]
    for at, (thing, item) in enumerate(zip(things, items), 1):
        _check_input(k, k.about("items", item["name"]), thing, item)
    hints = [k.words(item.get("hint"), "items", item["name"], "hint") for item in items]
    hinted, t = any(hints), k.theme
    labels = min(300, max(k.wide(text_of(k.label(thing)), 10.5, True) for thing in things) * 1.04 + 24)
    values = max(130, max(k.wide(k.show(thing.value, thing), 12, True) for thing in things) + 44)
    needs = [round(max(labels, 150)), round(min(values, 260)), *([230] if hinted else [])]

    def lines(widths: list[int]) -> list[int]:
        return [max(40, k.tall(text_of(thing.label), 10.5, widths[0] - 14, True) + 12,
                    k.tall(text_of(hint), 9, widths[-1] - 26) + 12 if hinted else 0) for thing, hint in zip(things, hints)]

    def place(at: Area) -> None:
        for line, thing in enumerate(things):
            sheet = at.page.name.replace("'", "''")
            k.pen.book.define_name(thing.excel, f"='{sheet}'!${_cell(0, at.col + 1)[:-1]}${at.row + line + 1}")

    def draw(at: Area) -> None:
        for line, (thing, item) in enumerate(zip(things, items)):
            row, under = at.row + line, {"bottom": 1, "bottom_color": at.page.line}
            at.page.put(row, at.col, at.col, thing.label, bold=True, font_size=10.5, text_wrap=True,
                        font_color=t.readable(t.dark, WHITE), **under)
            at.page.put(row, at.col + 1, at.col + 1, thing.value, mark=False, font_color="0000FF", bold=True, font_size=12,
                        bg_color=mix(t.main, WHITE, 0.9), border=1, border_color=t.main, align="right", **k.form(thing))
            at.page.inputs[_cell(row, at.col + 1)] = thing.name
            if hinted:
                at.page.put(row, at.col + 2, at.col + 2, hints[line], font_size=9, font_color=t.mute, text_wrap=True, indent=1,
                            **under)
            _validate(k, at.page.sheet, row, at.col + 1, thing, item)

    return Part(draw, lines, columns=needs, place=place)


def _check_input(k: Kit, report: Report, thing: Named, item: dict) -> None:
    low, high = item.get("lowest"), item.get("highest")
    if isinstance(thing.value, str) and (low is not None or high is not None):
        return report("a text has no lowest and highest.")
    if low is not None and high is not None and low > high:
        return report("lowest is above highest.")
    value = item["value"]
    if isinstance(value, (int, float)) and (low is not None and value < low or high is not None and value > high):
        report("the value is not between lowest and highest.")
    if item.get("options"):
        if _spoils_a_list([*filter(None, item["options"])]):
            report(f'"options" may have no commas and no ", and at most {MAX_INPUT_LIST} characters in all.')
        elif str(value) not in item["options"]:
            report(f'the value must be one of the options: {", ".join(item["options"])}.')


def _validate(k: Kit, sheet: Any, row: int, col: int, thing: Named, item: dict) -> None:
    title = text_of(thing.label)[:32]
    if item.get("options"):
        sheet.data_validation(row, col, row, col, {"validate": "list", "source": item["options"], "error_title": title,
                                                   "error_message": say(k.language, CHOOSE)})
    elif isinstance(thing.value, (int, float)):
        if thing.unit in DAYS:
            rule, told = {"validate": "decimal", "criteria": ">=", "value": 1}, ""
        elif item.get("lowest") is None and item.get("highest") is None:
            rule, told = {"validate": "decimal", "criteria": "between", "minimum": -1e15, "maximum": 1e15}, say(k.language, NUMBER)
        else:
            low, high = (stored(item.get(key, other), thing.unit) for key, other in (("lowest", -1e15), ("highest", 1e15)))
            rule = {"validate": "decimal", "criteria": "between", "minimum": low, "maximum": high}
            ends = [shown(end, thing.unit, thing.places, k.language) if abs(end) < 1e12 else "…" for end in (low, high)]
            told = say(k.language, BETWEEN, *ends)
        sheet.data_validation(row, col, row, col, {**rule, "error_title": title, **({"error_message": told} if told else {}),
                                                   **({"input_title": title, "input_message": told} if item.get("lowest") is not None
                                                      or item.get("highest") is not None else {})})


@block("results", "Worked out from inputs and tables; the first is the large one", {"items": Items(1, 12, Fields({
    "name": Name(), "label": Text(50), "formula": Formula(), "unit": UNIT, "decimals": DECIMALS}))})
def results(k: Kit, b: dict) -> Part | None:
    things, t, on = k.content.named[id(b)], k.theme, k.theme.strong
    if any(thing.broken or not thing.known for thing in things):
        return None
    ink, faint, edge = t.readable(t.ink(on), on), t.readable(t.faint(on), on), mix(on, WHITE, 0.18) if is_dark(on) else t.soft
    labels = min(300, max(k.wide(text_of(k.label(thing)), 10.5) for thing in things) * 1.04 + 30)
    values = max(k.wide(k.show(thing.value, thing), 11, True) for thing in things) + 36
    big = k.show(things[0].value, things[0])
    needs = [round(max(labels, 190)), round(min(max(values, 110), 260))]
    needs[0] = max(needs[0], round(min(k.wide(big, 18, True) * 1.1 + 24 - needs[1], 400)))

    def lines(widths: list[int]) -> list[int]:
        return [40, 50, *(max(40, k.tall(text_of(thing.label), 10.5, widths[0] - 26) + 12) for thing in things[1:])]

    def place(at: Area) -> None:
        sheet = at.page.name.replace("'", "''")
        for line, thing in enumerate(things):
            col = at.col if line == 0 else at.col + 1
            k.pen.book.define_name(thing.excel, f"='{sheet}'!${_cell(0, col)[:-1]}${at.row + 1 + line + 1}")
            k.content.places[thing.name] = (at.page.name, at.row + (line + 1 if line else 0), at.row + 1 + line, at.col, col)

    def draw(at: Area) -> None:
        page, row = at.page, at.row
        room = sum(at.widths) - 30
        size = next((s for s in range(28, 13, -1) if k.wide(big, s, True) <= room * 0.95), 14)
        page.put(row, at.col, at.last, things[0].label, bold=True, font_size=11, font_color=faint, bg_color=on, indent=1, valign="bottom")
        page.put(row + 1, at.col, at.last, k.live(things[0]), bold=True, font_size=size, font_color=ink, bg_color=on, indent=1,
                 align="left", **k.form(things[0]))
        for line, thing in enumerate(things[1:], 2):
            look = {"bg_color": on, "top": 1, "top_color": edge}
            page.put(row + line, at.col, at.col, thing.label, font_size=10.5, font_color=faint, indent=1, text_wrap=True, **look)
            page.put(row + line, at.col + 1, at.col + 1, k.live(thing), bold=True, font_size=11, font_color=ink, align="right",
                     **look, **k.form(thing))

    return Part(draw, lines, columns=needs, place=place)


# -- charts ---------------------------------------------------------------------------------------------------------

CHART_KINDS = ("bar", "column", "line", "pie", "stacked")
_MOST_LABELS = {"bar": 25, "column": 30, "stacked": 30, "line": 400, "pie": 6}


def _one_source(b: dict, name: str, report: Report) -> None:
    if ("table" in b) == ("results" in b):
        report(f'"{name}" needs either "table" or "results".')
    if "table" in b and "series" not in b:
        report(f'"{name} series" is missing: the columns with the numbers.')


@block("chart", "Of a table anywhere in the workbook: labels is its column of names (default the first), series the columns with "
       "numbers. rows: instead one line for each of these rows, with the series as labels. results: instead the names of "
       "some results. highlight is one label. pie: one series, at most 6 labels", {
           "chart": Choice(CHART_KINDS), "table": Text(optional=True), "labels": Text(optional=True),
           "series": Items(1, 12, Text(), optional=True), "rows": Items(1, 4, Text(), optional=True),
           "results": Items(2, 8, Text(), optional=True), "highlight": Text(optional=True)}, check=_one_source)
def chart(k: Kit, b: dict) -> Part | None:
    found = _chart_data(k, b)
    if not found:
        return None
    labels, series, refer = found
    values = [v for _, column in series for v in column if isinstance(v, (int, float))]
    report = k.about()
    if len(labels) > _MOST_LABELS[b["chart"]]:
        return report(f"a {b['chart']} chart shows at most {_MOST_LABELS[b['chart']]} labels, and there are {len(labels)}. Use a table "
                      "with group_by, with period or top.")
    if not values:
        return report("its columns hold no numbers.")
    if b["chart"] in ("pie", "stacked") and (min(values) < 0 or not any(values)):
        return report(f"a {b['chart']} chart cannot show negative values, or only zeros. Use a column chart.")
    if len(series) > (most := {"pie": 1, "line": 4}.get(b["chart"], 6)):
        return report(f"a {b['chart']} chart shows at most {most} series.")
    if b.get("highlight") and fold(b["highlight"]) not in map(fold, labels):
        return report(f'"highlight" must be one of the labels: {", ".join(labels[:30])}.')
    height = max(300, min(560, 46 + len(labels) * (24 * len(series) + 12))) if b["chart"] == "bar" else 300

    def draw(at: Area) -> None:
        charts.draw(k, {**b, "title": text_of(k.words(b.get("title"), "title"))}, labels, series, refer(), at)

    return Part(draw, lambda widths: [], tall=height, least=300)


def _chart_data(k: Kit, b: dict) -> tuple[list[str], list[tuple[Any, list]], Callable[[], list[tuple[str, str, str]]]] | None:
    """The labels, the values, and later, when all places are known, the addresses of name, labels and values."""
    if "results" in b:
        things = [k.book.named.get(fold(name)) for name in b["results"]]
        known = {thing.name for block in k.content.named.values() for thing in block if thing.node}
        wrong = [name for name, thing in zip(b["results"], things) if not thing or thing.name not in known]
        if wrong:
            return k.about("results")(f'there is no result "{wrong[0]}". Known are: {", ".join(known) or "none"}.')
        if any(thing.broken for thing in things):
            return None

        def refer() -> list[tuple[str, str, str]]:
            spots = [k.content.places[thing.name] for thing in things]

            def union(at: int) -> str:
                words = ",".join(f"'{s[0].replace(chr(39), chr(39) * 2)}'!{_fixed(s[at], s[at + 2])}" for s in spots)
                return f"=({words})"
            return [("", union(1), union(2))]
        return [text_of(k.label(thing)) for thing in things], [(things[0], [thing.value for thing in things])], refer
    try:
        made = k.book.table(b["table"])
        names = k.book.column(made, b["labels"]) if "labels" in b else made.columns[0]
        columns = [k.book.column(made, name) for name in b["series"]]
    except FormulaError as exc:
        return k.about()(f"it {exc}.")
    except Skip:
        return None
    if not made.count or any(c.broken or c.values is None for c in (names, *columns)):
        return None

    def spot(row: int, column: Column) -> str:
        return _fixed(row, made.first_col + made.columns.index(column))

    labels = [k.show(value, names) for value in names.values]
    if "rows" not in b:
        def refer() -> list[tuple[str, str, str]]:
            sheet = "'" + made.sheet.replace("'", "''") + "'!"
            last = made.first_row + made.count - 1
            return [(f"={sheet}{spot(made.first_row - 1, c)}", f"={sheet}{spot(made.first_row, names)}:{spot(last, names)}",
                     f"={sheet}{spot(made.first_row, c)}:{spot(last, c)}") for c in columns]
        return labels, [(c, c.values) for c in columns], refer
    at = [next((i for i, label in enumerate(labels) if fold(label) == fold(wanted)), None) for wanted in b["rows"]]
    if None in at:
        return k.about("rows")(f'there is no row "{b["rows"][at.index(None)]}". Known are: {", ".join(labels[:30])}.')
    places = [made.columns.index(c) for c in columns]
    if places != list(range(places[0], places[0] + len(places))):
        return k.about("series")("with rows the columns must be neighbours, in the order of the table.")

    def refer_rows() -> list[tuple[str, str, str]]:
        sheet = "'" + made.sheet.replace("'", "''") + "'!"
        head = made.first_row - 1
        return [(f"={sheet}{spot(made.first_row + i, names)}", f"={sheet}{spot(head, columns[0])}:{spot(head, columns[-1])}",
                 f"={sheet}{spot(made.first_row + i, columns[0])}:{spot(made.first_row + i, columns[-1])}") for i in at]
    return [c.name for c in columns], [(columns[0], [c.values[i] for c in columns]) for i in at], refer_rows


def _fixed(row: int, col: int) -> str:
    return _cell(row, col, True, True)
