"""The tables that the author made for a document, as support for what the document concludes from them.

A table counts only when its figures have support, and the material has a figure or the name of each row. Else a document could
prove itself with cells from nowhere. Code looks at that and counts. Whether a sentence follows from the rows is for the model.
"""

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import combinations
from statistics import fmean, median
from typing import NamedTuple

from app.features.claims import figures
from app.features.claims.comparisons import is_about_the_others
from app.features.claims.figures import Sentence

_CELL, _HEAD = re.compile(r"(.*)\brows (\d+) (\d+)"), re.compile(r"(.*)\bcolumns (\d+)(?: name)?")
_MOST_CELLS = 2000  # of a document. With more its tables support nothing, as their cells are not looked up
_MOST_SHOWN, _MOST_OF_ONE = 8000, 3000  # characters of all tables, and of the rows of one
_LONGEST_CELL, _MOST_COUNTED = 60, 5  # characters, and different values of a column that are counted one by one
_SHORTEST_NAME = 3
# A column of these says what the author found, and not what the rows are about.
_VERDICT = re.compile(r"pass(?:ed)?|fail(?:ed)?|ok|yes|no|true|false|unverified|n/?a|-|ναι|όχι|ισχύει", re.IGNORECASE)

# What a row about the others claims to be. Any other of them is a total.
_AVERAGE = re.compile(r"\b(?:average|avg|mean|median|durchschnitt|mittelwert|moyenne|promedio|μέσ\w{1,2} όρ\w{2})\b", re.IGNORECASE)
_TAX = re.compile(r"\b(?:vat|φπα|mwst|ust|tva|iva|btw|tax|\w*steuer)\b", re.IGNORECASE)
_NET = re.compile(r"(?:net|netto|καθαρ\w+)\b", re.IGNORECASE)


class Support(NamedTuple):
    shown: str = ""  # for the model
    rows: list[list[float]] = []  # figures that belong together
    pictured: list[Sentence] = []  # cells that only a picture can have
    invented: list[tuple[str, set[float]]] = []  # a line for each table without support, and the numbers in it


@dataclass
class _Table:
    where: str
    heads: dict[int, str] = field(default_factory=dict)
    rows: dict[int, dict[int, list[Sentence]]] = field(default_factory=dict)
    items: list[int] = field(default_factory=list)  # the rows without a total of the others
    numbering: set[int] = field(default_factory=set)  # the columns that only count the rows
    found: dict[int, set[float]] = field(default_factory=dict)  # the figures of each row that stand in the material
    times: Counter[float] = field(default_factory=Counter)  # how often each stands there

    def text(self, row: int, column: int) -> str:
        return " ".join(s.text for s in self.rows[row].get(column, ()))

    def number(self, row: int, column: int) -> float | None:
        cell = self.rows[row].get(column, ())
        if len(cell) != 1:
            return None
        if cell[0].is_data:
            return float(cell[0].text)
        means = figures.value_and_unit(cell[0].text)
        return means[0] if means and len(means[1]) == 1 else None

    def shows(self, row: int, column: int, value: float) -> bool:
        """Whether this cell says ``value``, rounded to the decimals that it is written with."""
        said, [cell] = self.number(row, column), self.rows[row][column]
        _, decimals = figures.value_and_unit(cell.text)[1][0] if not cell.is_data else (0, 0 if said.is_integer() else len(repr(said).partition(".")[2]))
        return abs(said - value) <= 0.5 * 10 ** -decimals + 1e-6

    def columns(self) -> list[int]:
        return sorted({column for cells in self.rows.values() for column in cells})

    def read(self) -> None:
        # All rows when each is called a total, as net, tax and gross are.
        self.items = [row for row, cells in self.rows.items() if not is_about_the_others(self.text(row, min(cells)))] or list(self.rows)
        self.numbering = {column for column in self.columns()
                          if {self.number(row, column) for row in self.items} == {*range(1, len(self.items) + 1)}}

    def values(self, column: int) -> list[float]:
        """The figures of all its items. Empty when one has none."""
        found = [self.number(row, column) for row in self.items]
        return [] if None in found else found


def support(cells: list[Sentence], material: str, messages: list[str], worked_out: list[str], *, has_picture: bool) -> Support:
    """``cells`` may hold other sentences too. ``has_picture``: the user sent one that nobody has read for the material."""
    tables = _tables(cells)
    if not tables or sum(len(row) for table in tables for row in table.rows.values()) > _MOST_CELLS:
        return Support()
    found = Support(rows=[], pictured=[], invented=[])
    known = f" {_letters(material)} "
    missing, loose = _look_up(tables, material, messages, worked_out)
    has_tax = any(_TAX.search(table.text(row, min(table.rows[row]))) for table in tables for row in table.rows.keys() - set(table.items))
    rates = figures.rates(material) if has_tax else set()  # it reads all of a long material
    shown: list[str] = []
    for table in tables:
        _take_out_wrong_totals(table, loose, rates)
        numbers = [[value for column in table.columns() if column not in table.numbering and (value := table.number(row, column)) is not None]
                   for row in table.rows]
        counted = _counted(table)
        odd = missing.get(table.where) or _without_a_name(table, known)
        if odd and not has_picture:
            s, what = odd
            line = f"{s.where}: {what} is not in your material, so no sentence can rest on this table. Remove it, or use what your material has."
            found.invented.append((line, {value for row in (*numbers, *counted) for value in row}))
            continue
        if odd:
            found.pictured.append(odd[0])
        found.rows.extend([*numbers, *counted, *_sums(table)])
        shown += _lines(table, " Some cells are not in the material, and only the picture can have them." if odd else "", known)
    return found._replace(shown="\n".join(shown)[:_MOST_SHOWN])


def _tables(cells: list[Sentence]) -> list[_Table]:
    tables: dict[str, _Table] = {}
    for s in cells:
        if cell := _CELL.fullmatch(s.where):
            table = tables.setdefault(cell[1], _Table(cell[1].rstrip(", ")))
            table.rows.setdefault(int(cell[2]), {}).setdefault(int(cell[3]), []).append(s)
    for s in cells:
        if (head := _HEAD.fullmatch(s.where)) and head[1] in tables:
            tables[head[1]].heads.setdefault(int(head[2]), s.text)
    for table in tables.values():
        table.read()
    return list(tables.values())


Place = tuple[str, int, int]  # a table, a row and a column


def _look_up(
    tables: list[_Table], material: str, messages: list[str], worked_out: list[str],
) -> tuple[dict[str, tuple[Sentence, str]], set[Place]]:
    """The first cell of each table with a figure that the material does not have, and that does not follow from its row. And the
    places of such cells in rows about the others, which have more ways to be right.

    Fills in the ``found`` and ``times`` of the tables."""
    places, cells = [], []
    for group, (table, row) in enumerate(((table, row) for table in tables for row in table.rows), 1):
        for column, parts in table.rows[row].items():
            if table.number(row, column) != 0 and column not in table.numbering:
                places += [(table, row, column)] * len(parts)
                cells += [replace(s, group=group, in_row=True) for s in parts]
    found, times = figures.stand_in(cells, material)
    for at, values in found.items():
        table, row, _ = places[at]
        table.times = times
        table.found.setdefault(row, set()).update(values)
    missing, _ = figures.not_given(cells, material, worked_out=worked_out, messages=messages)
    lost = {(table.where, row, column) for table, row, column in (places[at] for at in missing)}
    first: dict[str, tuple[Sentence, str]] = {}
    for at in sorted(missing):
        table, row, column = places[at]
        if row in table.items and not _is_a_product(table, row, column, lost, times):
            first.setdefault(table.where, (cells[at], f"the figure {missing[at]}"))
    return first, {(table.where, row, column) for table, row, column in (places[at] for at in missing) if row not in table.items}


def _is_a_product(table: _Table, row: int, column: int, lost: set[Place], times: Counter[float]) -> bool:
    """Whether the cell is a quantity times a price of its row. A quantity can look like the number of its row."""
    if table.number(row, column) is None:
        return False
    factors = [
        value for other in table.rows[row] if other != column and (table.where, row, other) not in lost
        and (value := table.number(row, other)) and (other not in table.numbering or value in times)
    ]
    return any(table.shows(row, column, a * b) for a, b in combinations(factors, 2))


def _take_out_wrong_totals(table: _Table, loose: set[Place], rates: set[float]) -> None:
    """Empties the cells of rows about the others that are not what their row claims. The items do not rest on them.

    A tax is right when the material supports it, or when it is a percentage of the sum that the material names."""
    others = {row: table.text(row, min(table.rows[row])) for row in table.rows.keys() - set(table.items)}
    for column in table.columns():
        rows = [row for row in others if table.rows[row].get(column)]
        values, taxes = table.values(column), []
        if not values:
            for row in rows:
                if (table.where, row, column) in loose:
                    table.rows[row][column] = []
            continue
        rows = [row for row in rows if table.number(row, column) is not None]
        for row in list(rows):
            said = table.number(row, column)
            is_tax = _TAX.search(others[row]) and not _AVERAGE.search(others[row])
            if is_tax and (any(table.shows(row, column, rate * sum(values)) for rate in rates)
                           or _is_only_a_tax(others[row]) and (table.where, row, column) not in loose):
                taxes.append(said)
                rows.remove(row)
        for row in rows:
            if _AVERAGE.search(others[row]):
                right = [median(values) if "median" in others[row].casefold() else fmean(values)]
            elif _is_only_a_tax(others[row]):
                right = []
            else:
                right = [sum(values), sum(values) + sum(taxes) * (-1 if _NET.match(others[row]) else 1)]
            if not any(table.shows(row, column, value) for value in right):
                table.rows[row][column] = []


def _is_only_a_tax(label: str) -> bool:
    """Not "Total incl. VAT" or "Net without VAT"."""
    return bool(_TAX.search(label)) and not is_about_the_others(_TAX.sub("", label))


def _without_a_name(table: _Table, known: str) -> tuple[Sentence, str] | None:
    """The first cell of a row which the material does not know: no figure vouches for it, and no column has a name that it knows."""
    items, first = table.items, None
    if not (open_ones := _not_vouched(table, items)):
        return None
    for column in table.columns():
        texts = {row: table.text(row, column) for row in items}
        different = {text.casefold() for text in texts.values() if text}
        # A year or an amount names nobody. Where it is the number of an invoice, it vouches for the row by itself.
        if not different or all(table.number(row, column) is not None for row, text in texts.items() if text) or len(different) * 3 < len(items) or all(map(_VERDICT.fullmatch, different)):
            continue
        unknown = [row for row in items if len(name := _letters(texts[row])) < _SHORTEST_NAME or f" {name} " not in known]
        if not (unknown := _not_vouched(table, unknown)):
            return None
        first = first or next(((cell := table.rows[row][column][0], f'"{cell.text[:_LONGEST_CELL]}"') for row in unknown if column in table.rows[row]), None)
    return first or (next(iter(table.rows[open_ones[0]].values()))[0], "what this row is about")


def _not_vouched(table: _Table, rows: list[int]) -> list[int]:
    """The rows that are left when each figure vouches for as many rows as the number of times that it stands in the material."""
    holders: dict[float, list[int]] = {}

    def has_one(row: int, tried: set[float]) -> bool:
        for value in table.found.get(row, set()) - tried:
            if value in tried:
                continue
            tried.add(value)
            held = holders.setdefault(value, [])
            if len(held) < table.times[value]:
                held.append(row)
                return True
            for at, other in enumerate(held):
                if has_one(other, tried):  # it has another figure, and leaves this one
                    held[at] = row
                    return True
        return False

    return [row for row in rows if not has_one(row, set())]


def _counted(table: _Table) -> list[list[float]]:
    """How often each value stands in a column, beside the number of rows, so that a share follows too."""
    items = table.items
    counts = {n for column in table.columns() for n in Counter(table.text(row, column) for row in items).values()}
    return [[float(len(items))], *([float(n), float(len(items))] for n in sorted(counts) if 0 < n < len(items))]


def _sums(table: _Table) -> list[list[float]]:
    """The sum and the average of each column, also when no row says them."""
    return [[result] for column in table.columns() if column not in table.numbering and len(values := table.values(column)) > 1
            for result in (sum(values), fmean(values))]


def _lines(table: _Table, note: str, known: str) -> list[str]:
    items, last = table.items, max([*table.heads, *table.columns()])
    # Nobody looked up the numbers of a rank. As 2, 3 and 1 complaints they would be invented, so they are no support.
    unproven = set() if all(f" {n} " in known for n in range(1, len(items) + 1)) else table.numbering - {min(table.columns())}
    said = [f"{table.where} has {len(items)} rows{' and a total' if len(items) < len(table.rows) else ''}.{note}"]
    for column in table.columns():
        values, texts = [table.number(row, column) for row in items], [table.text(row, column) for row in items]
        counts = Counter(_short(text) for text in texts if text)
        if not counts or column in table.numbering:
            continue
        if None not in values and len(counts) > 1:
            what = f"{min(values):g} to {max(values):g}"
        elif len(counts) == len(items) > 1:
            what = f"all {len(items)} different"
        else:
            what = ", ".join(f"{text} {n}" for text, n in counts.most_common()) if len(counts) <= _MOST_COUNTED else f"{len(counts)} different"
        said.append(f"{_short(table.heads.get(column, f'Column {column}'))}: {what}")
    said = [f"{said[0]} {'; '.join(said[1:])}", " | ".join(_short(table.heads.get(column, "")) for column in range(1, last + 1))]
    room = _MOST_OF_ONE
    for row in table.rows:
        line = " | ".join("" if column in unproven else _short(table.text(row, column)) for column in range(1, last + 1))
        room -= len(line)
        if room < 0:
            return [*said, "(The other rows are not shown.)"]
        said.append(line)
    return said


def _letters(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _LONGEST_CELL else f"{text[:_LONGEST_CELL]}..."
