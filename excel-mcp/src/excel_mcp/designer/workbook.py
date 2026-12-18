"""Makes, reads and changes a designed workbook. Every answer is a text for the model, or the two of ``told``."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import xlsxwriter

from excel_mcp.designer import store
from excel_mcp.designer.blocks import BLOCKS, LONG, Kit, text_of
from excel_mcp.designer.canvas import Canvas
from excel_mcp.designer.content import Kept, Place, build, excel_name
from excel_mcp.designer.fields import Fields, Number, Report, Text, clean_text, describe_fields
from excel_mcp.designer.illustrations import illustrate
from excel_mcp.designer.layout import Part, Row, columns, heights, split
from excel_mcp.designer.numbers import is_empty, iso_day, planned
from excel_mcp.designer.page import Area, Page, Pen, tall, width
from excel_mcp.designer.pictures import Picture, PictureError, check
from excel_mcp.designer.pictures import from_workdir as picture_from_workdir
from excel_mcp.designer.plan import MAX_IN_ROW, MAX_ROWS, MAX_SHEETS, SHEET, check_plan
from excel_mcp.designer.source import Data, SourceError, check_loadable
from excel_mcp.designer.source import from_workdir as rows_from_workdir
from excel_mcp.designer.theme import WHITE, Theme, is_dark, set_illustration
from excel_mcp.designer.told import _cut, tell
from excel_mcp.designer.words import PAGE, say
from excel_mcp.utils import sanitize_filename, workdir_path

_MOST_PROBLEMS = 40
_MOST_PLACES, _MOST_LOST = 2500, 12  # characters that tell where blocks stand, and sentences about what is gone
_MARGIN = 26
_OTHER_TOOLS = "Use the other tools of this service for this file, beginning with summarize_structure_for_agent."


class WorkbookError(ValueError):
    """A sentence for the model."""


def design_workbook(filename: str, title: str, language: str, sheets: list[Any], theme: dict | None = None) -> list[str]:
    try:
        name = _name(filename)
        _keep_work(name)
        return _make(name, {"title": title, "language": language, "theme": theme, "sheets": sheets}, _Files())
    except WorkbookError as exc:
        return [f"The workbook was not made. Correct this and call design_workbook again with the whole plan:\n{exc}"]  # the backend knows these words


def read_workbook_plan(filename: str) -> str:
    try:
        _, _, since, plan, said = _read(_name(filename))
    except WorkbookError as exc:
        return str(exc)
    told = {**{key: plan.get(key) for key in ("title", "language", "theme")},
            "sheets": {str(number): _without_rows(sheet) for number, sheet in enumerate(plan["sheets"], 1)}}
    answer = json.dumps(told, ensure_ascii=False)
    if said:
        answer += f"\nSomebody typed into the file since; the plan above has it already: {said}"
    if since.others:
        answer += f"\n{_refused(since)} {_OTHER_TOOLS}"
    return answer


def revise_workbook(filename: str, changes: list[Any]) -> list[str]:
    numbers = "as they were before this call"
    try:
        name = _name(filename)
        path, stored, since, plan, said = _read(name)
        if since.others:
            raise WorkbookError(f"{_refused(since)} {_OTHER_TOOLS}")
        files = _Files(path, stored)
        plan, touched, gone = _changed(plan, changes, files)
        numbers = "as they would be after the changes"
        answer, *rest = _make(name, plan, files, touched, gone)
        return [answer + (f"\nKept what somebody typed into the file: {said}" if said else ""), *rest]
    except WorkbookError as exc:
        return [f"Nothing was changed. Sheets and rows are numbered {numbers}.\n{exc}"]  # the backend knows these words


def _read(name: str) -> tuple[str, store.Stored, store.Typed, dict[str, Any], str]:
    """The file, what somebody changed in it, and the plan with what they typed."""
    path, stored = _open(name)
    try:
        since = store.typed_since(path, stored)
        return path, stored, since, *_taken_over(stored, since)
    except (SourceError, LookupError, TypeError, ValueError, AttributeError) as exc:  # a plan may come from anybody
        raise WorkbookError(f'"{name}" cannot be read again as a workbook of design_workbook. {_OTHER_TOOLS}') from exc


def _refused(since: store.Typed) -> str:
    return (f"Somebody changed {'; '.join(since.others[:4])} by hand since the workbook was made, and drawing it again would lose "
            "that, so revise_workbook refuses this file.")


# -- the file -------------------------------------------------------------------------------------------------------


def _name(filename: str) -> str:
    try:
        return sanitize_filename(filename)
    except (ValueError, AttributeError) as exc:
        raise WorkbookError(f"{exc}.") from exc


def _open(name: str) -> tuple[str, store.Stored]:
    path = workdir_path(name)
    if not os.path.isfile(path) or os.path.islink(path):
        raise WorkbookError(f'There is no file "{name}".')
    try:
        stored = store.get(path, name)
        if stored:
            check_loadable(path, name)
    except SourceError as exc:
        raise WorkbookError(f"{exc}.") from exc
    if not stored:
        raise WorkbookError(f'"{name}" holds no plan: design_workbook did not make it, or another program saved it without the '
                            f"plan. {_OTHER_TOOLS}")
    return path, stored


def _keep_work(name: str) -> None:
    """A new workbook only takes the place of one that we made, and that nobody touched."""
    if not os.path.exists(workdir_path(name)):
        return
    try:
        _, _, since, _, said = _read(name)
        if not since.others and not said:
            return
    except WorkbookError:
        pass
    raise WorkbookError(f'There is already a "{name}" that holds the work of somebody else. A new workbook with this name would lose '
                        "it. Use another filename, or revise_workbook.")


@dataclass
class _Files:
    """Where rows and the logo come from. A plan that lay in a file never opens another file of the workdir: its rows and
    its logo are taken from the file itself. Only what the model gives now may name a file."""

    path: str | None = None
    stored: store.Stored | None = None
    new_logo: bool = False
    kept: dict[str, Kept] = field(default_factory=dict)  # by the name of the file they once came from

    def rows(self, name: str, sheet: str | None) -> Data:
        try:
            return rows_from_workdir(name, sheet)
        except SourceError:
            for known, kept in self.kept.items():  # in another conversation the name has a tag in front
                if name.endswith(known):
                    return kept.data
            raise

    def logo(self, name: str) -> bytes:
        marks = self.stored.logo if self.stored else {}
        if not self.stored or self.new_logo:
            try:
                return picture_from_workdir(name)
            except PictureError:
                if not marks:
                    raise
        wanted = next((mark for known, mark in marks.items() if name.endswith(known)), None)
        blob = store.picture(self.path, wanted) if wanted else None
        if blob is None:
            raise PictureError(f'the picture "{name}" is no longer in the file. Give the theme again with a picture.')
        return blob


def _make(name: str, plan: dict[str, Any], files: _Files, touched: set[int] | None = None, gone: list[str] | None = None) -> list[str]:
    """``touched``: the sheets whose blocks the answer tells, None for all. ``gone``: what a change took out."""
    unfinished = [workdir_path(f".{uuid.uuid4().hex}.part") for _ in range(2)]
    try:
        try:
            plan, pages, logo, (told, *rest) = _draw(plan, files, unfinished[0])
        except RecursionError:
            raise WorkbookError("Workbook: a formula has too many steps inside each other, or the formulas need each other in too long a chain. "
                                "Write the results in the order in which they are worked out, or use the rows of a table.") from None
        plan = {**plan, "sheets": [_without_rows(sheet) for sheet in plan["sheets"]]}
        store.put(unfinished[0], unfinished[1], plan, logo, store.marks(pages))
        os.replace(unfinished[1], workdir_path(name))
    finally:
        for path in unfinished:
            if os.path.exists(path):
                os.unlink(path)
    lines, room, left = [], _MOST_PLACES, False
    for number, sheet in enumerate(plan["sheets"], 1):
        blocks = f": {_places(sheet['rows'])}" if touched is None or number in touched else ""
        left |= len(blocks) > room
        blocks = blocks if len(blocks) <= room else ""
        room -= len(blocks)
        lines.append(f"{number}. {sheet['name']}{blocks}")
    gone = gone or []
    lines += ["The places of the other blocks are in read_workbook_plan."] * left + gone[:_MOST_LOST]
    lines += [f"... and {len(gone) - _MOST_LOST} more are gone."] if len(gone) > _MOST_LOST else []
    return [f'"{name}" is ready, with {len(plan["sheets"])} sheets:\n{"\n".join(lines)}\n{told}Give the user a download link for this file.', *rest]


def _places(rows: list[list[Any]]) -> str:
    """Each block with the numbers that a change needs, such as: row 1 figures; row 2 place 1 chart "Sales", place 2 text"""
    return "; ".join(f"row {r} " + ", ".join(f"place {i} {_called(block)}" if len(row) > 1 else _called(block) for i, block in enumerate(row, 1))
                     for r, row in enumerate(rows, 1))


def _called(block: Any) -> str:
    """A block in a few words. It may come from a plan that anybody wrote, so its title gets no line of its own."""
    if not isinstance(block, dict):
        return "block"
    name = _cut(clean_text(block.get("title") or block.get("name") or ""), 40)
    return _cut(clean_text(block.get("kind"))) + (f' "{name}"' if name else "")


def _without_rows(sheet: dict[str, Any]) -> dict[str, Any]:
    """Rows from a file stay in the cells and out of the plan."""
    return {**sheet, "rows": [[{key: value for key, value in block.items() if not isinstance(value, Kept)} if isinstance(
        block, dict) else block for block in row] for row in sheet["rows"]]}


# -- drawing --------------------------------------------------------------------------------------------------------


@dataclass
class _Sheet:
    plan: dict[str, Any]  # with live texts
    page: Page
    rows: list[Row]
    widths: list[int] = field(default_factory=list)
    heights: list[int] = field(default_factory=list)
    areas: list[tuple[Part, Area, int]] = field(default_factory=list)  # and the row of its title
    band: int = 0  # so many rows open the sheet
    header: int | None = None  # the row of the column names of a long table


def _draw(plan: dict[str, Any], files: _Files, path: str) -> tuple[dict[str, Any], list[Page], dict[str, str], list[str]]:
    """Writes the file. All problems come together: of the fields, of the formulas, and of what does not fit."""
    plan, problems, missing, renamed = check_plan(plan)
    theme, language = Theme.of(plan["theme"]), plan["language"]

    def reporter(number: int) -> Report:
        def report(sentence: str) -> None:
            if sentence not in problems.setdefault(number, []):
                problems[number].append(sentence)
        return report

    logo = _logo(theme, files, reporter(0))
    places = [Place(block, f"rows {r} {i}", reporter(number), files.rows)
              for number, sheet in enumerate(plan["sheets"], 1) for r, row in enumerate(sheet["rows"], 1)
              for i, block in enumerate(row, 1) if block]
    content = build(language, places, missing)
    book = xlsxwriter.Workbook(path, {
        "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False,
        "default_format_properties": {"font_name": theme.font, "font_size": 10}})
    pen, drawn = Pen(book, theme), []
    for number, sheet in enumerate(plan["sheets"], 1):
        rows, heads = [], {key: Kit(content, pen, language, key, reporter(number)).words(sheet.get(key)) for key in ("title", "subtitle", "source")}
        for r, row in enumerate(sheet["rows"], 1):
            parts = []
            for i, block in enumerate(row, 1):
                kit = Kit(content, pen, language, f"rows {r} {i}", reporter(number))
                part = BLOCKS[block["kind"]].make(kit, block) if block else None
                table = content.tables.get(id(block))
                if table and table.count > LONG and r < len(sheet["rows"]):
                    kit.about()(f"a table with more than {LONG} rows ({table.count}) must stand in the last row of its sheet, or on a "
                                "sheet of its own.")
                if part:
                    part.title, part.note, part.width = kit.words(block.get("title"), "title"), kit.words(block.get("note"), "note"), block.get("width", 1)
                    parts.append(part)
            rows.append(parts)
        drawn.append(({**sheet, **heads}, rows))
    # The backend knows how these lines begin.
    said = [f"{f'Sheet {number} ({plan['sheets'][number - 1].get('name', '')})' if number else 'Workbook'}: {sentence}"
            for number in sorted(problems) for sentence in problems[number]]
    if said:
        more = [f"... and {len(said) - _MOST_PROBLEMS} more."] if len(said) > _MOST_PROBLEMS else []
        raise WorkbookError("\n".join(said[:_MOST_PROBLEMS] + more))

    if renamed:
        told = [f'"{_cut(old)}" is now {new}' for old, new in renamed.items()]
        content.book.remarks.insert(0, f"A name is one word, so these were changed: {'; '.join(told[:20])}.")

    tabs = [theme.main, theme.dark, theme.soft, theme.night, theme.mute]
    sheets = []
    for number, (sheet, rows) in enumerate(drawn):
        page = Page(pen, book.add_worksheet(sheet["name"]), sheet["name"])
        page.sheet.set_tab_color(f"#{tabs[number % len(tabs)]}")
        sheets.append(_arrange(_Sheet(sheet, page, split(rows)), number == 0 and bool(logo or theme.logo_text or sheet.get("illustration"))))
    for sheet in sheets:
        _write(sheet, theme, language, logo)
    book.set_properties({"title": plan["title"], "author": theme.contact, "created": dt.datetime.now(dt.UTC).replace(tzinfo=None)})
    book.set_calc_mode("auto")
    book.close()
    logos = {theme.image_path: hashlib.sha1(logo.blob).hexdigest()} if logo else {}
    return plan, [sheet.page for sheet in sheets], logos, tell(content, language)


def _logo(theme: Theme, files: _Files, report: Report) -> Picture | None:
    if not theme.image_path:
        return None
    try:
        return check(files.logo(theme.image_path), theme.image_path)
    except PictureError as exc:
        report(str(exc))
        return None


_HERO, _BAND = [16, 36, 14, 50, 30, 18], [12, 40, 12]


def _arrange(sheet: _Sheet, hero: bool) -> _Sheet:
    """Gives every block its place, before anything is written: formulas need the places of all sheets."""
    sheet.widths = columns(sheet.rows)
    subtitle = bool(sheet.plan.get("subtitle"))
    tops = list(_HERO) if hero else [12, 40, 28] if subtitle else list(_BAND)
    if subtitle:
        at = 4 if hero else 2
        tops[at] = max(tops[at], _height(sheet.plan["subtitle"], 12 if hero else 10, sum(sheet.widths) * (0.55 if hero else 1),
                                         sheet.page.pen.theme) + 10)
    sheet.heights = [*tops, 20]
    sheet.band = len(tops)
    for number, row in enumerate(sheet.rows):
        titled, noted = any(part.title for part in row.parts), any(part.note for part in row.parts)
        spans = [sum(sheet.widths[s[0][0]:s[-1][1] + 1]) for s in row.spans]
        kit = sheet.page.pen.theme
        if titled:
            sheet.heights.append(max(_height(p.title, 13, w, kit, True) for p, w in zip(row.parts, spans)) + 8)
        if noted:
            sheet.heights.append(max(_height(p.note, 9, w, kit) for p, w in zip(row.parts, spans)) + 8)
        lines, measured = heights(row, sheet.widths)
        first, title = len(sheet.heights), len(sheet.heights) - titled - noted
        for part, place, own in zip(row.parts, row.spans, measured):
            area = Area(sheet.page, first, [(a + 1, b + 1) for a, b in place], own, lines)
            if part.place:
                part.place(area)
            sheet.areas.append((part, area, title))
            if part.columns and len(lines) > 25 and number == len(sheet.rows) - 1:
                sheet.header = first
        sheet.heights += [*lines, 24]
    if sheet.plan.get("source"):
        sheet.heights[-1:] = [14, 20]
    sheet.page.last = len(sheet.widths)
    return sheet


def _height(words: Any, size: float, pixels: float, theme: Theme, bold: bool = False) -> int:
    return tall(text_of(words), size, pixels - 6, theme.font, bold) if words else 0


def _write(sheet: _Sheet, theme: Theme, language: str, logo: Picture | None) -> None:
    page, ws = sheet.page, sheet.page.sheet
    ws.hide_gridlines(2)
    ws.set_default_row(12.75)  # not ours, else the file leaves out the height of a row like it, and a program takes one of its own
    for at, pixels in enumerate([_MARGIN, *sheet.widths, _MARGIN]):
        ws.set_column_pixels(at, at, pixels)
    top = sheet.band
    _band(sheet, theme, logo, top)
    for at, pixels in enumerate(sheet.heights[top:], top):
        page.height(at, pixels)
    for part, area, title in sheet.areas:
        color = theme.readable(theme.dark, WHITE)
        if part.title:
            page.put(title, area.col, area.last, part.title, font_size=13, bold=theme.heavy, font_color=color, text_wrap=True,
                     font_name=theme.title_font or theme.font)
        if part.note:
            page.put(area.row - 1, area.col, area.last, part.note, font_size=9, font_color=theme.readable(theme.mute, WHITE),
                     text_wrap=True, valign="top")
        part.draw(area)
    end = len(sheet.heights) - 1
    if words := sheet.plan.get("source"):
        page.put(end, 1, page.last, words, font_size=8, font_color=theme.readable(theme.mute, WHITE), text_wrap=True, valign="top")
        page.height(end, _height(words, 8, sum(sheet.widths), theme) + 8)
    else:  # LibreOffice fits a page without its last empty rows, and then cuts off a text that goes over them
        ws.write_blank(end, 1, None, page.pen.format(bottom=1, bottom_color=WHITE))
    _print(sheet, theme, language, end)


def _band(sheet: _Sheet, theme: Theme, logo: Picture | None, count: int) -> None:
    """The opening: the title on its ground, on the first sheet with the logo and an illustration."""
    page, plan, on, hero = sheet.page, sheet.plan, theme.stage, count == len(_HERO)
    for row in range(count):
        page.height(row, sheet.heights[row], on if on != WHITE else None)
    ink, faint = theme.readable(theme.ink(on), on, large=True), theme.readable(theme.faint(on), on)
    title, subtitle = (3, 4) if hero else (1, 2)
    whole, high = sum(sheet.widths), sum(sheet.heights[:count])
    name = plan.get("illustration") if hero else None
    inches = {"city": 3.55, "none": 3.1}.get(name, 4.4)  # that fill the height
    picture = round(min(whole * 0.42, high * (6.7 / inches if name == "city" else 2.4))) if name else 0
    last, room = 1, sheet.widths[0]
    while last < page.last and room + sheet.widths[last] <= whole - picture + 4:
        room += sheet.widths[last]
        last += 1
    size = next((s for s in range(26 if hero else 18, 11, -1)
                 if width(text_of(plan["title"]), s, theme.title_font or theme.font, theme.heavy) <= room * 0.95), 12)
    ground = {"bg_color": on} if on != WHITE else {}
    page.put(title, 1, last, plan["title"], font_size=size, bold=theme.heavy, font_color=ink, font_name=theme.title_font or theme.font,
             **ground)
    if plan.get("subtitle"):
        page.put(subtitle, 1, last, plan["subtitle"], font_size=12 if hero else 10, font_color=faint, text_wrap=True, valign="top"
                 if hero else "vcenter", **ground)
    if on == WHITE:
        for col in range(1, page.last + 1):
            page.sheet.write_blank(count - 1, col, None, page.pen.format(bottom=2, bottom_color=theme.dark)) if count - 1 != subtitle \
                else None
    if hero and logo:
        scale = min(sheet.heights[1] / logo.height, 180 / logo.width)
        w, h = logo.width * scale, logo.height * scale
        page.picture(1, 1, logo.blob, w, h, (logo.width, logo.height), 2, (sheet.heights[1] - h) / 2, "Logo")
    elif hero and theme.logo_text:
        end = next((i for i in range(1, page.last + 1) if sum(sheet.widths[:i]) >= 150), 1)
        page.put(1, 1, end, theme.logo_text, font_size=8, font_color=faint, align="center", border=3,
                 border_color=theme.soft if is_dark(on) else theme.mute, **ground)
    if picture:
        tall = high if theme.stage != WHITE else high - 6
        canvas = Canvas(theme, picture * 3, (tall - 10) * 3, inches)
        illustrate(canvas, name, canvas.left, 4.3 if name == "city" else inches * 0.97, on if on != WHITE else theme.pale)
        x, col = _MARGIN + whole - picture, 0
        for at, pixels in enumerate([_MARGIN, *sheet.widths]):
            if x < pixels:
                col = at
                break
            x -= pixels
        page.picture(0, col, canvas.png(), picture, tall - 10, canvas.size, x, 8)


def _print(sheet: _Sheet, theme: Theme, language: str, end: int) -> None:
    """On A4, as wide as the paper. A sheet that stays readable on one page gets one."""
    ws, page = sheet.page.sheet, sheet.page
    wide, high = sum(sheet.widths) + 2 * _MARGIN, sum(sheet.heights)
    ws.set_paper(9)
    ws.print_area(0, 0, end, page.last + 1)
    scales = {flat: min(1, (1045 if flat else 715) / wide, (665 if flat else 990) / high) for flat in (True, False)}
    flat = scales[True] >= scales[False] * 0.97
    whole = max(scales.values()) >= 0.5
    if not whole:
        flat = wide > 1150
    ws.set_landscape() if flat else ws.set_portrait()
    ws.fit_to_pages(1, 1 if whole else 0)
    ws.set_margins(left=0.4, right=0.4, top=0.4, bottom=0.65)
    ws.center_horizontally()
    look = f'&"{theme.font},Regular"&8&K{theme.readable(theme.mute, WHITE)}'

    def plain(words: str) -> str:
        return words.replace("&", "&&")
    left = f"&L{look}{plain(theme.contact)}" if theme.contact else ""
    ws.set_footer(f"{left}&C{look}&A&R{look}{say(language, PAGE, '&P', '&N')}", {"margin": 0.3})
    if sheet.header is not None:
        if not whole:
            ws.repeat_rows(sheet.header)
        if sum(sheet.heights[:sheet.header + 1]) <= 360:
            ws.freeze_panes(sheet.header + 1, 0)
    ws.set_selection(0, 0, 0, 0)


# -- changes --------------------------------------------------------------------------------------------------------


def _taken_over(stored: store.Stored, since: store.Typed) -> tuple[dict[str, Any], str]:
    """The plan with what somebody typed into the cells, and a sentence about that."""
    said: list[str] = []
    plan = json.loads(json.dumps(stored.plan))
    for block in (block for sheet in plan["sheets"] for row in sheet["rows"] for block in row if isinstance(block, dict)):
        if block.get("kind") == "inputs":
            for item in block["items"]:
                if item["name"] in since.inputs:
                    unit = item.get("unit") or ("date" if iso_day(item["value"]) else None)
                    value = planned(since.inputs[item["name"]], unit)
                    if not _same(value, item["value"]):
                        said.append(_cut(f'{item["label"]}: {item["value"]} -> {value}', 120))
                        if value is None or value == "":
                            value = 0 if isinstance(item["value"], (int, float)) else item["value"]
                        item["value"] = value
        elif block.get("kind") == "table" and "group_by" not in block:
            _typed_rows(block, since, said)
    return plan, "; ".join(said[:12]) + (f" and {len(said) - 12} more" if len(said) > 12 else "") + ("." if said else "")


def _typed_rows(block: dict, since: store.Typed, said: list[str]) -> None:
    kept = since.tables.get(excel_name(block["name"]))
    if not kept:
        return
    plain = [spec for spec in block["columns"] if "formula" not in spec]
    data = Data([spec["name"] for spec in plain], kept.data.columns, kept.data.units)
    if "rows" not in block:
        block["rows"] = Kept(data)
        return
    units = [spec.get("unit") or (unit if unit == "date" else None) for spec, unit in zip(plain, data.units)]
    rows = [[planned(column[at], unit) for column, unit in zip(data.columns, units)] for at in range(len(data.columns[0]))]
    if len(rows) > 300:  # more than a plan may hold
        block["rows"] = Kept(data)
        said.append(f'{block["name"]}: now {len(rows)} rows')
        return
    plain_at = [at for at, spec in enumerate(block["columns"]) if "formula" not in spec]
    old = [[row[at] for at in plain_at] if len(row) == len(block["columns"]) else row for row in block["rows"]]
    changed = sum(not _same(new, was) for one, two in zip(rows, old) for new, was in zip(one, two))
    if changed or len(rows) != len(old):
        said.append(f"{block['name']}: {changed} cells" + (f", {len(rows)} rows instead of {len(old)}" if len(rows) != len(old) else ""))
        block["rows"] = rows


def _same(new: Any, old: Any) -> bool:
    if is_empty(new) and is_empty(old):
        return True
    if isinstance(new, (int, float)) and isinstance(old, (int, float)):
        return abs(new - old) <= 1e-9 * max(1, abs(new))
    return str(new) == str(old) or iso_day(old) is not None and iso_day(old) == iso_day(new)


class _Whole:
    """A part of the plan, which is checked when the workbook is drawn."""

    def __init__(self, what: str, optional: bool = False):
        self.what, self.optional = what, optional

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        return value if isinstance(value, dict) else report(f'"{name}" must be {self.what}.')

    def describe(self) -> str:
        return f" ({self.what})"


_SHEET, _BLOCK = _Whole("a whole sheet as in design_workbook"), _Whole("a whole block as in design_workbook")
_NUMBER, _ROW, _PLACE = (Number(lowest=1, highest=most) for most in (MAX_SHEETS, MAX_ROWS, MAX_IN_ROW))
ACTIONS = {
    "replace": Fields({"number": _NUMBER, "sheet": _SHEET}),
    "insert": Fields({"after": Number(lowest=0, highest=MAX_SHEETS), "sheet": _SHEET}),
    "delete": Fields({"number": _NUMBER}),
    "move": Fields({"number": _NUMBER, "to": _NUMBER}),
    "replace_block": Fields({"number": _NUMBER, "row": _ROW, "place": _PLACE, "block": _BLOCK}),
    "insert_block": Fields({"number": _NUMBER, "after_row": Number(lowest=0, highest=MAX_ROWS), "block": _BLOCK}),
    "delete_block": Fields({"number": _NUMBER, "row": _ROW, "place": _PLACE}),
    "set": Fields({
        "number": Number(optional=True, lowest=1, highest=MAX_SHEETS), "title": Text(120, optional=True),
        "theme": _Whole("an object with only what changes; null takes one out", optional=True),
        **{key: _optional for key, _optional in SHEET.items() if key in ("subtitle", "source", "illustration")},
        "name": Text(31, optional=True)}),
}


def describe_changes() -> str:
    return "\n".join(f'- {{"action": "{name}", {describe_fields(fields.fields)}}}' for name, fields in ACTIONS.items())


_ALL = "all"  # a change of a whole sheet


@dataclass
class _Entry:
    sheet: Any
    rows: dict[tuple[int, int, int], list[Any]]  # sorted by the old number, before or after it, the order of the changes
    at: tuple[int, int, int]


def _changed(plan: dict[str, Any], changes: list[Any], files: _Files) -> tuple[dict[str, Any], set[int], list[str]]:
    """The new plan, the new numbers of the sheets that were touched, and what is no longer there."""
    old, problems = plan["sheets"], []
    gone: list[str] = []
    lost = []  # tables that a plan of ours always has the rows of. No plan that lies in a file opens another one
    entries = {number: _Entry(sheet, {(r, 0, 0): list(row) for r, row in enumerate(sheet["rows"], 1)}, (number, 0, 0))
               for number, sheet in enumerate(old, 1)}
    for sheet in old:
        for block in (block for row in sheet["rows"] for block in row if isinstance(block, dict)):
            if block.get("source_filename") and not isinstance(block.get("rows"), Kept):
                lost.append(block)
            elif block.get("source_filename"):
                data = block["rows"].data  # a new block may choose columns by their names in the file
                plain = [spec for spec in block["columns"] if "formula" not in spec]
                files.kept[block["source_filename"]] = Kept(Data([s.get("source") or s["name"] for s in plain], data.columns, data.units))
    added: list[_Entry] = []
    touched: dict[int, list[tuple[int, str, set]]] = {}  # of each sheet the changes before: number, action, and what they change
    title, theme, chosen = plan.get("title"), dict(plan.get("theme") or {}), {}
    if not isinstance(changes, list) or not changes:
        raise WorkbookError('"changes" must be a list with at least one change.')
    for order, change in enumerate(changes, 1):
        report = lambda sentence, order=order: problems.append(f"Change {order}: {sentence}")  # noqa: E731  # the backend knows it
        action = change.get("action") if isinstance(change, dict) else None
        if not isinstance(action, str) or action not in ACTIONS:
            report(f'the "action" must be one of: {", ".join(ACTIONS)}.')
            continue
        before = len(problems)
        change = {key: value for key, value in change.items() if key != "action"}
        if action == "insert" and isinstance(change.get("sheet"), dict) and not change["sheet"].get("title") and change.get("title"):
            change["sheet"] = {**change["sheet"], "title": change.pop("title")}
        given = ACTIONS[action].clean(change, "", report) or {}
        for key in ("number", "after", "to"):
            number = given.get(key)
            if number is not None and not (isinstance(number, int) and (key == "after" and number == 0 or number in entries)):
                report(f"there is no sheet {number}. The workbook has {len(old)}.")
        if action == "set":
            own = {"theme"} if "number" in given else {"name", "subtitle", "source", "illustration"}
            for key in sorted(own & given.keys()):
                report('"theme" belongs to the whole workbook: give it in a "set" without "number".' if key == "theme" else
                       f'"{key}" belongs to a sheet: give the "number" of that sheet too.')
            if not given.keys() - {"number"} and len(problems) == before:
                report('it changes nothing. Give the fields that change, such as "title".')
        if len(problems) > before:
            continue
        number, row, place = given.get("number", 0), given.get("row", 0), given.get("place", 0)
        entry = entries.get(number)
        parts = {(row, place)} if row else {order} if action in ("insert", "insert_block") else {"move"} if action == "move" \
            else {key for key in given if key not in ("number", "theme")} if action == "set" else {_ALL}
        clash = next((earlier for earlier in touched.get(number, []) if earlier[2] & parts or "move" not in earlier[2] | parts and (
            _ALL in parts or _ALL in earlier[2] and (earlier[1], action) != ("replace", "set"))), None)
        if clash:
            report(f"{f'sheet {number}' if number else 'the workbook'} is already changed there by change {clash[0]} ({clash[1]}), and "
                   f"{action} would undo that or has nothing left to change. Give only one of the two.")
            continue
        if entry and row and not 1 <= place <= len(entry.rows.get((row, 0, 0), [])):
            report(f"sheet {number} has no block at row {row}, place {place}.")
            continue
        if entry and given.get("after_row", 0) > len(old[number - 1]["rows"]):
            report(f"sheet {number} has {len(old[number - 1]['rows'])} rows.")
            continue
        touched.setdefault(number, []).append((order, action, parts))
        if action in ("replace", "delete"):
            before_it = old[number - 1]
            gone.append(f"{action.capitalize()}d: sheet {number} ({_cut(clean_text(before_it.get('name')))}) with "
                        f"{_cut(_places(before_it['rows']), 400)}.")
        elif action in ("replace_block", "delete_block"):
            whole = old[number - 1]["rows"][row - 1]
            where = f"sheet {number}, row {row}" + (f", place {place}" if len(whole) > 1 else "")
            gone.append(f"{action.removesuffix('_block').capitalize()}d: {_called(whole[place - 1])} in {where}"
                        + (f", by {_called(given['block'])}." if action == "replace_block" else "."))
        if action == "replace":
            entry.sheet, entry.rows = given["sheet"], {}
        elif action == "insert":
            added.append(_Entry(given["sheet"], {}, (given["after"], 1, order)))
        elif action == "delete":
            entry.sheet = None
        elif action == "move":
            entry.at = (given["to"], -1 if given["to"] < number else 1, order)
        elif action == "replace_block":
            entry.rows[row, 0, 0][place - 1] = given["block"]
        elif action == "insert_block":
            entry.rows[given["after_row"], 1, order] = [given["block"]]
        elif action == "delete_block":
            entry.rows[row, 0, 0][place - 1] = ...
        elif number:
            entry.sheet = {**entry.sheet, **{key: value for key, value in given.items() if key not in ("number", "theme")}}
        else:
            title, new = given.get("title", title), given.get("theme", {})
            files.new_logo |= bool(new.get("image_path"))
            chosen |= new
            theme = {key: value for key, value in {**theme, **new}.items() if value is not None}
    if problems:
        raise WorkbookError("\n".join(problems))
    kept = sorted((entry for entry in [*entries.values(), *added] if entry.sheet is not None), key=lambda entry: entry.at)
    if kept:
        kept[0].sheet = set_illustration(chosen, kept[0].sheet)
    sheets = []
    for entry in kept:
        rows = [[block for block in entry.rows[key] if block is not ...] for key in sorted(entry.rows)]
        for block in (block for row in rows for block in row if any(block is one for one in lost)):
            raise WorkbookError(f'The rows of the table "{block.get("name")}" are not in the workbook, and a plan that lies in a file '
                                "opens no other file. Give this table again with replace_block, or take it out with delete_block.")
        sheets.append({**entry.sheet, "rows": [row for row in rows if row]} if entry.rows else entry.sheet)
    marked = [*added, *(entries[number] for number in touched if number), *(kept[:1] if "illustration" in chosen else ())]
    now = {number for number, entry in enumerate(kept, 1) if any(entry is one for one in marked)}
    return {**plan, "title": title, "theme": theme, "sheets": sheets}, now, gone
