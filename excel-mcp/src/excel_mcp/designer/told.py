"""What came out of a workbook, so that the model can check it and write about it. Of the rows of data itself only what was
calculated beside typed ones.

There are two texts. The first uses the names that the model gave, so nothing in it proves anything. The second holds only
what was worked out from the rows of a file, and no word or number of the model: it says each value with the column names of
that file. The backend takes it as facts when the user sent the file, so a new way to write a formula is refused here until
``_Origin`` knows it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from excel_mcp.designer.blocks import text_of
from excel_mcp.designer.book import Column, Named, Table, _criteria
from excel_mcp.designer.content import Content
from excel_mcp.designer.formulas import day_of, fold, measured
from excel_mcp.designer.numbers import DATE, DAYS, YEAR, is_money, places_of, shown
from excel_mcp.designer.words import QUARTER, say

_MOST_ROWS = 30  # of a table
_FIRST_ROWS = 6  # of a table with typed rows, such as a long schedule. The last one is told too
_MOST_CHARACTERS = 2500  # of the rows and values in each of the two texts, some 1,000 tokens
_LONGEST, _LONGEST_ORIGIN = 60, 200
# Values that come from a file alone can still be put together to any number, such as (a / a + a / a) * ...
_MOST_STEPS = 8


class _Typed(Exception):
    """Something that the model wrote has a part in this value. The words say what, and what to do instead."""


_TYPED = "a number or text was typed into a formula. Leave it out"
_STEPS = "the formula has too many steps. Make it shorter"


def tell(content: Content, language: str) -> list[str]:
    origin = _Origin(content)
    results = [(_cut(text_of(named.label)), named) for things in content.named.values() for named in things if named.node]
    figures = [(_cut(label), thing) for label, thing in content.figures if thing.node]
    groups = [table for table in content.book.tables.values() if table.source]

    proven = dict.fromkeys(filter(None, (_proven(origin, thing, label) for label, thing in (
        *results, *figures, *(("", total) for total in content.totals)))))
    mine, theirs = [], []
    for table in groups:
        key = origin.of(("cell", table.columns[0]), table.name)
        columns = {column: words for column in table.columns
                   if (words := origin.of(("cell", column), f"{table.name}[{column.name}]" if key else ""))}
        if table.columns[0] in columns and len(columns) > 1:
            theirs += _rows(table, columns, language, "", origin)
        if len(columns) < len(table.columns) or table.columns[0] not in columns:
            mine += _rows(table, {column: column.name for column in table.columns}, language, f"{table.name}: ")
    for table in content.book.tables.values():  # last, so that they push out no groups
        if not (table.source or table.file or table.kept) and any(column.node for column in table.columns):
            mine += _rows(table, {column: column.name for at, column in enumerate(table.columns) if at == 0 or column.node}, language,
                          f"{table.name}: ", short=True)

    counts = [f"{table.name} {table.count} rows" for table in content.book.tables.values()]
    first = [
        _line("Results", (f"{label} = {shown(thing.value, thing.unit, thing.places, language)}" for label, thing in results)),
        _line("Figures", (f"{label} = {shown(thing.value, thing.unit, thing.places, language)}" for label, thing in figures)),
        f"Tables: {', '.join(counts[:20])}." if counts else "", *content.book.remarks[:5], _not_proven(origin), *_short(mine),
    ]
    found = ["".join(f"{line}\n" for line in first if line)]
    if proven or theirs:
        found.append("\n".join([f"[Worked out from {', '.join(sorted(origin.files))}]", *_short([*proven, *theirs])]))
    return found


def _line(head: str, values: Iterable[str]) -> str:
    values = list(values)
    return f"{head}: {'; '.join(values[:20])}." if values else ""


def _not_proven(origin: _Origin) -> str:
    """Only where a file is used. Else the numbers come from what the model was told, and it knows that."""
    if not any(table.file or table.kept for table in origin.book.tables.values()):
        return ""
    found = [f"{', '.join(_cut(name) for name in names[:10])}{f' and {len(names) - 10} more' if len(names) > 10 else ''} ({why})"
             for why, names in list(origin.typed.items())[:5]]
    return f"Not worked out from the file alone, so not material: {'; '.join(found)}." if found else ""


def _short(lines: list[str]) -> list[str]:
    room = _MOST_CHARACTERS
    for at, line in enumerate(lines):
        room -= len(line) + 1
        if room < 0:
            return [*lines[:at], "... the rest was left out"]
    return lines


def _rows(table: Table, columns: dict[Column, str], language: str, name: str, origin: _Origin | None = None,
          short: bool = False) -> list[str]:
    """``origin`` writes the values that count as facts."""
    lines, last = [name + " | ".join(columns.values())], table.count - 1
    if short and table.count > _FIRST_ROWS + 1:
        told = [*range(_FIRST_ROWS), last]
    else:
        told = range(min(table.count, _MOST_ROWS))
    for at in told:
        if short and at == last > _FIRST_ROWS:
            lines.append(f"... {last - _FIRST_ROWS} more rows, and the last one:")
        lines.append(" | ".join((origin.plain(c, c.values[at]) if origin else _cut(shown(c.values[at], c.unit, c.places, language))).replace(" | ", " / ")
                                for c in columns))
    return [*lines, f"... and {table.count - _MOST_ROWS} more rows"] if table.count > _MOST_ROWS and not short else lines


def _proven(origin: _Origin, thing: Named, label: str) -> str | None:
    words = origin.of(thing.node, label)
    return f"{words} = {origin.plain(thing, thing.value)}" if words else None


def _cut(words: str, most: int = _LONGEST) -> str:
    words = " ".join(words.split())
    return words if len(words) <= most else f"{words[:most]}..."


def _is_operation(node: tuple) -> bool:
    while node[0] in ("ref", "cell") and node[1].node:
        node = node[1].node
    return node[0] == "op"


def _calendar(value: float, quarter: str) -> dict[str, tuple[str, ...]]:
    """The ways to write a part of a day, with a space for each sign between two parts."""
    day = day_of(value)
    part, year, month = (day.month + 2) // 3, day.year, day.month
    names = {f"Q{part}", f"{quarter}{part}"}
    return {
        "quarter": (str(part), *names), "month": (str(month), f"{month:02d}"), "year": (str(year),),
        "quarter and year": tuple(words for name in names for words in (f"{name} {year}", f"{year} {name}")),
        "month and year": tuple(words for m in (month, f"{month:02d}") for words in (f"{m} {year}", f"{year} {m}")),
    }


class _Origin:
    """Says how a value was worked out from the columns of files. ``files`` are those that it met, and ``typed`` holds the
    names of what does not come from them alone, by the reason."""

    def __init__(self, content: Content):
        self.book, self.files = content.book, set()
        self.typed: dict[str, list[str]] = {}
        self._parts: dict[Column, str | None] = {}
        self._shares: dict[Column | Named, bool] = {}
        self._units: dict[Column | Named, str | None] = {}

    def of(self, node: tuple, name: str) -> str | None:
        """None when not all of it comes from files."""
        try:
            return self._told(node)[0]
        except (_Typed, RecursionError) as why:
            if name:
                self.typed.setdefault(str(why) if isinstance(why, _Typed) else _STEPS, []).append(name)
            return None

    def plain(self, thing: Column | Named, value: Any) -> str:
        """A value as a fact. The unit is a word of the model: "%" and "date" would write another number, and any other one can hold a
        number. So these count only where the file or the calculation itself gives them."""
        unit, places = thing.unit, thing.places
        if not (is_money(unit) and unit == self._file_unit(thing) or unit == YEAR and (not isinstance(value, float) or value.is_integer()) or unit in DAYS and self._is_day(thing)
                or unit == "%" and self._is_share(("cell" if isinstance(thing, Column) else "ref", thing))):
            places, unit = max(places_of([value], None, False), places + 2 if unit == "%" and value % 1 else 0), None
        return _cut(shown(value, unit, places, self.book.language))

    def _file_unit(self, thing: Column | Named) -> str | None:
        """The unit that follows from the file alone, whatever the model wrote."""
        if thing not in self._units:
            self._units[thing] = None
            if thing.node:
                self._units[thing] = self.book.unit(thing.node, self._file_unit)
            elif isinstance(thing, Column):
                self._units[thing] = self._file_unit(thing.table.source) if thing.table.source else thing.file_unit
        return self._units[thing]

    def _is_day(self, thing: Column | Named) -> bool:
        while not (isinstance(thing, Column) and thing.header):
            node = thing.node
            while node and node[0] == "call" and node[1] in ("MIN", "MAX", "IFERROR", "XLOOKUP"):
                node = node[2][2 if node[1] == "XLOOKUP" else 0]
            if isinstance(thing, Column) and thing.table.source and not node:
                thing = thing.table.source
            elif node and node[0] in ("ref", "cell", "column"):
                thing = node[1]
            else:
                return False
        return thing.file_unit == DATE

    def _is_share(self, node: tuple) -> bool:
        """A division may be written as a percentage, unless it gives money, and so may what the file has as one."""
        kind = node[0]
        if kind in ("ref", "cell", "column"):
            thing = node[1]
            if thing not in self._shares:  # else a chain of columns takes twice as long with each more
                self._shares[thing] = False
                self._shares[thing] = self._has_share(thing)
            return self._shares[thing]
        if kind == "op" and node[1] == "/":
            return not is_money(self.book.unit(node))
        if kind == "op":
            return all(part == ("num", 1.0) or self._is_share(part) for part in node[2:])
        if kind == "neg":
            return self._is_share(node[1])
        about = measured(node[1], node[2]) if kind == "call" else []
        return bool(about) and all(map(self._is_share, about if node[1] == "SUMPRODUCT" else about[:1]))

    def _has_share(self, thing: Column | Named) -> bool:
        if thing.node:
            return not (isinstance(thing, Column) and self._part_of_a_day(thing)) and self._is_share(thing.node)
        if isinstance(thing, Column) and thing.table.source:
            return self._is_share(("column", thing.table.source))
        return isinstance(thing, Column) and thing.file_unit == "%"

    # Each of these gives the words, and how many steps of calculation they hold, also those of what they use.

    def _told(self, node: tuple) -> tuple[str, int]:
        kind = node[0]
        if kind == "ref" and node[1].node:
            found = self._told(node[1].node)
        elif kind == "cell":
            found = self._column(node[1])
        elif kind == "cells":
            found = self._joined([("cell", column) for column in node[1]])
        elif kind == "neg":
            words, steps = self._told(node[1])
            found = f"-({words})", steps
        elif kind == "op" and node[1] in ("+", "-", "*", "/"):
            found = self._operation(*node[1:])
        elif kind == "call":
            found = self._call(*node[1:])
        else:  # a number or a text of the model, an input, or a way to choose between such
            raise _Typed(f"the input {node[1].name} was typed. Leave it out" if kind == "ref" else _TYPED)
        if found[1] > _MOST_STEPS or len(found[0]) > _LONGEST_ORIGIN:
            raise _Typed(_STEPS)
        return found

    def _column(self, column: Column) -> tuple[str, int]:
        table = column.table
        if column.header:
            self.files.add(table.file)
            return _cut(column.header), 0
        if table.source and column is table.columns[0]:
            words, steps = self._group(table.source)
            return f"{f'{table.period} of ' if table.period else ''}{words}{', only some of them' if table.top else ''}", steps
        if table.kept:
            raise _Typed(f"the rows of {table.name} were not read from the file in this call. Values that an earlier answer "
                         "gave as material still count. For new ones give that table again with its source_filename: replace_block, or a "
                         "new design_workbook")
        if not column.node:
            raise _Typed(f"the rows of {table.name} were typed. Use a table with source_filename")
        if words := self._part_of_a_day(column):
            return words, 0
        return self._told(column.node)

    def _group(self, source: Column) -> tuple[str, int]:
        try:
            return self._column(source)
        except _Typed:
            if not source.node or source.table.kept:
                raise
        day = next((c for c in source.table.columns if c.unit == DATE), None)
        hint = f'use group_by "{day.label}" with period "quarter", "month" or "year"' if day else "use a column of the file"
        raise _Typed(f"its group column {source.name} is a formula with typed texts or numbers. "
                     + (f"For a part of a date {hint}" if day else hint.capitalize()))

    def _part_of_a_day(self, column: Column) -> str | None:
        """Such as "Q" & ROUNDUP(MONTH([Day]) / 3, 0). The formula does not matter: each value is compared with the day itself."""
        if column not in self._parts:
            self._parts[column] = None
            values = [re.sub(r"\s*[-/_. ]\s*", " ", f"{v:g}" if isinstance(v, float) else str(v)) for v in column.values]
            for day in (c for c in column.table.columns if c.header and c.unit == DATE):
                if not values or any(v is None for v in day.values):
                    continue
                word = say(self.book.language, QUARTER)
                part = next((part for part, ways in _calendar(day.values[0], word).items() if values[0] in ways and all(
                    value in _calendar(v, word)[part] for value, v in zip(values, day.values))), None)
                if part:
                    self.files.add(column.table.file)
                    self._parts[column] = f"{part} of {_cut(day.header)}"
                    break
        return self._parts[column]

    def _joined(self, nodes: list[tuple]) -> tuple[str, int]:
        found = [self._told(node) for node in nodes]
        return ", ".join(words for words, _ in found), sum(steps for _, steps in found) + len(found) - 1

    def _operation(self, op: str, one: tuple, two: tuple) -> tuple[str, int]:
        ratio, whole = (one, two) if two == ("num", 1.0) else (two, one)
        if op == "-" and whole == ("num", 1.0) and ratio[:2] == ("op", "/"):  # a change or what is left of a share
            words, steps = self._told(ratio)
            return f"({words}) - 1" if ratio is one else f"1 - ({words})", steps + 1
        (a, before), (b, after) = self._told(one), self._told(two)
        a, b = (f"({words})" if _is_operation(node) else words for words, node in ((a, one), (b, two)))
        return f"{a} {op} {b}", before + after + 1

    def _call(self, name: str, args: list[tuple], group: Table | None) -> tuple[str, int]:
        if self.book.holds_texts(name, args):
            raise _Typed("the column holds texts, which are left out")
        if name == "IFERROR" and args[1] in (("num", 0.0), ("str", "")):
            return self._told(args[0])
        if name.startswith("ROUND") and (len(args) == 1 or args[1][0] == "num" and args[1][1] in (0, 1, 2, 3, 4)):
            words, steps = self._told(args[0])
            return f"ROUND({words})", steps
        if name == "XLOOKUP" and (len(args) == 3 or args[3] in (("num", 0.0), ("str", ""))):
            words, steps = self._column(args[2][1])
            return f"XLOOKUP({words}, {self._condition(args[1], args[0])})", steps
        if name in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "SUMPRODUCT"):
            found = [self._whole(arg, group) if arg[0] == "column" else self._told(arg) for arg in args]
            return f"{name}({', '.join(words for words, _ in found)})", sum(steps for _, steps in found) + len(found) - 1
        if name.startswith(("SUMIF", "AVERAGEIF", "COUNTIF")):
            words, steps = "rows" if group else "all rows", 0
            if not name.startswith("COUNT"):
                words, steps = self._whole(measured(name, args)[0], group)
            return f"{name}({', '.join([words, *(self._condition(*pair) for pair in _criteria(name, args))])})", steps
        raise _Typed(f"the formula uses {name} with a choice or a typed number. Use SUM, COUNT, AVERAGE, MIN or MAX, or group_by")

    def _whole(self, node: tuple, group: Table | None) -> tuple[str, int]:
        if node[1].table.top:  # how many rows there are was the choice of the model
            raise _Typed(f"{node[1].table.name} holds only its top groups. Take the column of the file itself")
        words, steps = self._column(node[1])
        return words if group else f"all {words}", steps

    def _condition(self, over: tuple, wanted: tuple) -> str:
        """Only that a column is the same as something of the files. "<474" would let the model choose a count."""
        column = over[1]
        words, _ = self._whole(over, None)
        words = words.removeprefix("all ")
        if wanted[0] in ("cell", "call", "op") or wanted[0] == "ref" and wanted[1].node:
            return f"{words} = {self._told(wanted)[0]}"
        other = _Typed("a condition may only be a value that stands in the column, such as a name. Or use group_by")
        if wanted[0] not in ("ref", "num", "str"):
            raise other
        value = wanted[1].value if wanted[0] == "ref" else wanted[1]
        same = next((v for v in column.values if v is not None and type(v) is not bool and (
            fold(v) == fold(value) if isinstance(v, str) and isinstance(value, str) else v == value)), None)
        if same is None or isinstance(same, str) and (same[0] in "<>=" or any(sign in same for sign in "*?~")):
            raise other
        return f"{words} = {self.plain(column, same)}"
