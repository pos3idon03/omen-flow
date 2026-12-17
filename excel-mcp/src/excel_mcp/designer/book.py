"""The meaning of a workbook before it has cells: tables, inputs and results, what needs what, and every value."""

from __future__ import annotations

import datetime as dt
import difflib
import math
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from xlsxwriter.utility import xl_col_to_name

from excel_mcp.designer import formulas
from excel_mcp.designer.fields import Report
from excel_mcp.designer.figures import names_money
from excel_mcp.designer.formulas import FUNCTIONS, GROUPED, SAME_AS, Err, FormulaError, day_of, fold, is_range, measured, serial
from excel_mcp.designer.numbers import DATE, DAYS, MONTH, YEAR, is_empty, is_money, is_no_day, looks_like_names, places_of
from excel_mcp.designer.words import QUARTER, by_calendar, plain, say

PERIODS = ("month", "quarter", "year")
MAX_GROUPS = 400
_MOST_LOOKS = 40_000_000  # cells that all formulas together go through, some ten seconds
_STEP = 10  # cells that take as long as one step of a formula in one row
_MOST_HELD = 1_000_000  # rows that are remembered for criteria such as ">5"


class Skip(Exception):
    """Something this value needs is wrong, and was already reported."""


class Circle(Exception):
    def __init__(self, path: list[str]):
        self.path = path


@dataclass(eq=False)
class Column:
    table: Table
    name: str
    report: Report
    unit: str | None = None
    values: list[Any] | None = None  # None until they are known
    node: tuple | None = None  # its formula
    places: int = 0
    broken: bool = False
    busy: bool = False
    header: str = ""  # its name in the file that the table was read from
    file_unit: str | None = None  # what that file itself says, whatever unit the model chose

    @property
    def label(self) -> str:
        return f"{self.table.name}[{self.name}]"


@dataclass(eq=False)
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    count: int = 0
    source: Column | None = None  # what a table of groups is grouped by
    period: str | None = None
    sort_by: str | None = None
    top: int | None = None
    rows: list[list[int]] | None = None  # the rows of the source that belong to each group
    ready: bool = True
    file: str = ""  # that its rows were read from
    kept: bool = False  # its rows lay in a workbook of ours, where anybody may have changed them
    # where it stands, as soon as that is known
    sheet: str = ""
    first_row: int = 0  # of the data, counted from 0
    first_col: int = 0

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if fold(c.name) == fold(name)), None)


@dataclass(eq=False)
class Named:
    """An input or a result."""

    name: str
    label: str
    report: Report
    unit: str | None = None
    value: Any = None
    node: tuple | None = None
    places: int = 0
    known: bool = False
    broken: bool = False
    busy: bool = False
    excel: str = ""


def _near(wanted: str, known: Iterable[str]) -> str:
    known = list(dict.fromkeys(known))
    close = difflib.get_close_matches(fold(wanted), [fold(k) for k in known], 1, 0.6)
    if close:
        return f'Did you mean "{next(k for k in known if fold(k) == close[0])}"?'
    return f"Known are: {', '.join(known[:25])}." if known else "There are none yet."


class Book:
    def __init__(self, language: str):
        self.language = language
        self.tables: dict[str, Table] = {}
        self.named: dict[str, Named] = {}
        self.remarks: list[str] = []
        self.missing: set[str] = set()  # names of blocks that were refused, so that nobody hears of them twice
        self._once: dict[Any, tuple[tuple, Any]] = {}  # keeps the node too, so that its id stays its own
        self._met: dict[tuple, set[int]] = {}
        self._index: dict[tuple[Column, bool], dict[Any, list[int]]] = {}
        self._looks = self._held = 0
        self._texts: dict[Column, tuple[str, str, bool]] = {}  # of measured ones: a text, one that is no number, any numbers
        self._by_rows: dict[int, tuple[tuple, bool]] = {}
        self._without_unit: set[Column | Named] = set()

    # -- names ------------------------------------------------------------------------------------------------------

    def table(self, name: str) -> Table:
        found = self.tables.get(fold(name))
        if not found and fold(name) in self.missing:
            raise Skip
        if not found:
            raise FormulaError(f'uses a table "{name}", which is not there. {_near(name, (t.name for t in self.tables.values()))}')
        return found

    def column(self, table: Table, name: str) -> Column:
        found = table.column(name)
        if not found:
            raise FormulaError(f'uses a column "{name}", which the table {table.name} does not have. '
                               f"{_near(name, (c.name for c in table.columns))}")
        return found

    # -- binding: each name in an expression becomes the thing it means ------------------------------------------------

    def bind(self, words: str, table: Table | None = None, row: bool = False) -> tuple:
        """``table`` is the one whose columns may stand alone, as [Price]. ``row``: in one of its rows."""
        node = self._bound(formulas.parse(words), table, row)
        for sure, sentence in _percents(node):
            if sure:
                raise FormulaError(sentence)
            remark = f"Check the formula {' '.join(words.split())[:80]}: it {sentence}, unless 1 % of it is meant."
            if remark not in self.remarks:
                self.remarks.append(remark)
        return node

    def is_formula(self, words: str) -> bool:
        """Whether words in braces are meant as a formula. Data may hold others, such as "Dear {name}"."""
        try:
            node = formulas.parse(words)
        except FormulaError:
            return any(f"{name}(" in words.upper() for name in FUNCTIONS)
        if node[0] in ("num", "str", "bool"):
            return False
        rest, names = [node], []
        while rest:
            part = rest.pop()
            if part[0] in ("call", "col", "span"):
                return True
            names += [part[1]] if part[0] == "name" else []
            rest += _inside(part)
        return all(fold(name) in self.named for name in names)

    def _bound(self, node: tuple, own: Table | None, row: bool) -> tuple:
        kind = node[0]
        if kind in ("num", "str", "bool"):
            return node
        if kind in ("neg", "pct"):
            return (kind, self._bound(node[1], own, row))
        if kind == "op":
            return ("op", node[1], self._bound(node[2], own, row), self._bound(node[3], own, row))
        if kind == "name":
            found = self.named.get(fold(node[1]))
            if found:
                return ("ref", found)
            if fold(node[1]) in self.missing:
                raise Skip
            if own and own.column(node[1]):
                raise FormulaError(f'must write the column in square brackets: [{node[1]}]')
            raise FormulaError(f'uses the name "{node[1]}", which is not there. {_near(node[1], self._known())}')
        if kind == "span":
            raise FormulaError("can use [A]:[B] only inside SUM, AVERAGE, MIN, MAX and COUNT")
        if kind == "col":
            table = self.table(node[1]) if node[1] else own
            if not table:
                raise FormulaError(f'uses [{node[2]}] without its table. Write for example SUM(Table[{node[2]}])')
            column = self.column(table, node[2])
            if table is own and row:
                return ("cell", column)
            raise FormulaError(f"uses the whole column {column.label} like one number. Put it inside SUM, AVERAGE, MIN, MAX, "
                               "COUNT, SUMIF or XLOOKUP")
        return self._call(node[1], node[2], own, row)

    def _known(self) -> list[str]:
        return [n.name for n in self.named.values()]

    def _call(self, name: str, args: list[tuple], own: Table | None, row: bool) -> tuple:
        name = SAME_AS.get(name, name)
        function = FUNCTIONS.get(name)
        if not function:
            raise FormulaError(f'uses {name}, which is not allowed. Allowed are: {", ".join(FUNCTIONS)}')
        if not function.least <= len(args) <= function.most or function.ranges == "0odd" and len(args) % 2 == 0 \
                or function.ranges == "even" and len(args) % 2:
            raise FormulaError(f"gives {name} {len(args)} values, and it needs "
                               + (f"{function.least}" if function.least == function.most else f"{function.least} or more"))
        bound, alone = [], function.ranges != "all" or len(args) == 1
        for at, arg in enumerate(args):
            if arg[0] == "span" and function.ranges == "all":
                bound.append(self._span(arg, own, row))
            elif is_range(function, at) and arg[0] == "col" and (arg[1] or alone or not row) and not (arg[3] and row):
                table = self.table(arg[1]) if arg[1] else own
                if not table:
                    raise FormulaError(f"uses [{arg[2]}] without its table. Write Table[{arg[2]}]")
                bound.append(("column", self.column(table, arg[2])))
            elif is_range(function, at) and function.ranges != "all":
                raise FormulaError(f"needs a whole column such as Table[Column] as value {at + 1} of {name}")
            else:
                bound.append(self._bound(arg, own, row))
        source = own.source.table if own and own.source and row else None
        ranges = {arg[1].table for arg in bound if arg[0] == "column"}
        group = own if source and source in ranges else None
        if group and (ranges != {source} or name not in GROUPED or function.ranges == "all" and len(bound) > 1):
            raise FormulaError(f"cannot use {name} like this in a table with group_by. Use SUM, AVERAGE, COUNT, MIN, MAX, SUMIF or "
                               f"COUNTIF with one column of {source.name}")
        if function.work is None and name != "XLOOKUP" or function.ranges == "only":
            if len(ranges) > 1:
                raise FormulaError(f"gives {name} columns of different tables")
        if name == "XLOOKUP" and bound[1][1].table is not bound[2][1].table:
            raise FormulaError("gives XLOOKUP columns of different tables")
        return ("call", name, bound, group)

    def _span(self, node: tuple, own: Table | None, row: bool) -> tuple:
        if not own or not row or node[1]:
            raise FormulaError("can use [A]:[B] only for the cells of a row in its own table")
        ends = [own.columns.index(self.column(own, name)) for name in node[2:]]
        return ("cells", own.columns[min(ends):max(ends) + 1])

    # -- units ------------------------------------------------------------------------------------------------------

    def unit(self, node: tuple, of: Callable[[Column | Named], str | None] | None = None) -> str | None:
        """The unit of a result, from what it is made of. ``of`` tells the units of columns, inputs and results."""
        kind, of = node[0], of or self._unit_of
        if kind == "pct":
            return "%"
        if kind in ("ref", "cell", "column"):
            return of(node[1])
        if kind == "cells":
            return of(node[1][0])
        if kind == "neg":
            return self.unit(node[1], of)
        if kind == "op":
            return self._joined(node[1], self.unit(node[2], of), self.unit(node[3], of), any(map(_typed, node[2:])))
        if kind == "call":
            if node[1] in ("TODAY", "DATE"):
                return DATE
            units = (self.unit(arg, of) for arg in measured(node[1], node[2]))
            return next((u for u in units if u and (node[1] != "SUMPRODUCT" or is_money(u))), None)
        return None

    def _unit_of(self, thing: Column | Named) -> str | None:
        if thing.unit is None and thing.node and not thing.busy and thing not in self._without_unit:
            thing.busy = True
            thing.unit = self.unit(thing.node)
            thing.busy = False
            if thing.unit is None:  # else a chain of these takes twice as long with each more
                self._without_unit.add(thing)
        unit = thing.unit
        return None if unit == YEAR else unit

    @staticmethod
    def _joined(op: str, one: str | None, two: str | None, typed: bool) -> str | None:
        """``typed``: one of the two is a number in the formula itself."""
        if op in ("+", "-"):
            if one in DAYS:
                return None if two in DAYS else DATE
            return one or two
        if op == "*":
            if money := next((u for u in (one, two) if is_money(u)), None):
                return money
            if "%" in (one, two):  # 4 % of 7500 visitors are 300 visitors, and 4 % twice are 8 %
                other = two if one == "%" else one
                return other or ("%" if typed else None)
            return None if one and two else one or two
        if op == "/":
            if one == two:
                return "%" if is_money(one) else None
            return one if two is None or is_money(one) else None
        return one if op == "^" else None

    # -- values -----------------------------------------------------------------------------------------------------

    def settle(self) -> None:
        """Works everything out once, and reports circles and error values."""
        told: set[frozenset] = set()
        things: list[Column | Named] = [*self.named.values(), *(c for t in self.tables.values() for c in t.columns)]
        for thing in things:
            try:
                self.value_of(thing) if isinstance(thing, Named) else self.values_of(thing)
            except Circle as circle:
                path = circle.path[circle.path.index(circle.path[-1]):]
                if frozenset(path) not in told:
                    told.add(frozenset(path))
                    thing.report(f"the formulas go round in a circle: {' needs '.join(path)}.")
                thing.broken = True
            except Skip:
                thing.broken = True

    def _enter(self, thing: Column | Named, label: str) -> None:
        if thing.broken:
            raise Skip
        if thing.busy:
            raise Circle([label])

    def value_of(self, named: Named) -> Any:
        if named.known:
            return named.value
        self._enter(named, named.name)
        named.busy = True
        try:
            named.value = self.work(named.node)
        except Circle as circle:
            raise Circle([named.name, *circle.path]) from None
        except FormulaError as exc:
            named.report(f"the formula {exc}.")
            raise Skip from None
        finally:
            named.busy = False
        named.known = True
        named.unit = named.unit if named.unit is not None else self.unit(named.node)
        if is_no_day(named.value, named.unit):
            named.value = formulas.NUM
        if isinstance(named.value, Err):
            named.report(gives(named.value))
            named.broken = True
        return named.value

    def values_of(self, column: Column) -> list[Any]:
        self._ready(column.table)
        if column.values is not None:
            return column.values
        self._enter(column, column.label)
        column.busy = True
        try:
            self._look(column.table.count * _steps(column.node) * _STEP)
            values = [self.work(column.node, at) for at in range(column.table.count)]
        except Circle as circle:
            raise Circle([column.label, *circle.path]) from None
        except FormulaError as exc:
            column.report(f"the formula {exc}.")
            raise Skip from None
        finally:
            column.busy = False
        if column.unit is None:
            column.unit = self.unit(column.node)
        values = [formulas.NUM if is_no_day(value, column.unit) else value for value in values]
        column.values = values
        wrong = [at for at, value in enumerate(values, 1) if isinstance(value, Err)]
        if wrong:
            column.report(gives(values[wrong[0] - 1], f" in row {wrong[0]}" + (f" and {len(wrong) - 1} more" if len(wrong) > 1 else "")))
            column.broken = True
        return values

    def _ready(self, table: Table) -> None:
        """The groups of a table are known only when the column they come from is."""
        if table.ready:
            return
        if not table.source or table.source.broken or table.columns[0].broken:
            raise Skip
        if table.columns[0].busy:
            raise Circle([table.name])
        key = table.columns[0]
        key.busy = True
        try:
            keys, table.rows = self._groups(table, self.values_of(table.source))
        except Circle as circle:
            raise Circle([table.name, *circle.path]) from None
        finally:
            key.busy = False
        table.ready, table.count, key.values = True, len(keys), keys
        if table.sort_by or table.top:
            self._sorted(table)

    def _sorted(self, table: Table) -> None:
        by = table.column(table.sort_by) if table.sort_by else next((c for c in table.columns if c.node), None)
        if not by:
            return
        values = self.values_of(by)
        order = sorted(range(table.count), key=lambda i: (
            0 if isinstance(values[i], (int, float)) else 1, -values[i] if isinstance(values[i], (int, float)) else 0, i))
        order = order[:table.top]
        key = table.columns[0]
        table.rows, key.values = [table.rows[i] for i in order], [key.values[i] for i in order]
        table.count = len(order)
        for known in (self._once, self._met, self._index):
            known.clear()
        for column in table.columns[1:]:  # a share of the whole counts only what is shown
            column.values = None

    def _groups(self, table: Table, values: list[Any]) -> tuple[list[Any], list[list[int]]]:
        found: dict[Any, tuple[Any, list[int]]] = {}
        empty = 0
        if table.period and table.source.unit != DATE:
            table.columns[0].report(f'"period" needs a column of dates, and {table.source.label} is none.')
            raise Skip
        for at, value in enumerate(values):
            if value is None or value == "" or isinstance(value, Err):
                empty += 1
                continue
            if table.period:
                key = self._period(value, table.period)
            else:
                key = (fold(value) if isinstance(value, str) else value, value)
            found.setdefault(key[0], (key[1], []))[1].append(at)
        if empty:
            self.remarks.append(f"{empty} rows without a {table.source.name} are in no group of {table.name}.")
        if not 1 <= len(found) <= MAX_GROUPS and not (table.top and found):
            table.columns[0].report(f"{table.source.label} gives {len(found)} groups, and 1 to {MAX_GROUPS} are allowed. Use top "
                                    "or period.")
            raise Skip
        order = by_calendar(sorted(found, key=_in_order))
        return [found[k][0] for k in order], [found[k][1] for k in order]

    def _period(self, value: float, period: str) -> tuple[Any, Any]:
        day = day_of(value)
        if period == "year":
            return day.year, day.year
        if period == "month":
            first = serial(dt.date(day.year, day.month, 1))
            return first, first
        quarter = (day.month + 2) // 3
        return day.year * 10 + quarter, f"{say(self.language, QUARTER)}{quarter} {day.year}"

    def work(self, node: tuple, row: int = -1) -> Any:
        """The value of a bound expression, in the given row of its table."""
        try:
            return self._value(node, row)
        except formulas.Stop as stop:
            return stop.error
        except ArithmeticError:
            return formulas.NUM

    def _value(self, node: tuple, row: int) -> Any:
        kind = node[0]
        if kind in ("num", "str", "bool"):
            return node[1]
        if kind == "ref":
            return self.value_of(node[1])
        if kind == "cell":
            return self.values_of(node[1])[row]
        if kind == "column":
            return self.values_of(node[1])
        if kind == "cells":
            return [self.values_of(column)[row] for column in node[1]]
        if kind == "neg":
            return -formulas.number(self.work(node[1], row))
        if kind == "pct":
            return formulas.number(self.work(node[1], row)) / 100
        if kind == "op":
            found = formulas.operate(node[1], self.work(node[2], row), self.work(node[3], row))
            if node[1] == "&":
                self._look(len(found) // 4)  # long texts take time and memory
            return found
        steady = not node[3] and not self._differs(node)
        if steady and id(node) in self._once:
            return self._once[id(node)][1]
        value = self._called(node, row)
        if steady:
            self._once[id(node)] = (node, value)
        return value

    def _differs(self, node: tuple) -> bool:
        """``_by_row``, once for each part of a formula and not again in every row."""
        if id(node) not in self._by_rows:
            self._by_rows[id(node)] = (node, _by_row(node))
        return self._by_rows[id(node)][1]

    def _called(self, node: tuple, row: int) -> Any:
        _, name, args, group = node
        function = FUNCTIONS[name]
        self._count_texts(name, args)
        if function.work and not group:
            values = [self.work(arg, row) for arg in args]
            self._look(sum(len(value) for value in values if isinstance(value, list)))
            found = function.work(values)
            return found if not isinstance(found, float) or math.isfinite(found) else formulas.NUM
        if name == "XLOOKUP":
            what = self.work(args[0], row)
            if isinstance(what, Err):
                return what
            rows = self._indexed(args[1][1], True).get(fold(what) if isinstance(what, str) else what)
            if rows:
                return self.values_of(args[2][1])[rows[0]]
            return self.work(args[3], row) if len(args) > 3 else formulas.NA
        table = next(arg[1].table for arg in args if arg[0] == "column")
        self._ready(table)
        wanted = [(over[1], self.work(criterion, row)) for over, criterion in _criteria(name, args)]
        key = (id(node), row if group else -1, *((type(criterion).__name__, criterion) for _, criterion in wanted))
        if key not in self._once:
            self._once[key] = (node, self._summed(name, args, wanted, set(group.rows[row]) if group else None))
        return self._once[key][1]

    def _count_texts(self, name: str, args: list[tuple]) -> None:
        """A sum passes over texts. Of nothing but texts it would be a 0 that looks like a result."""
        for columns in _added(name, args):
            for column in columns:
                if column not in self._texts:
                    words = [v for v in self.values_of(column) if isinstance(v, str) and not is_empty(v)]
                    odd = next((v for v in words if isinstance(formulas.as_number(v), str)), words[0] if words else "")
                    numbers = any(isinstance(v, (int, float)) for v in column.values)
                    self._texts[column] = words[0] if words else "", odd, numbers
            if all(self._texts[column][0] and not self._texts[column][2] for column in columns):
                word, odd, _ = self._texts[columns[0]]
                hint = f'One of them is no number: "{odd[:40]}". Use COUNT or another column, and tell the user what stands there' \
                    if isinstance(formulas.as_number(odd), str) else 'Make them numbers: without quotes, and without the unit "text"'
                raise FormulaError(f'uses {name} on {columns[0].label}, which holds only texts, such as "{word[:40]}". {hint}')
            for column in columns:
                remark = f'{name} leaves out the texts in {column.label}, such as "{self._texts[column][1][:40]}".'
                if self._texts[column][0] and remark not in self.remarks:
                    self.remarks.append(remark)

    def holds_texts(self, name: str, args: list[tuple]) -> bool:
        return any(self._texts.get(column, ("",))[0] for columns in _added(name, args) for column in columns)

    def _summed(self, name: str, args: list[tuple], wanted: list[tuple[Column, Any]], rows: set[int] | None) -> Any:
        for column, criterion in wanted:
            met = self._meeting(column, criterion)
            rows = met if rows is None else rows & met
        what = "COUNT" if name.startswith("COUNT") else name.removesuffix("S").removesuffix("IF")
        if what == "COUNT" and name != "COUNT":
            return len(rows)
        column = self.values_of((measured(name, args) or args)[0][1])
        self._look(len(rows))
        return FUNCTIONS[what].work([[column[at] for at in sorted(rows)]])

    def _look(self, cells: int) -> None:
        """Counts the work, so that no plan keeps the service busy for minutes. Only the first formula above it is told."""
        if self._looks > _MOST_LOOKS:
            raise Skip
        self._looks += cells
        if self._looks > _MOST_LOOKS:
            raise FormulaError("looks at too many cells: it goes through a whole column again for each row, or has too many steps for so "
                               "many rows. Use group_by, a shorter formula or fewer rows")

    def _indexed(self, column: Column, exactly: bool) -> dict[Any, list[int]]:
        """The rows of each value. Unless ``exactly``, a text "5" is found as the number too."""
        if (column, exactly) not in self._index:
            index: dict[Any, list[int]] = {}
            for at, value in enumerate(self.values_of(column)):
                index.setdefault(fold(value) if isinstance(value, str) else value, []).append(at)
                if not exactly and isinstance(value, str) and formulas.as_number(value) != value:
                    index.setdefault(formulas.as_number(value), []).append(at)
            self._index[column, exactly] = index
        return self._index[column, exactly]

    def _meeting(self, column: Column, criterion: Any) -> set[int]:
        """The rows of a column that meet a criterion. Looked up, so that thousands of rows stay quick."""
        key = (column, type(criterion).__name__, criterion)
        if key not in self._met:
            simple = not isinstance(criterion, Err) and criterion is not None and not isinstance(criterion, bool) and not (
                isinstance(criterion, str) and (not criterion or criterion[0] in "<>=" or any(sign in criterion for sign in "*?~")
                                                or formulas.as_number(criterion) != criterion))
            if simple:
                found = set(self._indexed(column, False).get(fold(criterion) if isinstance(criterion, str) else criterion, []))
            else:
                values, test = self.values_of(column), formulas.meets(criterion)
                letters = sum(len(v) for v in values if isinstance(v, str)) if isinstance(criterion, str) else 0
                self._look(len(values) + letters * (len(criterion) if "?" in str(criterion) else 1) // 90)  # long texts take longer
                found = {at for at, value in enumerate(values) if test(value)}
                if self._held + len(found) > _MOST_HELD:
                    return found
                self._held += len(found)
            self._met[key] = found
        return self._met[key]

    # -- formulas ---------------------------------------------------------------------------------------------------

    def excel(self, node: tuple, cells: bool = False) -> str:
        """The live formula. ``cells``: with addresses, which conditional formats need, for the first row of the table."""
        def refer(found: tuple) -> str:
            kind = found[0]
            if kind == "ref":
                return found[1].excel
            if kind in ("column", "cell", "cells"):
                return _reference(kind, found[1], cells)
            _, name, args, group = found
            if name == "XLOOKUP":
                what, over, back = (formulas.to_excel(arg, refer) for arg in args[:3])
                hit = f"INDEX({back},MATCH({what},{over},0))"
                return f"IFERROR({hit},{formulas.to_excel(args[3], refer)})" if len(args) > 3 else hit
            pairs = [(formulas.to_excel(a, refer), formulas.to_excel(b, refer)) for a, b in _criteria(name, args)]
            pairs += _group_criteria(group, refer)
            plain = "AVERAGE" if name.startswith("AVERAGE") else name
            first = measured(name, args)[:1]
            if name == "COUNT":
                pairs.insert(0, (formulas.to_excel(args[0], refer), '"<>"'))
            return f"{GROUPED[name]}({','.join([*(formulas.to_excel(a, refer) for a in first), *(p for pair in pairs for p in pair)])})"
        return formulas.to_excel(node, refer)


def _added(name: str, args: list[tuple]) -> list[list[Column]]:
    """The columns whose numbers a function adds up or compares."""
    if name == "XLOOKUP" or name.startswith("COUNT"):
        return []
    return [[arg[1]] if arg[0] == "column" else arg[1] for arg in measured(name, args) if arg[0] in ("column", "cells")]


def _criteria(name: str, args: list[tuple]) -> list[tuple[tuple, tuple]]:
    if name in ("SUMIF", "AVERAGEIF", "COUNTIF"):
        return [(args[0], args[1])]
    if name in ("SUMIFS", "AVERAGEIFS"):
        return list(zip(args[1::2], args[2::2]))
    return list(zip(args[::2], args[1::2])) if name == "COUNTIFS" else []


def _group_criteria(table: Table, refer: Callable[[tuple], str]) -> list[tuple[str, str]]:
    over, key = refer(("column", table.source)), refer(("cell", table.columns[0]))
    if table.period:
        start = {"month": key, "year": f"DATE({key},1,1)",
                 "quarter": f"DATE(RIGHT({key},4),MID({key},2,1)*3-2,1)"}[table.period]
        months = {"month": 1, "quarter": 3, "year": 12}[table.period]
        return [(over, f'">="&{start}'), (over, f'"<"&EDATE({start},{months})')]
    words = [value for value in table.columns[0].values or [] if isinstance(value, str)]
    if any(sign in word for word in words for sign in "*?~"):  # these stand for other letters in a criterion
        for sign in "~*?":
            key = f'SUBSTITUTE({key},"{sign}","~{sign}")'
    return [(over, f'"="&{key}' if any(word[0] in "<>=" for word in words) else key)]


def _reference(kind: str, thing: Any, cells: bool) -> str:
    columns = thing if kind == "cells" else [thing]
    table = columns[0].table
    if not cells:
        names = [escaped(column.name) for column in columns]
        if kind == "column":
            return f"{table.name}[{names[0]}]"
        ends = f"[{names[0]}]" if len(names) == 1 else f"[{names[0]}]:[{names[-1]}]"
        return f"{table.name}[[#This Row],{ends}]"
    places = [xl_col_to_name(table.first_col + table.columns.index(column), True) for column in columns]
    first = table.first_row + 1
    if kind == "column":
        sheet = table.sheet.replace("'", "''")
        return f"'{sheet}'!{places[0]}${first}:{places[0]}${first + table.count - 1}"
    return f"{places[0]}{first}" + (f":{places[-1]}{first}" if len(places) > 1 else "")


def escaped(name: str) -> str:
    return "".join("'" + sign if sign in "'#[]@" else sign for sign in name)


def _inside(node: tuple) -> list[tuple]:
    """The parts of a bound expression."""
    kind = node[0]
    if kind in ("neg", "pct"):
        return [node[1]]
    return list(node[2:]) if kind == "op" else node[2] if kind == "call" else []


# Payments in a year, by which a rate is divided. With the 100 in it, this is a mistake
_PAYMENTS = (1, 4, 12, 52, 360, 365)


def _percents(node: tuple) -> Iterator[tuple[bool, str]]:
    """5 % is 0.05 in a formula, so that nothing with the unit % is divided by 100 again. Whether that is sure, and what is
    wrong: to multiply by 0.01, and to divide a product with other numbers, can be meant."""
    if node[0] == "pct":
        if name := _percent(node[1]):
            yield True, _wrong(f"writes {name}%", name, f"{name} without %")
    elif node[:2] == ("op", "/"):
        by = _constant(node[3]) or 0
        if by / 100 in _PAYMENTS and (name := _percent(node[2]) or _percent(node[2], loose=True)):
            yield bool(_percent(node[2])), _wrong(f"divides {name} by {by:g}", name, f"{name} " + (
                "without / 100" if by == 100 else f"/ {by / 100:g}"))
    elif node[:2] == ("op", "*"):
        for part, other in (node[2:], node[:1:-1]):
            if _constant(other) == 0.01 and (name := _percent(part, loose=True)):
                yield False, _wrong(f"multiplies {name} by 0.01", name, f"{name} without * 0.01")
    for part in _inside(node):
        yield from _percents(part)


def _wrong(what: str, name: str, fix: str) -> str:
    return f'{what}, but {name} has the unit "%" and is already the fraction in formulas: 20 % is 0.2. Write {fix}'


def _constant(node: tuple) -> float | None:
    if node[:2] == ("op", "*"):
        one, two = _constant(node[2]), _constant(node[3])
        return None if one is None or two is None else one * two
    return node[1] if node[0] == "num" else None


def _percent(node: tuple, loose: bool = False) -> str | None:
    """The name of what makes this a percentage. Money times a percentage counts, as in price * fee / 100. Other products do
    not, unless ``loose``: in km * share * use / 100 the 100 may belong to the use for 100 km."""
    kind = node[0]
    if kind in ("ref", "cell", "column"):
        name = node[1].name if kind == "ref" else f"[{node[1].name}]" if kind == "cell" else node[1].label
        return name if node[1].unit == "%" else None
    if kind == "neg":
        return _percent(node[1], loose)
    if kind == "call":
        about = measured(node[1], node[2])
        return _percent(about[0], loose) if about and node[1] != "SUMPRODUCT" else None
    if kind != "op":
        return None
    one, two = _percent(node[2], loose), _percent(node[3], loose)
    if node[1] in ("+", "-"):
        return one if two else None
    if node[1] == "/":
        return one
    other = node[3] if one else node[2]
    factor = _constant(other)
    plain = factor is not None and factor != 100 or loose and factor is None or other[0] in ("ref", "cell") and is_money(other[1].unit)
    return (one or two) if node[1] == "*" and plain else None


def _typed(node: tuple) -> bool:
    """Whether it holds nothing but numbers of the formula itself."""
    return node[0] == "num" or node[0] in ("neg", "pct", "op") and all(map(_typed, _inside(node)))


def _steps(node: tuple) -> int:
    return 1 + sum(map(_steps, _inside(node)))


def _hundredfold(node: tuple) -> bool:
    """Whether it is multiplied by 100 to look like a percentage, as in a / b * 100."""
    if node[0] == "call":
        return any(map(_hundredfold, measured(node[1], node[2])))
    if node[:2] == ("op", "/"):
        return _hundredfold(node[2]) and not _typed(node[3])
    return node[:2] == ("op", "*") and ("num", 100.0) in node[2:] or node[0] in ("neg", "op") and any(map(_hundredfold, _inside(node)))


def uses_typed_cells(column: Column) -> bool:
    """Whether its formula, or one that it needs, takes typed cells of its own row."""
    rest, seen = [column.node], {column}
    while rest:
        node = rest.pop()
        for one in {"cell": node[1:2], "cells": node[1]}.get(node[0], ()):
            if not one.node:
                return True
            if one not in seen:
                seen.add(one)
                rest.append(one.node)
        rest += _inside(node)
    return False


def _by_row(node: tuple) -> bool:
    """Whether an expression can differ from row to row."""
    return node[0] in ("cell", "cells") or node[0] == "call" and bool(node[3]) or any(map(_by_row, _inside(node)))


def _in_order(key: Any) -> tuple:
    """Numbers first, then texts, with "item 9" before "item 10" and an accent as none."""
    if not isinstance(key, str):
        return 0, key
    return 1, [int(part) if at % 2 else part for at, part in enumerate(re.split(r"([0-9]+)", plain(key)))]


def gives(error: Err, where: str = "") -> str:
    hint = {"#DIV/0!": "It divides by zero or by an empty cell. Guard it, for example IFERROR(a / b, 0).",
            "#VALUE!": "It calculates with a text, or makes one that is longer than a cell can hold.", "#N/A": "It finds no such entry.",
            "#NUM!": "The number is impossible or too large."}[error]
    return f"the formula gives {error}{where}. {hint}"


def finish(thing: Column | Named, values: list[Any], literal: bool, decimals: int | None) -> None:
    """Decides how the numbers are written, when they are known."""
    if thing.unit == "%" and thing.node and _hundredfold(thing.node):
        thing.report('leave "* 100" out of the formula: the unit % does that. Only when no percentage is meant, give another unit.')
    if thing.unit is None and looks_like_names(thing.name if isinstance(thing, Column) else "", values):
        thing.unit = YEAR
    if thing.unit in (DATE, MONTH, YEAR):
        return
    places = decimals if decimals is not None else places_of(values, thing.unit, literal)
    thing.places = 2 if places == 1 and names_money(_about(thing)) else places


def _about(thing: Column | Named) -> str:
    return thing.unit or (thing.name if isinstance(thing, Column) else thing.label)


def alike(things: Iterable[tuple[Named, dict]]) -> None:
    """Money of one block has the same decimals, unless its plan says how many."""
    money = [thing for thing, item in things if "decimals" not in item and isinstance(thing.value, (int, float)) and names_money(
        thing.unit or str(item.get("label", "")))]
    most = max((thing.places for thing in money), default=0)
    for thing in money:
        thing.places = 2 if most == 1 else most
