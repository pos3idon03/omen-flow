"""The figures of a document that its material does not have. No model is asked.

It finds figures from nowhere, and not those that stand in the material for something else: that is for the model.
A figure counts as given in any way to write it (4,8% and 4.8, 800.000 and 800k), also rounded, and when it is a
simple result of two others: a sum, a difference, a ratio, a change in percent or a percentage of an amount. More counts for the values that a program
worked out from a file, as there it is known which of them belong together (``_WorkedOut``), and for a message of the user, such
as a quantity times a price (``_Calculated``).
"""

import itertools
import math
import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date

# In "Q3 175,529" the 3 belongs to the Q.
_NUMBER = re.compile(r"(?:(?<![^\W\d_])|(?!\d{1,3}[ \u00a0\u202f]))\d{1,3}(?:[.,'’ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)?")
_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})\b|\b\d{4}-\d{2}-\d{2}\b")
# What makes a figure of a small number: "3 steps" is none, "3%" and "3 million" are.
_PERCENT = re.compile(r"\s?(?:%|percent\b|per cent\b|τοις εκατό\b)", re.IGNORECASE)
_TO_A_PERCENT = re.compile(rf"\s?[–—-]\s?\d+(?:[.,]\d+)?{_PERCENT.pattern}", re.IGNORECASE)  # the first of "23.9-24.1%"
_UNIT_AFTER = re.compile(
    r"\s?(?:[%€$£¥]|(?:percent|per cent|τοις εκατό|k|m|bn|mio|mln|mrd|εκ)\b|milli|billi|thousand|trilli|χιλ|εκατ|δισ|τρισ)",
    re.IGNORECASE,
)
_THOUSANDS = re.compile(r"\s?(?:(?:k|m|mio|mln|εκ)\b|milli|thousand|χιλ|εκατ)", re.IGNORECASE)
_UNIT_BEFORE = re.compile(r"(?:[€$£¥]|\b(?:EUR|USD|GBP))\s?$")
_MONEY_AFTER = re.compile(r"\s?(?:[$¢£¤¥\u20a0-\u20cf]|(?:EUR|USD|GBP|CHF|euros?|ευρώ|dollars?|pounds?|kr|zł|Kč)\b)", re.IGNORECASE)
_MONEY_BEFORE = re.compile(r"(?<!\d)(?<!\d\s)(?:[$¢£¤¥\u20a0-\u20cf]|\b(?:EUR|USD|GBP|CHF))\s?$")  # in "189 € 10 days" it is that of the 189
_LARGEST_COUNT = 12
# The unit can stand somewhere else, such as in the head of a table ("EUR million"). Whether it is right, the model sees.
_SCALES = (1, 1e3, 1e6, 1e9, 1e-3, 1e-6, 1e-9)
_MOST_DIGITS = 15  # more is a key or a code, of which the beginning is compared
_MOST_IN_A_LINE = 12  # with more figures nearly every small number is a result of two of them
_ENOUGH_DIGITS = 3  # a result with fewer fits nearly always, so then the model has to look at it
_MOST_IN_A_MESSAGE = 24  # of prices, quantities and percentages. With more, each line is read on its own
_MOST_RESULTS = 72  # of one message. Each can fit a figure from nowhere, so what is said less often is left out first
_MOST_RATES = 6  # percentages that a total in the document is tried with
_MOST_ROUNDS = 5  # of looking for totals that rest on others
_LONGEST_LINE = 2000  # characters of a line in which a split is looked for
# The numbers in a place such as "rows 3 2", of which each can count the cells of a column
_PLACE = re.compile(r"(?<!\d)\d{1,6}(?!\d)")
_ONLY_SOME = ", only some of them"  # so the Excel service ends the first head of a table that holds only the largest groups
# How a whole is split, such as "30/40/30". With two parts a dash means a range more often.
_PART = r"\d{1,2}(?:[.,]\d+)?"
_SPLIT = re.compile(rf"(?<![\w.,/:+–-])(?<!\d[/:+–-]\s)(?<!\d\s[/:+–-]\s){_PART}(?:(?:\s?[/:+]\s?{_PART})+|(?:\s?[–-]\s?{_PART}){{2,}})(?![\w/:+–-])")
# The columns of such values: what can be added up, and what comes in the order of time. The words are those of the Excel service.
_NOT_ADDED = re.compile(r"\) / |\b(?:AVERAGE|MIN|MAX)\w*\(")
_PERIODS = re.compile(r"(?:quarter|month|year)(?: and year)? of |(?:quarter|month|year)$")
_VALUE = re.compile(rf"\+?([-–−]?)\s?[€$£¥]?\s?([-–−]?)({_NUMBER.pattern})(?!\d)[^\d(]{{0,12}}")


@dataclass(frozen=True)
class Sentence:
    where: str  # for whoever has to correct it, such as "Slide 5, notes"
    text: str
    group: int = 0  # sentences of one slide or section: a figure may be worked out from the others there
    is_data: bool = False  # a single number, such as a value of a chart
    from_file: bool = False  # its figures can come from a file of the user, which is not in the material
    unit: str = ""  # of a single number, where the plan says it beside the number
    in_row: bool = False  # a cell of a table, whose ``group`` is its row: it may be worked out from the others there


Reading = tuple[float, int]  # the value, and how many decimals it was written with


def _readings(written: str) -> list[Reading]:
    """What this can mean: 3.100 is three thousand one hundred, or three and a bit."""
    marks = re.findall(r"\D", written)
    digits = re.sub(r"\D", "", written)
    if not marks or len(digits) > _MOST_DIGITS:
        return [(float(digits[:_MOST_DIGITS]), 0)]
    last = len(re.split(r"\D", written)[-1])
    as_decimal = (int(digits) / 10 ** last, last)
    if marks[-1] not in ".,":
        # "800 000" is one number, and "5 200" can be two.
        return [(float(digits), 0), *((float(part), 0) for part in re.split(r"\D", written))]
    if len(marks) > 1:
        return [as_decimal] if marks[-1] != marks[-2] else [(float(digits), 0)]
    return [(float(digits), 0), as_decimal] if last == 3 else [as_decimal]


def values(text: str) -> list[float]:
    return [value for found in _NUMBER.finditer(text) for value, _ in _readings(found[0])]


@dataclass(frozen=True)
class _Figure:
    written: str
    readings: list[Reading]
    is_share: bool  # in percent
    in_thousands: bool = False  # or in millions: a word says so after it


def _figures(text: str) -> Iterator[tuple[re.Match[str], _Figure]]:
    for found in _NUMBER.finditer(text):
        if not re.search(r"[^\W\d_]-?$", text[max(0, found.start() - 2):found.start()]):  # Q3, COVID-19
            yield found, _Figure(
                found[0], _readings(found[0]), bool(_PERCENT.match(text, found.end()) or _TO_A_PERCENT.match(text, found.end())), bool(_THOUSANDS.match(text, found.end())),
            )


def _before(text: str, found: re.Match[str]) -> str:
    return text[max(0, found.start() - 6):found.start()]


def _has_unit(text: str, found: re.Match[str]) -> bool:
    return bool(_UNIT_AFTER.match(text, found.end()) or _UNIT_BEFORE.search(_before(text, found)))


def _is_price(text: str, found: re.Match[str]) -> bool:
    return bool(_MONEY_AFTER.match(text, found.end()) or _MONEY_BEFORE.search(_before(text, found)))


def _is_count(found: re.Match[str]) -> bool:
    return found[0].isdigit() and len(found[0]) <= _MOST_DIGITS and int(found[0]) <= _LARGEST_COUNT


def _to_check(sentence: Sentence) -> Iterator[_Figure]:
    text = sentence.text if sentence.is_data else _DATE.sub(" ", sentence.text)
    # A small number in a cell can be calculated with, also when it is written as a text.
    is_number = sentence.is_data or sentence.in_row and value_and_unit(text) is not None
    for found, figure in _figures(text):
        if is_number or _has_unit(text, found) or not _is_count(found):
            yield replace(figure, is_share=True) if sentence.in_row and sentence.unit == "%" else figure


class _Given:
    def __init__(self, values: Iterable[float]) -> None:
        self._sorted = sorted(set(values))

    def has(self, readings: list[Reading], scales: tuple[float, ...] = (1,)) -> bool:
        return self.find(readings, scales) is not None

    def find(self, readings: list[Reading], scales: tuple[float, ...] = (1,)) -> float | None:
        for (value, decimals), scale in itertools.product(readings, scales):
            room = 0.5 * 10 ** -decimals * scale * (1 + 1e-9)
            at = bisect_left(self._sorted, value * scale - room)
            if at < len(self._sorted) and self._sorted[at] <= value * scale + room:
                return self._sorted[at]
        return None


def is_year(value: float) -> bool:
    return 1900 <= value <= 2100 and value.is_integer()


class _Results:
    """What can be worked out from some figures.

    shortcut: from two of them only. A total of more is not found; add it when people meet that.
    """

    def __init__(self, lines: Iterable[Iterable[tuple[float, bool | None]]]) -> None:
        """Each value with whether it is in percent: 80 € and 5% make no 85. None when nobody says it."""
        sums, ratios, shares = [], [], []
        for line in lines:
            values = sorted({(value, is_share) for value, is_share in line if not is_year(value)}, key=str)
            if len(values) > _MOST_IN_A_LINE:
                continue
            for (a, is_share), (b, other) in itertools.permutations(values, 2):
                if is_share is not other and None not in (is_share, other):
                    continue
                sums += a + b, abs(a - b)
                if b:
                    ratios.append(a / b)
                    shares += a / b * 100, abs(a - b) / b * 100
        self._sums, self._ratios, self._shares = _Given(sums), _Given(ratios), _Given(shares)

    def have(self, figure: _Figure) -> bool:
        digits = len(re.sub(r"\D", "", figure.written))
        if digits < 2 and not figure.is_share:  # something fits nearly always
            return False
        scales = _SCALES if digits > 2 else (1,)  # "690 million" from two figures in billions
        others = self._shares if figure.is_share else self._ratios
        return self._sums.has(figure.readings, scales) or others.has(figure.readings)


@dataclass
class _Amounts:
    """The figures of a line or a message by what they can be."""

    shares: set[float] = field(default_factory=set)  # in percent
    amounts: set[float] = field(default_factory=set)
    prices: set[float] = field(default_factory=set)  # with a currency
    quantities: set[float] = field(default_factory=set)  # with no unit that is known, such as "45 chairs"
    # What the text lists, in four ways: each price, or times the quantity before it, or after it, or all quantities before it, such
    # as "2 rooms for 3 nights at 90 €". And without any price, each amount.
    listed: tuple[list[float], ...] = field(default_factory=lambda: ([], [], [], []))
    bare: list[float] = field(default_factory=list)

    def add(self, line: str) -> None:
        if len(line) <= _LONGEST_LINE:
            for found in [found for found in _SPLIT.finditer(line) if abs(sum(_parts(found[0])) - 100) < 0.01]:
                self.shares.update(_parts(found[0]))
                line = line.replace(found[0], " ; ")
        line = _DATE.sub(" ", line)
        quantity, all_before, is_open = None, 1.0, False  # whether the last price still has no quantity after it
        for found, figure in _figures(line):
            value, has_unit = figure.readings[0][0], _has_unit(line, found)
            if figure.is_share:
                self.shares.add(figure.readings[-1][0])
                continue
            if has_unit or not (_is_count(found) or is_year(value)):
                self.amounts.add(value)
            if _is_price(line, found):
                self.prices.add(value)
                for prices, cost in zip(self.listed, (value, value * (quantity or 1), value, value * all_before)):
                    prices.append(cost)
                quantity, all_before, is_open = None, 1.0, True
                continue
            if value in self.amounts:
                self.bare.append(value)
            if value > 1 and not has_unit and not is_year(value):
                self.quantities.add(value)
                quantity = value
                all_before *= value
                if is_open:
                    self.listed[2][-1] *= value
                    is_open = False

    def lists(self) -> list[list[float]]:
        return [items for items in (self.listed if self.prices else (self.bare,)) if len(items) > 1]

    def rates(self) -> list[float]:
        return [share / 100 for share in self.shares if 0 < share < 100]


def _one_step(amounts: Iterable[float], rates: list[float]) -> set[float]:
    """A percentage of each amount, the amount with it added or taken off, and the amount before it was added."""
    return {result for a in amounts for rate in rates for result in (a * rate, a * (1 + rate), a * (1 - rate), a / (1 + rate))}


def _two_steps(amounts: Iterable[float], rates: list[float]) -> set[float]:
    """Such as 30% of a price with its tax."""
    return {
        a * first * second for a in amounts for one, other in itertools.permutations(rates, 2)
        for first in (1 + one, 1 - one, 1 / (1 + one)) for second in (other, 1 + other, 1 - other)
    }


class _Calculated:
    """Percentages of the amounts in the same line. And for a message of the user, which often is a list, also over its lines:
    a quantity times a price, the difference of two such costs, the sum of all that it lists, and percentages of them.
    """

    def __init__(self, lines: Iterable[str], messages: Iterable[str]) -> None:
        results: set[float] = set()
        rates: set[float] = set()
        self._shares: list[float] = []  # of the items in the sum of a message
        # A year of a monthly price and the other way round, and a sum for each of a given number: they fit, but may mean nothing.
        self._loose: list[float] = []
        self.counts: set[float] = set()
        for line in lines:
            read = _Amounts()
            read.add(line)
            rates.update(read.rates())
            if len(read.shares) + len(read.amounts) <= _MOST_IN_A_LINE:
                results |= _one_step(read.amounts, read.rates())
        for message in messages:
            results |= self._of_a_message(message.splitlines())
        self._results = _Given(results)
        self._share, self._may_fit = _Given(self._shares), _Given(self._loose)
        self.rates = list(rates) if len(rates) <= _MOST_RATES else []

    def _sums(self, read: _Amounts) -> tuple[set[float], set[float]]:
        """The sums of all that a message lists. And when one amount is larger than each other one, such as an income: the sum of these, and
        what is left of it."""
        sums, left = set(), set()
        for items in read.lists():
            total, largest = sum(items), max(items)
            sums.add(total)
            wholes = [total]
            if len(items) > 2 and items.count(largest) == 1:
                rest = total - largest
                left |= {rest, abs(largest - rest)}
                wholes += largest, rest
                self._shares += rest / largest * 100, abs(largest - rest) / largest * 100
            if len(items) <= _MOST_IN_A_LINE:
                self._shares += (item / whole * 100 for whole in wholes for item in items if item <= whole)
        return sums, left

    def _of_a_message(self, lines: list[str], *, is_whole: bool = True) -> set[float]:
        read = _Amounts()
        for line in lines:
            read.add(line)
        prices, quantities, rates = read.prices, read.quantities, read.rates()
        sums, remainders = self._sums(read) if is_whole else (set(), set())
        results = {cost for items in read.listed[1:] for cost in items if cost not in prices} | sums | remainders
        if len(quantities) <= _MOST_RATES:
            self.counts |= quantities
            self._loose += (total / count for total in sums for count in quantities)
        if len(read.shares) + len(prices) + len(quantities) > _MOST_IN_A_MESSAGE:
            with_rates = _one_step(sums, rates) if len(rates) <= _MOST_RATES else set()
            return (results | with_rates).union(*(self._of_a_message([line], is_whole=False) for line in lines if len(lines) > 1))
        if is_whole and len(prices) <= _MOST_IN_A_LINE:
            self._loose += (result for price in (*prices, *(sums | remainders if prices else ())) for result in (price * 12, price / 12))
        costs = {price * quantity for price in prices for quantity in quantities}
        for more in (
            costs, _one_step(sums, rates), _one_step(prices, rates), {abs(a - b) * quantity for a, b in itertools.combinations(prices, 2) for quantity in quantities},
            _two_steps(prices, rates), _one_step(costs, rates), {abs(a - b) for a, b in itertools.combinations(costs, 2)}, _two_steps(sums, rates),
            _two_steps(costs, rates),
        ):
            if len(results | more) <= _MOST_RESULTS:
                results |= more
        return results

    def have(self, figure: _Figure, *, is_data: bool) -> bool:
        if (figure.is_share or is_data) and self._share.has(figure.readings):
            return True
        return not figure.is_share and self._results.has(figure.readings, (1e3, 1e6) if figure.in_thousands else (1,))

    def may_have(self, figure: _Figure) -> bool:
        return not figure.is_share and self._may_fit.has(figure.readings)


def _parts(split: str) -> list[float]:
    return [float(part.replace(",", ".")) for part in re.findall(_PART, split)]


def value_and_unit(cell: str) -> tuple[float, list[Reading], str] | None:
    """What a cell with one figure holds: its value, all that it can mean, and what stands around the figure."""
    found = _VALUE.fullmatch(cell.strip())
    if not found:
        return None
    readings = _readings(found[3])
    return readings[0][0] * (-1 if found[1] or found[2] else 1), readings, re.sub(r"[-–−+\s]", "", cell.replace(found[3], "", 1))


def _value(cell: str) -> float | None:
    found = value_and_unit(cell)
    return found[0] if found else None


def can_be_added(head: str) -> bool:
    """Whether the sum of this column says something, by its head in a table that a program worked out."""
    return not _NOT_ADDED.search(head)


def tables(text: str) -> Iterator[tuple[list[str], list[list[str]], bool]]:
    """The tables in such a text: their heads, their rows, and whether no row was left out."""
    heads: list[str] = []
    rows: list[list[str]] = []
    for line in [*text.splitlines(), ""]:
        cells = line.split(" | ")
        if heads and len(cells) == len(heads) and any(_value(cell) is not None for cell in cells[1:]):
            rows.append(cells)
            continue
        if rows:
            yield heads, rows, not line.startswith("... ") and not heads[0].endswith(_ONLY_SOME)
        heads, rows = (cells, []) if len(cells) > 1 else ([], [])


def _columns_of(where: str, at: int) -> Iterator[tuple[str, int, bool]]:
    """The columns and rows that the figure at this place is one of, its number there, and whether that is a row of a table."""
    part, comma, place = where.rpartition(", ")
    yield where, at, False  # the sentences of one text
    numbers = list(_PLACE.finditer(place))[-3:]
    is_cell = bool(re.search(r"rows \d{1,6} \d{1,6}$", place))
    for number in numbers:
        yield f"{part}{comma}{place[:number.start()]}#{place[number.end():]}", int(number[0]), is_cell and number is numbers[-1]


@dataclass
class _Run:
    """Figures that follow each other, all with support."""

    total: float = 0
    count: int = 0
    first: float = 0
    is_open: bool = True  # none without support was met

    def add(self, value: float) -> None:
        self.first = value if not self.count else self.first
        self.total, self.count = self.total + value, self.count + 1


class _Totals:
    """The totals in a document: a figure that is the sum of those above it, or below it, or what is left of a total above it, when
    all of these have support. It then has support itself, so its tax and the sum with that tax follow. Only a few sums for a
    column and not any of its figures, as most figures from nowhere would fit some of them. Signs do not count, as a discount is
    written with or without.

    ``left`` holds the figures without support by the place of their sentence. What is found here is taken out of it.
    """

    def __init__(self, sentences: list[Sentence], left: dict[int, list[_Figure]], rates: list[float], counts: set[float]) -> None:
        self._sentences, self._left, self._rates, self._counts = sentences, left, rates, counts
        self._doubtful: set[int] = set()
        self._totals: set[float] = set()  # that the document says
        self._sums: set[float] = set()  # of whole columns, also when no total stands under them
        self._means: set[float] = set()  # of whole columns
        self._shares: dict[int, set[float]] = {}  # of the items in such sums, for each group
        self._made: set[int] = set()  # the places of totals that nothing else supports: one of them may not support the next
        self._averages: set[int] = set()
        # The places of the figures in one column, and whether a sum of all of it says something.
        self._columns: dict[tuple[int, str, bool], list[tuple[int, int, float]]] = {}
        self._across: set[tuple[int, str, bool]] = set()
        for at, sentence in enumerate(sentences):
            if not sentence.from_file and (found := self._value_of(sentence)):
                value, is_money = found
                for place, number, across in _columns_of(sentence.where, at):
                    key = (sentence.group, place, is_money)
                    self._columns.setdefault(key, []).append((number, at, value))
                    if across:
                        self._across.add(key)
        self._columns = {key: sorted(cells, key=lambda cell: cell[:2]) for key, cells in self._columns.items() if len(cells) > 1}

    def _value_of(self, sentence: Sentence) -> tuple[float, bool] | None:
        """The last figure of this sentence that is no share, and whether it is money."""
        if sentence.is_data:
            value = float(sentence.text)
            return (value, bool(_MONEY_AFTER.match(sentence.unit))) if math.isfinite(value) and "%" not in sentence.unit else None
        text = _DATE.sub(" ", sentence.text)
        for found, figure in reversed(list(_figures(text))):
            is_money, value = _is_price(text, found), figure.readings[0][0]
            if not figure.is_share and (is_money or not is_year(value)):
                return value * (-1 if (_value(text) or 0) < 0 else 1), is_money
        return None

    def settle(self) -> set[int]:
        """Takes out what has support. Gives the places of short figures, which can fit by chance."""
        for _ in range(_MOST_ROUNDS):  # a total, its tax, and the sum of both
            before = sum(map(len, self._left.values()))
            for key, cells in self._columns.items():
                self._read(key, cells)
            sums = _Given(self._sums)
            said = (sums.find(figure.readings) for figures in self._left.values() for figure in figures if not figure.is_share)
            self._totals.update(total for total in said if total is not None)
            results = self._sums | self._totals
            for more in (_one_step(self._totals, self._rates), _two_steps(self._totals, self._rates)):
                if len(more) <= _MOST_RESULTS:
                    results |= more
            known = _Given(results)
            for at in list(self._left):
                shares = _Given(self._shares.get(self._sentences[at].group, ()))
                self._take(at, lambda figure: not figure.is_share and known.has(figure.readings)
                           or (figure.is_share or self._sentences[at].is_data) and shares.has(figure.readings))
            if not self._left or before == sum(map(len, self._left.values())):
                break
        # These fit, but may mean nothing: the difference of two totals, an average, and a total for each of a given number.
        wholes = self._sums | self._totals
        loose = self._means | {total / count for total in wholes for count in self._counts if len(wholes) <= _MOST_RATES}
        loose |= {abs(a - b) for a, b in itertools.combinations(wholes, 2) if len(wholes) <= _MOST_RATES}
        may_fit = _Given(loose)
        for at in list(self._left):
            self._take(at, lambda figure: not figure.is_share and may_fit.has(figure.readings), is_sure=False)
        return self._doubtful

    def _take(self, at: int, has_support: Callable[[_Figure], bool], *, is_sure: bool = True) -> None:
        still = []
        for figure in self._left[at]:
            if not has_support(figure):
                still.append(figure)
            elif not is_sure or _digits(figure) < _ENOUGH_DIGITS:
                self._doubtful.add(at)
        if still:
            self._left[at] = still
        else:
            del self._left[at]

    def _read(self, key: tuple[int, str, bool], cells: list[tuple[int, int, float]]) -> None:
        # All above, without those that are totals, those since the last total, and the totals.
        whole, items, since, totals = _Run(), _Run(), _Run(), _Run()
        before = last = 0.0  # the last two totals
        values: list[float] = []
        for _, at, value in cells:
            if at in self._averages:
                continue
            sums = [run.total for run in (whole, items, since, totals) if run.is_open and run.count > 1]
            if items.is_open and items.count > 2:  # an income and what is spent of it
                sums += items.total - items.first, 2 * items.first - items.total
            if totals.count and since.is_open and since.count:  # with a tax, less a discount, and less a discount and with the delivery
                sums += last + since.total, last - since.total, last - 2 * since.first + since.total
            if totals.count > 1:
                sums.append(last - before)
            known = _Given(map(abs, sums))
            if at in self._left:
                self._take(at, lambda figure: not figure.is_share and known.has(figure.readings))
                if at not in self._left:
                    self._made.add(at)
                elif items.is_open and items.count > 1:
                    mean = _Given([abs(items.total / items.count)])
                    self._take(at, lambda figure: not figure.is_share and mean.has(figure.readings))
                    if at not in self._left:
                        self._averages.add(at)
                        continue
            if at in self._left:
                whole.is_open = items.is_open = since.is_open = False
                continue
            if at not in self._made:
                whole.add(value)
            if known.has([(abs(value), 2)]):
                self._add_total(key, value, values)
                totals.add(value)
                before, last, since = last, value, _Run()
            else:
                values.append(value)
                items.add(value)
                since.add(value)
        below = _Run()
        for _, at, value in reversed(cells):
            if at in self._left and below.count > 1:
                total = _Given([abs(below.total)])
                self._take(at, lambda figure: not figure.is_share and total.has(figure.readings))
                if at not in self._left:
                    self._made.add(at)
                    self._add_total(key, value, [])
            if at in self._left:
                break
            below.add(value)
        if items.is_open and items.count and key not in self._across:
            self._means.add(items.total / items.count)
            if not totals.count:
                self._sums.add(items.total)
                self._add_shares(key, items.total, values)

    def _add_total(self, key: tuple[int, str, bool], total: float, items: list[float]) -> None:
        self._totals.add(total)
        self._add_shares(key, total, items)

    def _add_shares(self, key: tuple[int, str, bool], total: float, items: list[float]) -> None:
        if total > 0 and len(items) <= _MOST_IN_A_LINE:
            self._shares.setdefault(key[0], set()).update(item / total * 100 for item in items)


class _WorkedOut:
    """What follows from the values that a program worked out from a file: lines such as "SUM(all amount) = €473,656", and
    tables with a line of heads and " | " between the cells.

    Only of what belongs together: two values of a column, two columns of a row, rows that follow each other in time, and
    parts of the sum of a column. Else most figures from nowhere would fit too.
    """

    def __init__(self, texts: Iterable[str]) -> None:
        self._sums: list[float] = []
        self._ratios: list[float] = []
        self._shares: list[float] = []
        for text in texts:
            self._read(text)
        self._found = _Given(self._sums), _Given(self._ratios), _Given(self._shares)

    def _read(self, text: str) -> None:
        for heads, rows, whole in tables(text):
            self._add_table(heads, [[_value(cell) for cell in row[1:]] for row in rows], whole=whole)
        single = [_value(line.rpartition(" = ")[2]) for line in text.splitlines() if " = " in line and " | " not in line]
        self._add_row(single)

    def _add_table(self, heads: list[str], rows: list[list[float | None]], *, whole: bool) -> None:
        in_time = bool(_PERIODS.match(heads[0]))
        totals: list[float | None] = []
        for head, column in zip(heads[1:], zip(*rows)):
            values = [value for value in column if value is not None]
            added = can_be_added(head)
            totals.append(sum(values) if whole and added else None)
            self._add_column(values, totals[-1], added=added, in_time=in_time)
        for row in (*rows, totals):
            self._add_row(row)

    def _add_row(self, row: Iterable[float | None]) -> None:
        for a, b in itertools.permutations([value for value in row if value], 2):
            self._ratios.append(a / b)
            if abs(a) < abs(b):
                self._shares.append(a / b * 100)

    def _add_column(self, values: list[float], total: float | None, *, added: bool, in_time: bool) -> None:
        pairs = list(itertools.combinations(values, 2))
        self._sums += (abs(a - b) for a, b in pairs)
        self._ratios += (max(a, b) / min(a, b) for a, b in pairs if min(a, b) > 0)
        if in_time:
            runs = range(1, len(values) // 2 + 1) if added else (1,)
            spans = [(sum(values[at:at + n]), sum(values[at + n:at + 2 * n])) for n in runs for at in range(len(values) - 2 * n + 1)]
            self._shares += (abs(b - a) / a * 100 for a, b in [*spans, *zip(values[:1], values[-1:])] if a > 0)
        if not added:
            return
        # Of which parts a share is said: rows that follow each other, or the largest ones. Two of any fit by chance too often.
        ordered = values if in_time else sorted(values, reverse=True)
        starts = range(len(values)) if in_time else (0,)
        parts = [sum(ordered[at:end]) for at in starts for end in range(at + 2, len(values) + 1)]
        self._sums += (*(a + b for a, b in pairs), *parts)
        if total:
            self._shares += (part / total * 100 for part in (*values, *parts))

    def have(self, figure: _Figure, *, is_data: bool) -> bool:
        sums, ratios, shares = self._found
        if figure.is_share:
            return shares.has(figure.readings)
        scales = (1e3, 1e6) if figure.in_thousands else (1,)
        return sums.has(figure.readings, scales) or ratios.has(figure.readings) or is_data and shares.has(figure.readings)


def _digits(figure: _Figure) -> int:
    return len(re.sub(r"\D", "", figure.written).lstrip("0"))


def rates(text: str) -> set[float]:
    """The percentages that it names, such as that of a tax. None when there are many, as one of them would fit."""
    found = {figure.readings[-1][0] / 100 for _, figure in _figures(text) if figure.is_share}
    return found if len(found) <= _MOST_RATES else set()


def stand_in(sentences: Iterable[Sentence], material: str) -> tuple[dict[int, set[float]], Counter[float]]:
    """The figures of the material that each sentence has, by its place, also rounded, and how often each stands there. Not those that
    stand nearly everywhere: short ones, and years."""
    times = Counter(values(material))
    ordered = sorted(times)
    found: dict[int, set[float]] = {}
    for at, sentence in enumerate(sentences):
        for figure in _to_check(sentence):
            value = figure.readings[0][0]
            if _digits(figure) >= _ENOUGH_DIGITS and value != 100 and not is_year(value):
                for reading, decimals in figure.readings:
                    room = 0.5 * 10 ** -decimals * (1 + 1e-9)
                    first = bisect_left(ordered, reading - room)
                    fit = itertools.takewhile(lambda one: one <= reading + room, ordered[first:first + _MOST_RESULTS])
                    found.setdefault(at, set()).update(fit)
    return found, times


def not_given(
    sentences: list[Sentence], material: str, today: date | None = None, worked_out: Iterable[str] = (),
    messages: Iterable[str] = (), own: Iterable[Iterable[float]] = (),
) -> tuple[dict[int, str], set[int]]:
    """The sentences with a figure that the material does not have: their place in the list, and the figure. And those with
    a short one that may be a result, which somebody has to judge.

    ``worked_out`` are the parts of the material that hold values which a program worked out from a file, and ``messages``
    those that the user wrote. ``own`` are the rows of the document's own tables, when the material supports these."""
    today = today or date.today()
    given = _Given([*values(material), 100, today.day, today.month, today.year, today.year + 1])
    left: dict[int, list[_Figure]] = {}  # the figures that have no support yet
    beside: dict[int, set[tuple[float, bool | None]]] = {}  # the given figures of each group
    for at, sentence in enumerate(sentences):
        for figure in () if sentence.from_file else _to_check(sentence):
            if given.has(figure.readings, _SCALES):
                beside.setdefault(sentence.group, set()).add((figure.readings[0][0], figure.is_share or (None if sentence.is_data and not sentence.in_row else False)))
            else:
                left.setdefault(at, []).append(figure)
    if not left:
        return {}, set()
    from_files = _WorkedOut(worked_out)
    from_lines = _Results(
        ((figure.readings[0][0], figure.is_share) for _, figure in _figures(_DATE.sub(" ", line))) for line in material.splitlines()
    )
    calculated = _Calculated(material.splitlines(), messages)
    own = [[(value, None) for value in row] for row in own]
    in_tables, from_rows = _Given(value for row in own for value, _ in row), _Results(own)
    doubtful: set[int] = set()
    for at, open_ones in list(left.items()):
        is_data = sentences[at].is_data
        from_group = _Results([beside.get(sentences[at].group, ())])
        still = []
        for figure in open_ones:
            # A value of a chart has to stand in the material itself, or follow from a file or such a calculation.
            if not is_data and (from_lines.have(figure) or from_group.have(figure)):
                continue
            if sentences[at].in_row and from_group.have(figure):
                continue
            if not is_data and (from_rows.have(figure) or not (figure.is_share or figure.in_thousands) and in_tables.has(figure.readings)):
                if _digits(figure) < _ENOUGH_DIGITS:
                    doubtful.add(at)
            elif from_files.have(figure, is_data=is_data) or calculated.have(figure, is_data=is_data):
                if _digits(figure) < _ENOUGH_DIGITS:
                    doubtful.add(at)
            elif calculated.may_have(figure):
                doubtful.add(at)
            else:
                still.append(figure)
        left[at] = still
    left = {at: still for at, still in left.items() if still}
    if left:
        doubtful |= _Totals(sentences, left, calculated.rates, calculated.counts).settle()
    return {at: still[0].written for at, still in left.items()}, doubtful - left.keys()
