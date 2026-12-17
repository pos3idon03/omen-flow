"""How a value is stored, shown and formatted, by its unit: "%" is a share, a currency is money, "date" is a day."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from excel_mcp.designer.figures import decimals, office_format, written
from excel_mcp.designer.formulas import day_of, fold, serial

DATE, MONTH, YEAR = "date", "month", "year"
DAYS = (DATE, MONTH)
CURRENCIES = {"€", "$", "£", "¥", "EUR", "USD", "GBP", "CHF", "RON", "BGN", "PLN", "SEK", "DKK", "NOK", "CZK", "TRY", "₺", "zł", "lei"}
_ISO = re.compile(r"(\d{4})-(\d\d?)-(\d\d?)(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?)?")
_LOCALES = {"en": "809"}
_MINUS = "−"
# how files and people write that there is no value
_NO_VALUE = {"", "-", "–", "—", "--", "n/a", "#n/a", "na", "n.a.", "null", "nan", "none"}


def iso_day(words: Any) -> int | None:
    match = _ISO.fullmatch(words) if isinstance(words, str) else None
    try:
        return serial(dt.date(*map(int, match.groups()))) if match else None
    except ValueError:
        return None


def is_empty(value: Any) -> bool:
    return value is None or isinstance(value, str) and value.strip().casefold() in _NO_VALUE


def is_money(unit: str | None) -> bool:
    return unit in CURRENCIES


def stored(value: Any, unit: str | None) -> Any:
    """5 with the unit % is 0.05 in a cell."""
    return round(value / 100, 12) if unit == "%" and isinstance(value, (int, float)) else value


def is_no_day(value: Any, unit: str | None) -> bool:
    """Whether a number with the unit of a day is none that a calendar has."""
    return unit in DAYS and isinstance(value, (int, float)) and not serial(dt.date.min) <= value < serial(dt.date.max) + 1


def planned(value: Any, unit: str | None) -> Any:
    """The way back, for a plan."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if unit in DAYS:
        return day_of(value).isoformat()
    value = round(value * 100, 10) if unit == "%" else value
    return int(value) if float(value).is_integer() else value


def places_of(values: list[Any], unit: str | None, literal: bool) -> int:
    """As many decimals as written values need. Worked out values get a usual number of them."""
    numbers = [planned(v, "%") if unit == "%" else v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if all(abs(v - round(v)) < 1e-9 for v in numbers):
        return 0
    if literal:
        return 2 if is_money(unit) else decimals(numbers)
    largest = max(map(abs, numbers))
    if unit == "%":
        return 1
    if is_money(unit):
        return 0 if largest >= 10_000 else 2
    return 0 if largest >= 1000 else 2 if largest < 10 else 1


def looks_like_names(name: str, values: list[Any]) -> bool:
    """Years and numbers of orders are names: 2026 and not 2,026."""
    numbers = [v for v in values if v is not None]
    if not numbers or not all(isinstance(v, (int, float)) and float(v).is_integer() for v in numbers):
        return False
    return all(1900 <= v <= 2100 for v in numbers) or bool(re.search(
        r"\b(id|code|no|nr|zip|year|sku|κωδ\w*|αρ|α/α|έτος)\b", fold(name)))


def _locale(language: str) -> str:
    start = office_format([1], language).partition("]")
    return f"{start[0]}]" if start[1] else ""


def number_format(unit: str | None, places: int, language: str) -> str:
    if unit in DAYS:
        locale = _locale(language) or f"[$-{_LOCALES['en']}]"
        if unit == MONTH:
            return f"{locale}mmm yyyy"
        if language == "en":
            return f"{locale}d mmm yyyy"
        sign = "." if language in ("de", "ro", "ru", "uk", "pl", "bg", "cs", "fi", "nb", "da", "tr", "hr", "sr", "hu", "sq") else "/"
        return f"{locale}dd{sign}mm{sign}yyyy".replace(".", "\\.")
    if unit == YEAR:
        return "0"
    sample = [1 if not places else 10.0 ** -min(places, 2)]
    plain = office_format(sample, language, "" if unit == "%" else unit or "") if unit != "%" else \
        office_format(sample, language) + "%"
    if places > 2:
        plain = plain.replace("0.00", "0." + "0" * places)
    locale = _locale(language)
    return f"{plain};{locale}{_MINUS}{plain[len(locale):]}"


def shown(value: Any, unit: str | None, places: int, language: str) -> str:
    """What a reader sees in the cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, str):
        return value
    if unit in DAYS:
        day = day_of(value)
        return f"{day.month:02d}/{day.year}" if unit == MONTH else f"{day.day:02d} {day.month:02d} {day.year}"
    if unit == YEAR:
        return str(int(value))
    if unit == "%":
        return written(value * 100, language, "%", places)
    return written(value, language, unit or "", places)
