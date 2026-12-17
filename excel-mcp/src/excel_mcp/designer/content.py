"""Turns the checked blocks of a plan into tables, inputs and results with values. The names of all sheets meet here."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from excel_mcp.designer import formulas
from excel_mcp.designer.book import Book, Column, Named, Skip, Table, alike, finish, uses_typed_cells
from excel_mcp.designer.fields import Report, clean_text
from excel_mcp.designer.formulas import BRACES, FormulaError, fold
from excel_mcp.designer.numbers import DATE, is_empty, is_money, is_no_day, iso_day, shown, stored
from excel_mcp.designer.source import Data, Loader, SourceError

MAX_CELLS = 300_000
TOTALS = ("sum", "average", "min", "max", "count")
TEXT = "text"
# what Excel would read as the address of a cell
_ADDRESS = re.compile(r"[a-z]{1,3}\d+|[rc]\d*|r\d*c\d*", re.I)


class Kept:
    """Rows that already have the values of cells. They come from a workbook of ours, never from a plan."""

    def __init__(self, data: Data):
        self.data = data


@dataclass
class Place:
    """A block, where it stands in the plan, and who hears its problems."""

    block: dict[str, Any]
    name: str
    report: Report
    loader: Loader

    def about(self, *keys: Any) -> Report:
        name = " ".join(map(str, (self.name, *keys)))
        return lambda sentence: self.report(f'"{name}": {sentence}')


@dataclass
class Content:
    book: Book
    tables: dict[int, Table]  # by the id of their block
    named: dict[int, list[Named]]
    places: dict[str, tuple[str, int, int, int, int]]  # of each result: sheet, rows of label and value, columns of both
    figures: list[tuple[str, Named]] = field(default_factory=list)  # with their labels, as soon as they are drawn
    totals: list[Named] = field(default_factory=list)  # of tables of groups


def build(language: str, places: list[Place], missing: set[str]) -> Content:
    book = Book(language)
    book.missing = missing
    content = Content(book, {}, {}, {})
    taken: set[str] = set()
    cells = 0
    for place in places:
        kind = place.block["kind"]
        if kind == "table":
            table = _table(book, place, taken)
            content.tables[id(place.block)] = table
            cells += len(table.columns) * table.count
        elif kind in ("inputs", "results"):
            content.named[id(place.block)] = [_named(book, place, at, item, taken) for at, item in enumerate(place.block["items"], 1) if item]
    if cells > MAX_CELLS:
        places[0].report(f"the tables hold {cells} cells in all, and {MAX_CELLS} are allowed. Take fewer columns or rows.")
    for place in places:  # first, because SUM means the sum of a group in these tables
        table = content.tables.get(id(place.block))
        if table and not table.ready and not table.columns[0].broken:
            _bind_group(book, place.block, table, place)
    for place in places:
        _formulas(book, content, place)
        _check_cells(book, place)
    book.settle()
    for place in places:
        _finish(content, place)
    for place in places:
        _remark_same_rows(content, place)
    return content


def excel_name(name: str) -> str:
    return f"{name}_" if _ADDRESS.fullmatch(name) else name


def _take(name: str, taken: set[str], report: Report) -> None:
    if fold(name) in taken:
        report(f'the name "{name}" is used twice. Each table, input and result needs its own.')
    taken.add(fold(name))


# -- tables ---------------------------------------------------------------------------------------------------------


def _table(book: Book, place: Place, taken: set[str]) -> Table:
    block = place.block
    if not block.get("name"):
        number = 1
        while fold(f"Table{number}") in taken or fold(f"Table{number}") in book.tables:
            number += 1
        block["name"] = f"Table{number}"
    _take(block["name"], taken, place.about("name"))
    table = Table(excel_name(block["name"]))
    book.tables[fold(block["name"])] = table
    data, specs = _data(place, table)
    if not specs:
        specs = [{"name": name} for name in _unique([name.translate({91: 40, 93: 41, 64: 97, 34: 39})[:60] for name in data.headers])] \
            if data else []
        for spec, header in zip(specs, data.headers if data else []):
            if header != spec["name"]:
                spec["source"] = header
        block["columns"] = specs
    seen: set[str] = set()
    for number, spec in enumerate(specs, 1):
        report = place.about("columns", spec.get("name", number))
        column = Column(table, spec.get("name", ""), report, unit=spec.get("unit"))
        table.columns.append(column)
        if fold(column.name) in seen:
            report("two columns have this name.")
        seen.add(fold(column.name))
    if "group_by" in block:
        _grouped(block, table, place)
        return table
    plain = [(spec, column) for spec, column in zip(specs, table.columns) if "formula" not in spec]
    if not plain and specs:
        place.about("columns")("at least one column must hold data, without a formula.")
    if data:
        _from_data(book, data, plain, table, isinstance(block.get("rows"), Kept))
        return table
    rows = block.get("rows") or []
    table.count = len(rows)
    for number, row in enumerate(rows, 1):
        if len(row) not in (len(plain), len(specs)):
            place.about("rows", number)(f"it needs {len(plain)} cells, one for each column without a formula, not {len(row)}.")
            table.count = 0
    for at, (spec, column) in enumerate(plain):
        if not table.count:
            column.broken = True
            continue
        values = [row[at if len(row) == len(plain) else specs.index(spec)] for row in rows]
        _typed(column, values, already=False)
    return table


def _unique(names: list[str]) -> list[str]:
    found: list[str] = []
    for name in names:
        again, number = name, 2
        while fold(again) in map(fold, found):
            again, number = f"{name} {number}", number + 1
        found.append(again)
    return found


def _data(place: Place, table: Table) -> tuple[Data | None, list[dict]]:
    block = place.block
    rows, name = block.get("rows"), block.get("source_filename")
    given = [key for key in ("rows", "source_filename", "group_by") if key in block]
    if isinstance(rows, Kept):
        return rows.data, block.get("columns") or []
    if len(given) != 1:
        place.about()('a table needs one of "rows", "source_filename" or "group_by"' + (f", not {' and '.join(given)}." if given else "."))
        return None, block.get("columns") or []
    if name:
        try:
            return place.loader(name, block.get("source_sheet")), block.get("columns") or []
        except SourceError as exc:
            place.about("source_filename")(f"{exc}.")
            return Data([], [], []), block.get("columns") or []
    if not block.get("columns"):
        place.about("columns")("it is missing.")
    return None, block.get("columns") or []


def _from_data(book: Book, data: Data, plain: list[tuple[dict, Column]], table: Table, kept: bool) -> None:
    table.count = len(data.columns[0]) if data.columns else 0
    table.file, table.kept = data.file, not data.file
    known = {fold(header): at for at, header in enumerate(data.headers)}
    for spec, column in plain:
        wanted = spec["name"] if kept else spec.get("source") or spec["name"]
        at = known.get(fold(wanted))
        if at is None:
            if known:
                column.report(f'the file has no column "{wanted}". It has: {", ".join(data.headers)}.')
            column.broken = True
            continue
        if column.unit is None and data.units[at]:
            column.unit = data.units[at]
        if data.file:
            column.header, column.file_unit = data.headers[at], data.units[at]
        _typed(column, data.columns[at], already=True)
        marks = [f'"{old}"' for old, new in zip(data.columns[at], column.values) if new is None and old]
        if marks and data.file and not column.broken:
            some = " or ".join(dict.fromkeys(marks[:100]))
            book.remarks.append(f"{len(marks)} cells of {column.label} hold {some} and count as empty." if len(marks) > 1 else
                                f"1 cell of {column.label} holds {some} and counts as empty.")


def _typed(column: Column, values: list[Any], already: bool) -> None:
    """Numbers, days or texts. ``already``: the values are those of cells, with 0.05 for 5 %."""
    unit = column.unit
    values = [clean_text(v) if isinstance(v, str) else v for v in values]
    if unit == TEXT:
        column.unit, column.values = None, [None if v in (None, "") else formulas.written(v) for v in values]
        return
    days = [iso_day(v) if isinstance(v, str) else None for v in values]
    filled = [v for v in values if not is_empty(v)]
    if unit is None and filled and all(isinstance(v, str) and iso_day(v) for v in filled):
        unit = column.unit = DATE
    if unit is None:
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in filled)
        column.values = [None if v == "" or numbers and is_empty(v) else v for v in values]
        return
    found: list[Any] = []
    for at, (value, day) in enumerate(zip(values, days), 1):
        if is_empty(value):
            found.append(None)
        elif unit == DATE:
            found.append(day if day is not None else value if already and isinstance(value, (int, float)) and not is_no_day(value, DATE)
                         else None)
            if found[-1] is None:
                column.report(f'row {at} holds "{value}". Write a date such as "2026-11-30".')
        else:
            number = _read(value, unit, already) if isinstance(value, str) else value
            if isinstance(number, str) or isinstance(number, bool):
                column.report(f'row {at} holds "{number}". ' + ("Leave the unit out, so that this column of the file stays a text."
                              if already else f'With the unit "{unit}" write plain numbers such as 4.8, or null.'))
                number = None
            found.append(number if already else stored(number, unit))
    column.values = found


def _read(words: str, unit: str, already: bool) -> Any:
    """The number in a text, else the text. In a file only a sign of money or % is no part of the value: "12k" is not 12."""
    if not already:
        return formulas.as_number(words.removesuffix(unit).strip())
    signed = (is_money(unit) or unit == "%") and unit in words
    number = formulas.as_number(words.removeprefix(unit).removesuffix(unit).strip() if signed else words)
    return words if isinstance(number, str) else stored(number, "%") if signed and unit == "%" else number


def _grouped(block: dict, table: Table, place: Place) -> None:
    table.ready, table.period = False, block.get("period")
    table.sort_by, table.top = block.get("sort_by"), block.get("top")
    if len([spec for spec in block["columns"] if "formula" not in spec]) != 1 or "formula" in block["columns"][0]:
        place.about("columns")("with group_by the first column shows the groups, and every other column needs a formula.")
        table.columns[0].broken = True


def _formulas(book: Book, content: Content, place: Place) -> None:
    block = place.block
    for named, item in zip(content.named.get(id(block), []), filter(None, block.get("items", []))):
        if "formula" in item:
            named.node = _bind(book, item["formula"], named.report)
            named.broken = named.node is None
    table = content.tables.get(id(block))
    if not table:
        return
    for spec, column in zip(block["columns"], table.columns):
        if "formula" in spec:
            column.node = _bind(book, spec["formula"], column.report, table)
            column.broken = column.node is None


def _check_cells(book: Book, place: Place) -> None:
    """Data stays as it is written, so there a formula in braces would be shown to people."""
    block = place.block
    rows = block.get("rows") if isinstance(block.get("rows"), list) else []
    given = [("rows", number, cell) for number, row in enumerate(rows, 1) for cell in row]
    if block["kind"] == "inputs":
        given = [("items", item["name"], item["value"]) for item in filter(None, block["items"]) if "value" in item and "name" in item]
    for key, name, words in given:
        if isinstance(words, str) and any(map(book.is_formula, BRACES.findall(words))):
            place.about(key, name)("a cell of data cannot hold a formula in braces. Use a column or a result with a formula, or a text.")


def _remark_same_rows(content: Content, place: Place) -> None:
    """Scenarios such as "Base" and "1 point higher" whose formulas do not use the row that they are in. Equal shares of a bill look the
    same, so the model decides. Only zeros are an empty template."""
    table, rows = content.tables.get(id(place.block)), place.block.get("rows")
    worked = [column for column in table.columns if column.node] if table else []
    if not isinstance(rows, list) or not worked or table.count < 2 or any(c.broken or c.values is None for c in worked):
        return
    if any(map(uses_typed_cells, worked)):  # then the rows were meant like that
        return
    if all(len(set(c.values)) == 1 for c in worked) and any(c.values[0] for c in worked):
        told = ", ".join(f"{c.name} = {shown(c.values[0], c.unit, c.places, content.book.language)}" for c in worked)
        content.book.remarks.insert(0, f'All rows of "{table.name}" give the same result: {told}. If they should differ, use the row\'s own '
                                       "cell in the formula, such as rate + [Change].")


def _bind(book: Book, words: str, report: Report, table: Table | None = None) -> tuple | None:
    try:
        return book.bind(words, table, row=bool(table))
    except FormulaError as exc:
        report(f"the formula {exc}.")
    except Skip:
        pass
    return None


def _bind_group(book: Book, block: dict, table: Table, place: Place) -> None:
    try:
        node = formulas.parse(block["group_by"])
        if node[0] != "col" or not node[1]:
            raise FormulaError('must be a column of another table, such as "Sales[Region]"')
        source = book.table(node[1])
        if source is table:
            raise FormulaError("must be a column of another table")
        table.source = book.column(source, node[2])
    except FormulaError as exc:
        place.about("group_by")(f"it {exc}.")
        table.columns[0].broken = True
        return
    except Skip:
        table.columns[0].broken = True
        return
    if table.period == "month":
        table.columns[0].unit = "month"
    elif not table.period:
        table.columns[0].unit = table.columns[0].unit or table.source.unit
    if table.sort_by and not table.column(table.sort_by):
        place.about("sort_by")(f'there is no column "{table.sort_by}" in this table.')
        table.sort_by = None


# -- inputs and results ---------------------------------------------------------------------------------------------


def _named(book: Book, place: Place, at: int, item: dict, taken: set[str]) -> Named:
    report = place.about("items", item.get("name", at))
    name = item.get("name", f"value_{at}")
    _take(name, taken, report)
    named = Named(name, item.get("label", name), report, unit=item.get("unit"), excel=excel_name(name))
    book.named[fold(name)] = named
    if place.block["kind"] == "inputs":
        table = Table("", count=1)
        column = Column(table, name, lambda sentence: report(sentence.replace("row 1 holds", "it is")), unit=named.unit)
        _typed(column, [item.get("value")], already=False)
        named.value, named.unit, named.known = column.values[0], column.unit, True
    return named


def _finish(content: Content, place: Place) -> None:
    """The units and decimals of what was worked out."""
    block = place.block
    for named, item in zip(content.named.get(id(block), []), filter(None, block.get("items", []))):
        if named.known and not named.broken:
            finish(named, [named.value], "formula" not in item, item.get("decimals"))
    alike(zip(content.named.get(id(block), []), filter(None, block.get("items", []))))
    table = content.tables.get(id(block))
    for spec, column in zip(block.get("columns") or [], table.columns if table else []):
        if column.values is not None and not column.broken:
            if column.unit == "month" or table.period == "year" and column is table.columns[0]:
                column.unit = column.unit or "year"
                continue
            finish(column, column.values, "formula" not in spec, spec.get("decimals"))
