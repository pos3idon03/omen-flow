"""Rows for a table from an Excel or CSV file of the workdir. The file may come from anybody, so its size is checked first."""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from xml.parsers import expat

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

from excel_mcp import utils
from excel_mcp.designer.fields import clean_text
from excel_mcp.designer.formulas import serial
from excel_mcp.designer.numbers import DATE, is_empty, iso_day

MAX_BYTES = 20 * 1024 * 1024
MAX_UNPACKED = 250 * 1024 * 1024
MAX_PARTS = 5000
MAX_ROWS, MAX_COLUMNS = 20_000, 60
_LONGEST_CELL = 1000
# For a file that is read as a whole. A plan may have 300,000 cells in its tables, and with formulas these are 40 MB.
_MAX_TEXTS = 64 * 1024 * 1024
_MOST = {"parts": 2_000_000, "cells": 400_000, "tables": 400_000, "others": 100_000}


class SourceError(ValueError):
    """Says what the model can do about a file."""


@dataclass(frozen=True)
class Data:
    headers: list[str]
    columns: list[list[Any]]  # numbers, texts, None; a share as 0.05 and a day as its number in Excel
    units: list[str | None]
    file: str = ""  # only when it was read just now, and not when the rows come from a workbook of ours


Loader = Callable[[str, str | None], Data]


def check_package(path: str, name: str) -> None:
    """A small .xlsx can unpack to gigabytes."""
    if os.path.getsize(path) > MAX_BYTES:
        raise SourceError(f'the file "{name}" is larger than {MAX_BYTES // 1024 ** 2} MB')
    try:
        with zipfile.ZipFile(path) as package:
            parts = package.infolist()
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise SourceError(f'"{name}" cannot be opened as an Excel file') from exc
    if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_UNPACKED:
        raise SourceError(f'"{name}" is too large when it is unpacked')


def check_loadable(path: str, name: str) -> None:
    """To read a file as a whole, with all that stands in its cells, takes some hundred times the memory of reading its rows. So
    its parts are gone through once before, and what would become an object is counted. Any part can be a sheet, whatever its
    name is."""
    counts = {"parts": 0, "cells": 0, "tables": 0, "others": 0}

    def start(tag: str, about: dict[str, str]) -> None:
        tag = tag.rpartition(" ")[2]
        counts["parts"] += 1
        if tag in ("c", "row"):
            counts["cells"] += 1
        elif tag in ("mergeCell", "table"):
            left, top, right, bottom = range_boundaries(about["ref"])
            counts["cells" if tag == "mergeCell" else "tables"] += (right - left + 1) * (bottom - top + 1)
        elif tag not in ("v", "f", "is", "si", "t", "r"):
            counts["others"] += 1
        if any(counts[key] > most for key, most in _MOST.items()):
            raise SourceError

    def refuse(*_: Any) -> None:
        raise SourceError

    texts = pictures = 0
    try:
        with zipfile.ZipFile(path) as package:
            for part in package.infolist():
                with package.open(part) as file:
                    if file.read(4) in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1"):  # no reader takes it for XML
                        pictures += part.file_size
                    else:
                        texts += part.file_size
                if texts > _MAX_TEXTS or pictures > MAX_BYTES:
                    raise SourceError
            for part in package.infolist():
                reader = expat.ParserCreate(namespace_separator=" ")
                reader.StartElementHandler, reader.StartDoctypeDeclHandler = start, refuse
                with package.open(part) as file:
                    try:
                        reader.ParseFile(file)
                    except expat.ExpatError:  # a picture, or a broken part that fails later as well
                        continue
    except SourceError:
        raise SourceError(f'"{name}" is too large to be read as a whole') from None
    except Exception as exc:  # a broken file fails in many ways
        raise SourceError(f'"{name}" cannot be opened as an Excel file') from exc


def from_workdir(name: str, sheet: str | None = None) -> Data:
    if name != os.path.basename(name) or name.startswith(".") or "\\" in name or "\x00" in name:
        raise SourceError(f'"{name}" must be only the name of a file, without a folder')
    path = utils.workdir_path(name)
    if not os.path.isfile(path) or os.path.islink(path):
        raise SourceError(f'there is no file "{name}". Use the exact name of an .xlsx or .csv file')
    kind = os.path.splitext(name)[1].lower()
    if kind not in (".xlsx", ".csv"):
        raise SourceError(f'"{name}" must be an .xlsx or .csv file')
    rows, units = _csv(path, name) if kind == ".csv" else _xlsx(path, name, sheet)
    return _data(rows, units, name)


def _data(rows: list[list[Any]], units: dict[int, str], name: str) -> Data:
    top = _header(rows)
    if top is None or top + 1 >= len(rows):
        raise SourceError(f'"{name}" has no rows under a row of column names')
    wide = [i for i, head in enumerate(rows[top]) if head is not None]
    headers = [clean_text(rows[top][i]).replace("\n", " ") for i in wide]
    columns = [[row[i] if i < len(row) else None for row in rows[top + 1:]] for i in wide]
    return Data(headers, columns, [units.get(i) for i in wide], name)


def _header(rows: list[list[Any]]) -> int | None:
    """The first row that is about as full as the fullest near the top. Above it may stand a title."""
    full = [sum(cell is not None for cell in row) for row in rows[:20]]
    return next((i for i, count in enumerate(full) if count and count >= 0.8 * max(full)), None)


def _xlsx(path: str, name: str, sheet: str | None) -> tuple[list[list[Any]], dict[int, str]]:
    check_package(path, name)
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # a broken file fails in many ways
        raise SourceError(f'"{name}" cannot be opened as an Excel file') from exc
    try:
        names = [s.title for s in book.worksheets if s.sheet_state == "visible"]
        if not names or sheet is not None and sheet not in names:
            raise SourceError(f'"{name}" has no sheet "{sheet}". It has: {", ".join(names[:20])}')
        page = book[sheet or names[0]]
        page.reset_dimensions()  # what the file says about its size may be wrong
        rows, units, empty = [], {}, 0
        for cells in page.iter_rows(max_col=MAX_COLUMNS):
            row = []
            for i, cell in enumerate(cells):
                value, unit = _native(cell.value, getattr(cell, "number_format", "") or "")
                row.append(value)
                if unit and value is not None:
                    units.setdefault(i, unit)
            empty = 0 if any(value is not None for value in row) else empty + 1
            if not empty:
                rows.append(row)
            if len(rows) > MAX_ROWS + 20:
                raise SourceError(f'"{name}" has more than {MAX_ROWS} rows')
            if empty > 1000:  # formatted down to the last row of Excel
                break
        return rows, units
    except SourceError:
        raise
    except Exception as exc:
        raise SourceError(f'"{name}" cannot be read as an Excel file') from exc
    finally:
        book.close()


def _native(value: Any, form: str) -> tuple[Any, str | None]:
    if isinstance(value, dt.datetime):
        return serial(value.date()), DATE
    if isinstance(value, dt.date):
        return serial(value), DATE
    if isinstance(value, (dt.time, dt.timedelta)):
        return str(value), None
    if isinstance(value, str):
        return clean_text(value)[:_LONGEST_CELL] or None, None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value, next((unit for unit in "%€$£" if unit in re.sub(r"\[\$-[^\]]*\]", "", form)), None)
    return value, None


def _csv(path: str, name: str) -> tuple[list[list[Any]], dict[int, str]]:
    if os.path.getsize(path) > MAX_BYTES:
        raise SourceError(f'the file "{name}" is larger than {MAX_BYTES // 1024 ** 2} MB')
    with open(path, "rb") as file:
        blob = file.read()
    words = _decoded(blob)
    first = words.lstrip().partition("\n")[0]
    sign = max(",;\t|", key=first.count)
    rows = []
    try:
        for row in csv.reader(io.StringIO(words, newline=""), delimiter=sign):
            if any(cell.strip() for cell in row):
                rows.append([clean_text(cell)[:_LONGEST_CELL] or None for cell in row[:MAX_COLUMNS]])
            if len(rows) > MAX_ROWS + 20:
                raise SourceError(f'"{name}" has more than {MAX_ROWS} rows')
    except csv.Error as exc:
        raise SourceError(f'"{name}" cannot be read as a CSV file') from exc
    top, units = _header(rows), {}
    if top is not None:
        body = rows[top + 1:]
        for i in range(len(rows[top])):
            values, unit = numbers_in([row[i] if i < len(row) else None for row in body])
            if unit:
                units[i] = unit
            for row, value in zip(body, values):
                if i < len(row):
                    row[i] = value
    return rows, units


def _decoded(blob: bytes) -> str:
    if blob[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return blob.decode("utf-16", "replace")
    try:
        return blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Old Greek files: most letters above 127 are Greek ones there
        return blob.decode("cp1253" if sum(byte > 0xC0 for byte in blob) > 8 else "cp1252", "replace")


_POINT = re.compile(r"[-+−]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?")
_COMMA = re.compile(r"[-+−]?(\d+|\d{1,3}([.  ]\d{3})+)(,\d+)?")
_DAY = re.compile(r"(\d\d?)[/.-](\d\d?)[/.-](\d{4})")


def numbers_in(values: list[str | None]) -> tuple[list[Any], str | None]:
    """A column of texts as numbers or days, when all of them are. 00123 stays a text: it is a code. The marks for
    no value stay beside them."""
    empty = [is_empty(value) for value in values]
    given = [value for value, none in zip(values, empty) if not none]
    if not given:
        return values, None
    days = [iso_day(value) for value in given]
    if None not in days:
        return [value if none else iso_day(value) for value, none in zip(values, empty)], DATE
    parts = [_DAY.fullmatch(value) for value in given]
    if all(parts):
        month_first = any(int(part[2]) > 12 for part in parts)
        order = (3, 1, 2) if month_first else (3, 2, 1)
        days = [iso_day("{}-{}-{}".format(*(part[i] for i in order))) for part in parts]
        if None not in days:
            found = iter(days)
            return [value if none else next(found) for value, none in zip(values, empty)], DATE
        return values, None
    unit = next((unit for unit in "%€$£" if all(unit in value for value in given)), None)
    bare = [(value.replace(unit, "") if unit else value).strip() for value in given]
    if any(re.fullmatch(r"[-+]?0\d+", value) or len(re.sub(r"\D", "", value)) > 15 for value in bare):
        return values, None
    for pattern, point, thousands in ((_POINT, ".", ","), (_COMMA, ",", ".  ")):
        if all(pattern.fullmatch(value) for value in bare):
            break
    else:
        return values, None
    found = []
    for value in bare:
        for sign in thousands:
            value = value.replace(sign, "")
        number = float(value.replace(point, ".").replace("−", "-"))
        number = round(number / 100, 12) if unit == "%" else number
        found.append(int(number) if number.is_integer() else number)
    rest = iter(found)
    return [value if none else next(rest) for value, none in zip(values, empty)], unit
