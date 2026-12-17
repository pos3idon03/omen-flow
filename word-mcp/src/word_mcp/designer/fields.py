"""What a plan may hold. Each kind of field cleans a value, reports what is wrong, and describes itself to the model."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Report = Callable[[str], None]

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f  \ud800-\udfff￾￿]")
_LONGEST = 3000


def clean_text(value: Any) -> str:
    text = str(value).replace("\r\n", "\n").replace("\t", " ")
    return unicodedata.normalize("NFC", _CONTROL.sub("", text)).strip()


def join(name: str, key: Any) -> str:
    return f"{name} {key}" if name else str(key)


@dataclass(frozen=True)
class Text:
    """``limit`` is what the model is told. A little more is accepted, because a page has room that a slide has not."""

    limit: int = 0
    optional: bool = False

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            return report(f'"{name}" must be a text.')
        text = clean_text(value)
        if len(text) > (self.limit * 1.2 or _LONGEST):
            return report(f'"{name}" is too long ({len(text)} characters). Use at most {self.limit or _LONGEST}.')
        return text

    def describe(self) -> str:
        return f" (max {self.limit})" if self.limit else ""


@dataclass(frozen=True)
class Number:
    optional: bool = False
    lowest: float = -1e15
    highest: float = 1e15

    def clean(self, value: Any, name: str, report: Report) -> float | None:
        try:
            number = math.nan if isinstance(value, bool) else float(value)
        except (TypeError, ValueError, OverflowError):
            number = math.nan
        if not math.isfinite(number):
            return report(f'"{name}" must be a plain number such as 4.8, without a unit.')
        if not self.lowest <= number <= self.highest:
            return report(f'"{name}" must be between {self.lowest:g} and {self.highest:g}.')
        return int(number) if number.is_integer() else number

    def describe(self) -> str:
        return f" ({self.lowest:g}-{self.highest:g})" if self.highest < 100 else " (number)"


class Cell(Text):
    """A text or a number, which is written in the language of the document."""

    def clean(self, value: Any, name: str, report: Report) -> Any:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return Number().clean(value, name, report)
        return super().clean(value, name, report)


@dataclass(frozen=True)
class Choice:
    options: tuple[str, ...]
    optional: bool = False
    note: str = ""  # stands for the options where these are explained elsewhere

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        if value in self.options:
            return value
        return report(f'"{name}" must be one of: {", ".join(self.options)}.')

    def describe(self) -> str:
        return "" if self.note else f" ({'|'.join(self.options)})"


@dataclass(frozen=True)
class Flag:
    optional: bool = True

    def clean(self, value: Any, name: str, report: Report) -> bool | None:
        return value if isinstance(value, bool) else report(f'"{name}" must be true or false.')

    def describe(self) -> str:
        return " (true)"


@dataclass(frozen=True)
class LabelOf:
    """The label of one entry of the list ``field``."""

    field: str
    key: str = ""
    optional: bool = True

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        return Text().clean(value, name, report)

    def check(self, value: str, whole: dict, name: str, report: Report) -> None:
        labels = [entry.get(self.key) if self.key else entry for entry in whole.get(self.field) or [] if entry]
        if labels and value not in labels:
            report(f'"{name}" must be one of the labels: {", ".join(map(str, labels))}.')

    def describe(self) -> str:
        return " (one of the labels)"


@dataclass(frozen=True)
class Items:
    lowest: int
    highest: int
    of: Any
    optional: bool = False
    blank: bool = False  # whether an entry may be empty, as in a table

    def clean(self, value: Any, name: str, report: Report) -> list | None:
        if not isinstance(value, list):
            return report(f'"{name}" must be a list.')
        if not self.lowest <= len(value) <= self.highest:
            return report(f'"{name}" needs {self._count(" to ")} entries, not {len(value)}.')
        found = []
        for number, entry in enumerate(value, 1):
            if self.blank and (entry is None or entry == ""):
                found.append("")
            elif entry is None or entry == "":
                report(f'"{name} {number}" is empty.')
                found.append(None)
            else:
                found.append(self.of.clean(entry, f"{name} {number}", report))
        return found

    def _count(self, to: str) -> str:
        return str(self.lowest) if self.lowest == self.highest else f"{self.lowest}{to}{self.highest}"

    def describe(self) -> str:
        return f" [{self._count('-')}:{self.of.describe() or ' text'}]"


@dataclass(frozen=True)
class Fields:
    """An object. ``check`` looks at what depends on more than one field."""

    fields: dict[str, Any]
    optional: bool = False
    check: Callable[[dict, str, Report], None] | None = None

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        if not isinstance(value, dict):
            return report(f'"{name}" must be an object with the fields {", ".join(self.fields)}.')
        found, good = {}, True

        def wrong(sentence: str) -> None:
            nonlocal good
            good = False
            report(sentence)

        for key in value:
            if key not in self.fields:
                wrong(f'"{join(name, clean_text(key)[:40])}" is not a known field. Known are: {", ".join(self.fields)}.')
        for key, kind in self.fields.items():
            entry = value.get(key)
            if entry is None or (isinstance(entry, str) and not clean_text(entry)):
                if not kind.optional:
                    wrong(f'"{join(name, key)}" is missing.')
                continue
            entry = kind.clean(entry, join(name, key), wrong)
            if entry is not None:
                found[key] = entry
        if good:
            for key, kind in self.fields.items():
                if key in found and isinstance(kind, LabelOf):
                    kind.check(found[key], found, join(name, key), report)
            if self.check:
                self.check(found, name, report)
        return found

    def describe(self) -> str:
        return " {" + describe_fields(self.fields) + "}"


@dataclass(frozen=True)
class OneKind:
    """An object whose field ``kind`` says which fields it has."""

    kinds: dict[str, Fields]
    name: str
    optional: bool = False

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        kind = value.get("kind") if isinstance(value, dict) else None
        if not isinstance(kind, str) or kind not in self.kinds:
            return report(f'"{name}" needs a "kind", one of: {", ".join(self.kinds)}.')
        rest = {key: entry for key, entry in value.items() if key != "kind"}
        return {"kind": kind, **(self.kinds[kind].clean(rest, name, report) or {})}

    def describe(self) -> str:
        return f" {self.name}"


def describe_fields(fields: dict[str, Any]) -> str:
    return ", ".join(f"{key}{'?' if kind.optional else ''}{kind.describe()}" for key, kind in fields.items())
