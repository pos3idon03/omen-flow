"""Expressions by meaning: read with a small strict grammar, worked out here, and written as formulas of Excel.

    [Quantity] * [Price]        cells of the same row
    SUM(Sales[Amount])          a whole column of the table named Sales
    price * (1 - fee)           inputs and results by their names

Nothing of what the model writes reaches the file as it is. A formula is put together from the parsed tree alone, so a
function that is not in ``FUNCTIONS`` cannot get in.
"""

from __future__ import annotations

import datetime as dt
import math
import operator
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Any

LONGEST, DEEPEST = 600, 40
BRACES = re.compile(r"\{+([^{}]*)\}+")  # a formula inside a text. Models write two braces as well
_LONGEST_CRITERION = 255  # with * or ?, as in Excel
_EPOCH = dt.date(1899, 12, 30)


class FormulaError(ValueError):
    """What is wrong with an expression, as the end of a sentence for the model."""


class Err(str):
    """An error value of Excel, such as #DIV/0!"""


DIV, VALUE, NA, NUM = Err("#DIV/0!"), Err("#VALUE!"), Err("#N/A"), Err("#NUM!")


def serial(day: dt.date) -> int:
    return (day - _EPOCH).days


def day_of(number: float) -> dt.date:
    return _EPOCH + dt.timedelta(days=int(number))


def fold(name: str) -> str:
    """Excel does not tell Price from price."""
    return unicodedata.normalize("NFC", name).casefold().strip()


# -- reading --------------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"""\s*(?:
    (?P<number>\d+(?:\.\d+)?|\.\d+) | (?P<text>"(?:[^"]|"")*") | (?P<column>\[[^\[\]]+\])
    | (?P<name>[^\W\d]\w*) | (?P<sign><>|<=|>=|==|!=|[-+*/^%(),;=<>:&]))""", re.X)
_SAME = str.maketrans({"−": "-", "–": "-", "×": "*", "·": "*", "÷": "/", "“": '"', "”": '"', "„": '"', "≤": "\x01", "≥": "\x02"})
_LEVELS = [("=", "<>", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",)]


def _tokens(words: str) -> list[tuple[str, str]]:
    words = words.translate(_SAME).replace("\x01", "<=").replace("\x02", ">=").strip().removeprefix("=").strip()
    if not words:
        raise FormulaError("is empty")
    if len(words) > LONGEST:
        raise FormulaError(f"is too long ({len(words)} characters). Use at most {LONGEST}, or a column for each step")
    found, at = [], 0
    while at < len(words):
        match = _TOKEN.match(words, at)
        if not match:
            raise FormulaError(f'cannot be read at "{words[at:at + 15].strip()}"')
        found.append((match.lastgroup, match[match.lastgroup]))
        at = match.end()
    return found


class _Reader:
    def __init__(self, words: str):
        self.left, self.depth = [*_tokens(words), ("end", "")], 0

    def next(self) -> tuple[str, str]:
        return self.left.pop(0)

    def take(self, sign: str) -> bool:
        if self.left[0] == ("sign", sign):
            self.next()
            return True
        return False

    def expect(self, sign: str) -> None:
        if not self.take(sign):
            raise FormulaError(f'needs "{sign}"' + (f' before "{self.left[0][1]}"' if self.left[0][1] else " at the end"))

    def level(self, at: int) -> tuple:
        if at == len(_LEVELS):
            return self.sign()
        node = self.level(at + 1)
        while self.left[0][0] == "sign" and (op := {"==": "=", "!=": "<>"}.get(self.left[0][1], self.left[0][1])) in _LEVELS[at]:
            self.next()
            node = ("op", op, node, self.level(at + 1))
        return node

    def whole(self) -> tuple:
        self.depth += 1
        if self.depth > DEEPEST:
            raise FormulaError("has too many brackets inside each other")
        node = self.level(0)
        self.depth -= 1
        return node

    def sign(self) -> tuple:
        minus = False
        while self.left[0] in (("sign", "-"), ("sign", "+")):
            minus ^= self.next()[1] == "-"
        node = self.single()
        while self.take("%"):
            node = ("pct", node)
        if minus:  # -2^2 is -(2^2), as in mathematics
            while self.take("^"):
                node = ("op", "^", node, self.sign())
            return ("neg", node)
        return node

    def single(self) -> tuple:
        kind, word = self.next()
        if kind == "number":
            return ("num", float(word))
        if kind == "text":
            return ("str", word[1:-1].replace('""', '"'))
        if kind == "column":
            return self.span(None, word)
        if (kind, word) == ("sign", "("):
            node = self.whole()
            self.expect(")")
            return node
        if kind != "name":
            raise FormulaError(f'has something wrong at "{word}"' if word else "ends too early")
        if self.left[0][0] == "column":
            return self.span(word, self.next()[1])
        if self.take("("):
            args = []
            while not self.take(")"):
                if args and not self.take(";"):
                    self.expect(",")
                args.append(self.whole())
            return ("call", word.upper(), args)
        if word.upper() in ("TRUE", "FALSE"):
            return ("bool", word.upper() == "TRUE")
        return ("name", word)

    def span(self, table: str | None, word: str) -> tuple:
        column = word[1:-1].strip()
        if self.left[0] == ("sign", ":") and self.left[1][0] == "column":
            self.next()
            return ("span", table, column.lstrip("@"), self.next()[1][1:-1].strip().lstrip("@"))
        return ("col", table, column.lstrip("@").strip(), column.startswith("@"))


def parse(words: str) -> tuple:
    reader = _Reader(words)
    node = reader.whole()
    if reader.left[0][0] != "end":
        raise FormulaError(f'has something wrong at "{reader.left[0][1]}"')
    return node


# -- working out ----------------------------------------------------------------------------------------------------


def number(value: Any) -> float:
    """As Excel takes a value inside a calculation. Raises the error value."""
    if isinstance(value, Err):
        raise Stop(value)
    if value is None:
        return 0
    if isinstance(value, str):
        found = as_number(value)
        if isinstance(found, str) or not math.isfinite(found):  # "nan" is a word
            raise Stop(VALUE)
        return found
    return value


class Stop(Exception):
    def __init__(self, error: Err):
        self.error = error


def _flat(args: list, strict: bool = True) -> list[float]:
    """The numbers of columns and single values. Columns pass over texts and empty cells, single values must be numbers."""
    found = []
    for arg in args:
        for value in arg if isinstance(arg, list) else [arg]:
            if isinstance(value, Err):
                raise Stop(value)
            if isinstance(arg, list):
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    found.append(value)
            elif value is not None or not strict:
                found.append(number(value))
    return found


def _average(args: list) -> Any:
    values = _flat(args)
    return math.fsum(values) / len(values) if values else DIV


def _filled(args: list) -> int:
    return sum(value is not None for arg in args for value in (arg if isinstance(arg, list) else [arg]))


def _rounded(way: str) -> Callable:
    def work(args: list) -> Any:
        places = int(number(args[1])) if len(args) > 1 else 0
        if abs(places) > 15:
            return NUM
        return float(Decimal(repr(float(number(args[0])))).quantize(Decimal(1).scaleb(-places), way))
    return work


def _if(args: list) -> Any:
    return args[1] if number(args[0]) else args[2] if len(args) > 2 else False


def _iferror(args: list) -> Any:
    return args[1] if isinstance(args[0], Err) else args[0]


def _payment(args: list) -> Any:
    rate, count, sum_now, sum_then = [float(number(arg)) for arg in (*args, 0)][:4]
    if not count:
        return NUM
    if not rate:
        return -(sum_now + sum_then) / count
    grown = _power(1 + rate, count)
    if isinstance(grown, Err):
        return grown
    return -rate * (sum_now * grown + sum_then) / (grown - 1)


def _date(args: list) -> Any:
    year, month, day = (int(number(arg)) for arg in args)
    try:
        return serial(dt.date(year + (month - 1) // 12, (month - 1) % 12 + 1, 1)) + day - 1
    except ValueError:
        return NUM


def _products(args: list) -> Any:
    rows = zip(*args)
    return math.fsum(math.prod(v if isinstance(v, (int, float)) else 0 for v in row) for row in rows)


_CRITERION = re.compile(r"(<=|>=|<>|<|>|=)?(.*)", re.S)


def compare(op: str, one: Any, two: Any) -> bool:
    """Numbers come before texts, and case does not count, as in Excel."""
    for value in (one, two):
        if isinstance(value, Err):
            raise Stop(value)
    if one is None:
        one = "" if isinstance(two, str) else 0
    if two is None:
        two = "" if isinstance(one, str) else 0
    key = [(1, fold(v)) if isinstance(v, str) else (2, v) if isinstance(v, bool) else (0, v) for v in (one, two)]
    if key[0][0] != key[1][0]:
        less, same = key[0][0] < key[1][0], False
    else:
        less, same = key[0][1] < key[1][1], key[0][1] == key[1][1]
    return {"=": same, "<>": not same, "<": less, ">": not less and not same, "<=": less or same, ">=": not less}[op]


def meets(criterion: Any) -> Callable[[Any], bool]:
    """The test that SUMIF and its like make of a criterion such as 5, "Athens", ">100" or "A*"."""
    if isinstance(criterion, Err):
        raise Stop(criterion)
    op, rest = _CRITERION.fullmatch(criterion).groups() if isinstance(criterion, str) else ("=", criterion)
    op = op or "="
    try:
        wanted: Any = float(rest) if not isinstance(rest, bool) and rest is not None else rest or 0
    except ValueError:
        wanted = rest
    if op in ("=", "<>"):
        if isinstance(wanted, str):
            if not wanted:
                return (lambda v: v is None or v == "") if op == "=" else (lambda v: v is not None)
            same = _wildcard(fold(wanted))
            return lambda v: (isinstance(v, str) and same(fold(v))) == (op == "=")
        return lambda v: (v is not None and not isinstance(v, bool) and as_number(v) == wanted) == (op == "=")
    order = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge}[op]
    if isinstance(wanted, str):
        wanted = fold(wanted)
        return lambda v: isinstance(v, str) and order(fold(v), wanted)
    return lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and order(v, wanted)


def _wildcard(pattern: str) -> Callable[[str], bool]:
    """* is any text and ? any letter, after ~ they are themselves. Each piece between two stars is taken where it comes
    first, so nothing is ever tried again: one pattern with ".*" in it takes hours for "*a*a*a*a*b"."""
    if len(pattern) > _LONGEST_CRITERION and re.search("[*?]", pattern):
        raise Stop(VALUE)
    pieces, sizes = [""], [0]
    for sign in re.findall(r"~[*?~]|.", pattern, re.S):
        if sign == "*":
            pieces.append("")
            sizes.append(0)
        else:
            pieces[-1] += "." if sign == "?" else re.escape(sign[-1])
            sizes[-1] += 1
    first, *middle = (re.compile(piece, re.S) for piece in pieces)
    if not middle:
        return lambda words: bool(first.fullmatch(words))
    last = middle.pop()

    def same(words: str) -> bool:
        found = first.match(words)
        for piece in middle:
            found = found and piece.search(words, found.end())
        return bool(found) and len(words) - sizes[-1] >= found.end() and bool(last.match(words, len(words) - sizes[-1]))
    return same


def as_number(value: Any) -> Any:
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


@dataclass(frozen=True)
class Function:
    least: int
    most: int
    work: Callable[[list], Any] | None  # None: the book works it out, because it looks at whole columns by a criterion
    ranges: str = ""  # "all", "only" for nothing but columns, or the positions of the columns
    unit: int | None = 0  # whose unit the answer has


MANY = 30
FUNCTIONS: dict[str, Function] = {
    "SUM": Function(1, MANY, lambda a: math.fsum(_flat(a)), "all"),
    "AVERAGE": Function(1, MANY, _average, "all"),
    "MIN": Function(1, MANY, lambda a: min(_flat(a), default=0), "all"),
    "MAX": Function(1, MANY, lambda a: max(_flat(a), default=0), "all"),
    "COUNT": Function(1, MANY, _filled, "all", None),
    "SUMIF": Function(2, 3, None, "02"), "SUMIFS": Function(3, 13, None, "0odd"),
    "COUNTIF": Function(2, 2, None, "0", None), "COUNTIFS": Function(2, 12, None, "even", None),
    "AVERAGEIF": Function(2, 3, None, "02"), "AVERAGEIFS": Function(3, 13, None, "0odd"),
    "SUMPRODUCT": Function(2, 4, _products, "only"),
    "XLOOKUP": Function(3, 4, None, "12", 2),
    "IF": Function(2, 3, _if, unit=1), "IFERROR": Function(2, 2, _iferror),
    "AND": Function(1, MANY, lambda a: all(map(number, a)), unit=None),
    "OR": Function(1, MANY, lambda a: any(list(map(number, a))), unit=None),
    "NOT": Function(1, 1, lambda a: not number(a[0]), unit=None),
    "ROUND": Function(1, 2, _rounded(ROUND_HALF_UP)), "ROUNDUP": Function(1, 2, _rounded(ROUND_UP)),
    "ROUNDDOWN": Function(1, 2, _rounded(ROUND_DOWN)), "ABS": Function(1, 1, lambda a: abs(number(a[0]))),
    "PMT": Function(3, 4, _payment, unit=2),
    "TODAY": Function(0, 0, lambda a: serial(dt.date.today()), unit=None),
    "DATE": Function(3, 3, _date, unit=None),
    "YEAR": Function(1, 1, lambda a: day_of(number(a[0])).year, unit=None),
    "MONTH": Function(1, 1, lambda a: day_of(number(a[0])).month, unit=None),
}
SAME_AS = {"COUNTA": "COUNT", "AVG": "AVERAGE", "MEAN": "AVERAGE"}
GROUPED = {"SUM": "SUMIFS", "AVERAGE": "AVERAGEIFS", "COUNT": "COUNTIFS", "MIN": "_xlfn.MINIFS", "MAX": "_xlfn.MAXIFS",
           "SUMIF": "SUMIFS", "SUMIFS": "SUMIFS", "COUNTIF": "COUNTIFS", "COUNTIFS": "COUNTIFS",
           "AVERAGEIF": "AVERAGEIFS", "AVERAGEIFS": "AVERAGEIFS"}


def measured(name: str, args: list) -> list:
    """The values that a function adds up, chooses or rounds, the most important one first. The answer has the unit of these."""
    place = FUNCTIONS[name].unit
    if place is None:
        return []
    if name in ("SUMIF", "AVERAGEIF"):
        return args[2:] or args[:1]
    return args[:1] if name in ("SUMIFS", "AVERAGEIFS") else args[place:]


def is_range(function: Function, at: int) -> bool:
    if function.ranges in ("all", "only"):
        return True
    if function.ranges == "0odd":
        return at == 0 or at % 2 == 1
    if function.ranges == "even":
        return at % 2 == 0
    return str(at) in function.ranges


_LONGEST_TEXT = 32_767  # characters in a cell of Excel


def operate(op: str, one: Any, two: Any) -> Any:
    if op in _LEVELS[0]:
        return compare(op, one, two)
    if op == "&":
        for value in (one, two):
            if isinstance(value, Err):
                return value
        one, two = written(one), written(two)
        return one + two if len(one) + len(two) <= _LONGEST_TEXT else VALUE
    a, b = float(number(one)), float(number(two))  # whole numbers of Python would grow without an end
    try:
        found = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "/": lambda: a / b, "^": lambda: _power(a, b)}[op]()
        return found if isinstance(found, Err) or math.isfinite(found) else NUM
    except ZeroDivisionError:
        return DIV
    except (OverflowError, ValueError):
        return NUM


def _power(a: float, b: float) -> Any:
    if a == 0 and b == 0:
        return NUM
    found = a ** b
    return NUM if isinstance(found, complex) else found


def written(value: Any) -> str:
    """A value as Excel joins it to a text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).upper()
    return value if isinstance(value, str) else f"{value:.15g}"


# -- writing --------------------------------------------------------------------------------------------------------


def quoted(words: str) -> str:
    """A text inside a formula. Excel allows 255 characters in one piece."""
    return "&".join('"' + words[i:i + 250].replace('"', '""') + '"' for i in range(0, max(len(words), 1), 250))


_ORDER = {op: i for i, ops in enumerate(_LEVELS) for op in ops}


def to_excel(node: tuple, refer: Callable[[tuple], str]) -> str:
    """The formula, without the "=" at its start. ``refer`` writes references and the functions that need a book."""
    def inner(child: tuple, least: int) -> str:
        words = to_excel(child, refer)
        loose = child[0] == "op" and _ORDER[child[1]] < least or child[0] == "neg" or child[0] == "str" and len(child[1]) > 250
        return f"({words})" if loose else words

    kind = node[0]
    if kind == "num":
        return f"{node[1]:.15g}".upper().replace("E+", "E")
    if kind == "str":
        return quoted(node[1])
    if kind == "bool":
        return str(node[1]).upper()
    if kind == "pct":
        return inner(node[1], 9) + "%"
    if kind == "neg":
        return "-" + inner(node[1], 9)  # Excel reads -2^2 as (-2)^2
    if kind == "op":
        order = _ORDER[node[1]]
        return f"{inner(node[2], order)}{node[1]}{inner(node[3], order + 1)}"
    if kind == "call" and node[1] not in ("XLOOKUP",) and not node[3]:
        name = "COUNTA" if node[1] == "COUNT" else node[1]
        args = [to_excel(arg, refer) for arg in node[2]]
        if name.startswith("ROUND") and len(args) == 1:
            args.append("0")
        return f"{name}({','.join(args)})"
    return refer(node)
