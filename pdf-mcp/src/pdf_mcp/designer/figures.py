"""Numbers as the language of a document writes them, in texts and as a number format of Office.

This module knows nothing of PowerPoint, so that other services can use it as it is.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext

# Languages with a decimal comma: the code of the locale for number formats, and what parts the thousands.
_COMMA = {
    "el": ("408", "."), "de": ("407", "."), "fr": ("40C", " "), "es": ("C0A", "."), "it": ("410", "."),
    "pt": ("816", "."), "nl": ("413", "."), "ro": ("418", "."), "tr": ("41F", "."), "da": ("406", "."),
    "ru": ("419", " "), "uk": ("422", " "), "pl": ("415", " "), "bg": ("402", " "),
    "cs": ("405", " "), "sv": ("41D", " "), "fi": ("40B", " "), "nb": ("414", " "),
    "hu": ("40E", " "), "hr": ("41A", "."), "sr": ("81A", "."), "sq": ("41C", " "),
}
_CURRENCIES = ("€", "$", "£", "¥")
_MONEY = re.compile(r"[€$£¥₺]|\b(EUR|USD|GBP|CHF|RON|BGN|PLN|SEK|DKK|NOK|CZK|TRY|zł|lei)\b")
_SCALED = re.compile(r"\b(k|t|m|b|mn|mio|mln|mld|mrd|bn|tn|tsd|mil|mill|thousands?|millions?|billions?|millionen|milliarden|χιλ|χιλιάδες|εκ|εκατ"
                     r"|εκατομμύρια|δισ|тыс|млн|млрд)\b", re.I)


def names_money(words: str) -> bool:
    """Whether a unit or a heading says that its numbers are money. Millions of it are none: these are written as 4.8."""
    return bool(_MONEY.search(words)) and not _SCALED.search(re.sub(r"/\s*\w+", "", words))


def decimals(values: list[float], about: str = "") -> int:
    """As many as the values need, at most two, and the same for all of them. Money, by its unit or heading, has none or two."""
    most = max((len(f"{v:.2f}".rstrip("0").partition(".")[2]) for v in values), default=0)
    return 2 if most == 1 and names_money(about) else most


def _around(unit: str, language: str) -> tuple[str, str]:
    if unit == "%":
        return "", unit
    if unit in _CURRENCIES and language not in _COMMA:
        return unit, ""
    return "", f" {unit}" if unit else ""


def written(value: float, language: str, unit: str = "", places: int | None = None, sign: bool = False) -> str:
    places = decimals([value], unit) if places is None else places
    with localcontext() as context:  # as Office does it: 0.5 is rounded up, and 15 digits count
        context.rounding = ROUND_HALF_UP
        digits = f"{Decimal(f'{abs(value):.15g}'):,.{places}f}"
    if language in _COMMA:
        digits = digits.replace(",", " ").replace(".", ",").replace(" ", _COMMA[language][1])
    before, after = _around(unit, language)
    negative = value < 0 and any(c in "123456789" for c in digits)
    return f"{'−' if negative else '+' if sign and value > 0 else ''}{before}{digits}{after}"


def told_rows(columns: list[str], rows: list[list[float | str]], language: str) -> list[list[str]]:
    """The cells of a table. Numbers that belong together, in a column or in a row of money, have the same decimals."""
    def places(cells: list[float | str], about: str) -> int:
        return decimals([cell for cell in cells if not isinstance(cell, str)], about)

    down = [places(cells, head) for head, cells in zip(columns, zip(*rows))]
    across = [places(row, row[0]) if isinstance(row[0], str) and names_money(row[0]) else 0 for row in rows]
    return [[cell if isinstance(cell, str) else written(cell, language, "", max(down[i], least)) for i, cell in enumerate(row)]
            for row, least in zip(rows, across)]


def office_format(values: list[float], language: str, unit: str = "") -> str:
    """The number format with which a chart or a cell of Office shows these values."""
    places = decimals(values, unit)
    before, after = (f'"{part}"' if part else "" for part in _around(unit.replace('"', ""), language))
    locale = f"[$-{_COMMA[language][0]}]" if language in _COMMA else ""
    return f"{locale}{before}#,##0{'.' + '0' * places if places else ''}{after}"
