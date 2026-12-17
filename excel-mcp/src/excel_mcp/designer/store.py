"""The plan inside the .xlsx, so that a later request can go on from it, and what somebody typed into the file since.

The plan lies in a custom XML part, which Excel keeps. Beside it lie marks of what the cells held. People type into
workbooks, so typed data is taken over: the cells of inputs, and the cells and rows of tables. Any other change (a formula, a title, a
sheet, a cell beside the tables) is somebody's own work that a new drawing would lose, so then we refuse.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import zipfile
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string, range_boundaries
from xlsxwriter.utility import xl_rowcol_to_cell

from excel_mcp.designer.content import Kept
from excel_mcp.designer.numbers import DATE
from excel_mcp.designer.page import Page, content
from excel_mcp.designer.source import MAX_ROWS, Data, SourceError, _native, check_package

_SPACE = "urn:excel-mcp:plan:1"
_PART, _RELATION = "customXml/item1.xml", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
_LARGEST = 8_000_000


@dataclass(frozen=True)
class Stored:
    plan: dict[str, Any]
    logo: dict[str, str]  # name and hash
    sheets: list[dict[str, Any]]


@dataclass
class Typed:
    """What somebody did since the file was made."""

    others: list[str] = field(default_factory=list)  # changes that would get lost
    inputs: dict[str, Any] = field(default_factory=dict)
    tables: dict[str, Kept] = field(default_factory=dict)


def marks(pages: list[Page]) -> list[dict[str, Any]]:
    return [{"name": page.name, "cells": page.cells, "inputs": page.inputs, "tables": page.tables, "drawings": page.drawings}
            for page in pages]


def put(made: str, path: str, plan: dict[str, Any], logo: dict[str, str], sheets: list[dict[str, Any]]) -> None:
    """Copies the finished file and adds the plan to it."""
    words = json.dumps({"plan": plan, "logo": logo, "sheets": sheets}, ensure_ascii=False)
    relation = f'<Relationship Id="rIdPlan" Type="{_RELATION}" Target="../{_PART}"/></Relationships>'
    with zipfile.ZipFile(made) as old, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as new:
        for part in old.infolist():
            blob = old.read(part)
            if part.filename == "xl/_rels/workbook.xml.rels":
                blob = blob.replace(b"</Relationships>", relation.encode())
            new.writestr(part.filename, blob)
        new.writestr(_PART, f'<?xml version="1.0" encoding="UTF-8"?>\n<plan xmlns="{_SPACE}">{escape(words)}</plan>')


def get(path: str, name: str) -> Stored | None:
    """None when the file holds no plan of ours."""
    check_package(path, name)
    with zipfile.ZipFile(path) as package:
        for part in package.infolist():
            if not part.filename.startswith("customXml/item") or part.file_size > _LARGEST:
                continue
            blob = package.read(part)
            if _SPACE.encode() not in blob or b"<!DOCTYPE" in blob or b"<!ENTITY" in blob:
                continue
            try:
                root = ElementTree.fromstring(blob)
                stored = Stored(**json.loads(root.text))
                if root.tag == f"{{{_SPACE}}}plan" and isinstance(stored.plan["sheets"], list) and isinstance(stored.logo, dict) \
                        and isinstance(stored.sheets, list) and len(stored.sheets) == len(stored.plan["sheets"]):
                    return stored
            except (ElementTree.ParseError, ValueError, TypeError, KeyError, RecursionError):
                continue
    return None


def picture(path: str, wanted: str) -> bytes | None:
    with zipfile.ZipFile(path) as package:
        for part in package.infolist():
            if part.filename.startswith("xl/media/") and hashlib.sha1(blob := package.read(part)).hexdigest() == wanted:
                return blob
    return None


def typed_since(path: str, stored: Stored) -> Typed:
    found = Typed()
    try:
        book = load_workbook(path)
    except Exception as exc:  # a broken file fails in many ways
        raise SourceError("the file cannot be opened as an Excel file") from exc
    if book.sheetnames != [sheet["name"] for sheet in stored.sheets]:
        found.others.append("the sheets or their order")
        return found
    for sheet in stored.sheets:
        _compare(book[sheet["name"]], sheet, found)
    return found


def _compare(page: Any, sheet: dict[str, Any], found: Typed) -> None:
    wrong: list[str] = []
    places: dict[tuple[int, int], Any] = {}  # row and column, both from 0: (table, number of the column)
    moved = 0
    shifts: list[tuple[int, int]] = []  # below this row everything stands so many rows lower
    ends: set[int] = set()
    for table in sorted(sheet["tables"], key=lambda table: table["row"]):
        real = page.tables.get(table["name"])
        row = table["row"] + (0 if any(table["row"] <= end for end in ends) else moved)
        left, top, right, bottom = range_boundaries(real.ref) if real else (0, 0, 0, 0)
        if (top - 1, left - 1, right - left + 1) != (row, table["col"], len(table["formulas"])) or bool(real.totalsRowCount) != bool(
                table["total"]):
            found.others.append(f'the table {table["name"]} on the sheet "{sheet["name"]}"')
            return
        count = bottom - top - bool(table["total"])
        if not 1 <= count <= MAX_ROWS:
            found.others.append(f'the rows of the table {table["name"]}')
            return
        if count != table["count"]:
            shifts.append((table["row"] + table["count"], count - table["count"]))
            moved += count - table["count"]
            ends.add(table["row"] + table["count"])
        places |= {(row + 1 + r, table["col"] + c): (table, c) for r in range(count) for c in range(len(table["formulas"]))}
        _rows(page, table, row, count, sheet, found, wrong)

    def now(cell: str) -> str:
        letters, number = coordinate_from_string(cell)
        row = number - 1 + sum(by for after, by in shifts if number - 1 > after)
        return xl_rowcol_to_cell(row, column_index_from_string(letters) - 1)

    expected = {now(cell): mark for cell, mark in sheet["cells"].items()}
    inputs = {now(cell): name for cell, name in sheet["inputs"].items()}
    for (row, col), cell in list(page._cells.items()):
        value = _plain(cell)
        place = cell.coordinate
        if place in inputs:
            found.inputs[inputs[place]] = value
            if cell.data_type == "f":
                wrong.append(place)
        elif (row - 1, col - 1) in places and place not in expected:
            continue
        elif value is not None and expected.pop(place, None) != content(value) or value is None and place in expected:
            wrong.append(place)
    wrong += [cell for cell in expected if cell not in inputs and page[cell].value is None and cell not in wrong]
    if wrong:
        more = f" and {len(wrong) - 5} more" if len(wrong) > 5 else ""
        found.others.append(f'{", ".join(sorted(set(wrong))[:5])}{more} on the sheet "{sheet["name"]}"')
    if len(page._charts) + len(page._images) != sheet["drawings"]:
        found.others.append(f'the charts or pictures on the sheet "{sheet["name"]}"')


def _rows(page: Any, table: dict, row: int, count: int, sheet: dict, found: Typed, wrong: list[str]) -> None:
    columns, units = [], []
    for at, formula in enumerate(table["formulas"]):
        values, unit = [], None
        for r in range(count):
            cell = page.cell(row + 2 + r, table["col"] + at + 1)
            if formula:
                if r < table["count"] and content(_plain(cell)) != formula:
                    wrong.append(cell.coordinate)
                continue
            if cell.data_type == "f" and xl_rowcol_to_cell(row + 1 + r, table["col"] + at) not in sheet["cells"]:
                wrong.append(cell.coordinate)
            value, hint = _native(_plain(cell), cell.number_format or "")
            values.append(value)
            unit = unit or (DATE if isinstance(cell.value, (dt.datetime, dt.date)) else hint if value is not None else None)
        if not formula:
            columns.append(values)
            units.append(unit)
    found.tables[table["name"]] = Kept(Data([], columns, units))


def _plain(cell: Any) -> Any:
    value = cell.value
    if isinstance(value, (dt.datetime, dt.date)):
        return _native(value, "")[0]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"={getattr(value, 'text', type(value).__name__)}"  # a formula over some cells
