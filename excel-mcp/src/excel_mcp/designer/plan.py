"""The plan of a workbook: what the model may write, checked as a whole, and the text that tells the model so."""

from __future__ import annotations

import re
from typing import Any

from excel_mcp.designer.blocks import BLOCKS, EVERY, Fixed
from excel_mcp.designer.fields import Choice, Fields, OneKind, Report, Text, clean_text, describe_fields
from excel_mcp.designer.formulas import FUNCTIONS, fold
from excel_mcp.designer.illustrations import ILLUSTRATIONS
from excel_mcp.designer.names import repair
from excel_mcp.designer.theme import MOODS, PALETTES, move_illustration

MAX_SHEETS, MAX_ROWS, MAX_IN_ROW = 20, 10, 3
_LONG = 200  # characters. Sources, notes and short sentences may stand twice


class Color(Text):
    def clean(self, value: Any, name: str, report: Report) -> str | None:
        color = value.strip().lstrip("#").upper() if isinstance(value, str) else ""
        return color if re.fullmatch("[0-9A-F]{6}", color) else report(f'"{name}" must be a colour such as "1F5F8B".')


class Font(Text):
    def clean(self, value: Any, name: str, report: Report) -> str | None:
        if isinstance(value, str) and re.fullmatch(r"\w[\w -]{0,39}", value.strip()):
            return value.strip()
        return report(f'"{name}" must be the name of a font such as "Arial".')


THEME = Fields({
    "name": Choice(tuple(PALETTES), optional=True, note="below"),
    "mood": Choice(tuple(MOODS), optional=True, note="below"),
    **{color: Color(optional=True) for color in ("main", "dark", "accent", "text", "panel")},
    "font": Font(optional=True), "contact": Fixed(60, optional=True), "image_path": Text(optional=True),
    "logo_text": Fixed(30, optional=True)})


class Tab(Fixed):
    """The name of a sheet, with the rules of Excel."""

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        text = super().clean(value, name, report)
        if text is None:
            return None
        if len(text.encode("utf-16-le")) > 62 or re.search(r"[\[\]:*?/\\\n]", text) or text[0] == "'" or text[-1] == "'":
            return report(f'"{name}" may have at most 31 characters, and none of [ ] : * ? / \\.')
        return f"{text} " if fold(text) == "history" else text


BLOCK = OneKind({kind: block.fields for kind, block in BLOCKS.items()}, "block")
SHEET = {"name": Tab(31), "title": Text(70), "subtitle": Text(140, optional=True),
         "illustration": Choice(tuple(ILLUSTRATIONS), optional=True, note="below"), "source": Text(200, optional=True)}


def check_plan(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[int, list[str]], set[str], dict[str, str]]:
    """The cleaned plan, the problems of each sheet by its number (0 stands for the workbook), names that got lost, and new
    names by those that were no single word."""
    problems: dict[int, list[str]] = {}
    missing: set[str] = set()

    def reporter(number: int) -> Report:
        return lambda sentence: problems.setdefault(number, []).append(sentence)

    whole = reporter(0)
    title = Fixed(120).clean(plan.get("title") or "", "title", whole)
    if title == "":
        whole('"title" is missing.')
    language = clean_text(plan.get("language") or "").lower()[:2]
    if not re.fullmatch("[a-z]{2}", language):
        whole('"language" must be a code such as "en" or "el".')
        language = "en"
    theme, sheets = plan.get("theme"), plan.get("sheets")
    if isinstance(sheets, list) and sheets:
        theme, first = move_illustration(theme, sheets[0], ILLUSTRATIONS)
        sheets = [first, *sheets[1:]]
    theme = THEME.clean(theme or {}, "theme", whole) or {}
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= MAX_SHEETS:
        whole(f'"sheets" must be a list of 1 to {MAX_SHEETS} sheets.')
        sheets = []
    sheets, renamed = repair(sheets)
    found = [_check_sheet(sheet, reporter(number), missing) for number, sheet in enumerate(sheets, 1)]
    seen: set[str] = set()
    for number, sheet in enumerate(found, 1):
        name = fold(sheet.get("name", ""))
        if name and name in seen:
            reporter(number)(f'two sheets have the name "{sheet["name"]}".')
        seen.add(name)
    return {"title": title or "", "language": language, "theme": theme, "sheets": found}, problems, missing, renamed


def _check_sheet(sheet: Any, report: Report, missing: set[str]) -> dict[str, Any]:
    if not isinstance(sheet, dict):
        report(f'it must be an object with the fields {", ".join(SHEET)}, rows.')
        return {"rows": []}
    rows = sheet.get("rows")
    about = {key: value for key, value in sheet.items() if key != "rows"}
    found = Fields(SHEET).clean({**about, "title": about.get("title") or about.get("name")}, "", report) or {}
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS or not all(
            isinstance(row, list) and 1 <= len(row) <= MAX_IN_ROW for row in rows):
        report(f'"rows" must be a list of 1 to {MAX_ROWS} rows, each a list of 1 to {MAX_IN_ROW} blocks.')
        return {**found, "rows": []}
    checked = [[_check_block(block, f"rows {r} {i}", report, missing) for i, block in enumerate(row, 1)] for r, row in enumerate(rows, 1)]
    _check_repeats(checked, report)
    return {**found, "rows": checked}


def _check_repeats(rows: list[list[dict | None]], report: Report) -> None:
    """Charts, tables and long texts that stand twice on a sheet, also when a part of a text is new."""
    earlier: list[tuple[str, dict, set[str]]] = []
    for name, block in ((f"rows {r} {i}", block) for r, row in enumerate(rows, 1) for i, block in enumerate(row, 1) if block):
        block = {key: value for key, value in block.items() if key != "width"}
        said = _sentences(block)
        if not said and block["kind"] not in ("chart", "table"):
            continue
        for other, before, words in earlier:
            again = said & words
            if block == before and not said or 2 * len(again) >= min(len(said), len(words)) and sum(map(len, again)) >= _LONG:
                report(f'"{name}" says the same as "{other}" ({before["kind"]}). Keep only one of them.')
                break
        earlier.append((name, block, said))


def _sentences(block: dict) -> set[str]:
    """The entries of a block of texts."""
    texts = [item["text"] for item in block["items"] if item] if block["kind"] == "takeaways" else \
        block["text"].split("\n") if block["kind"] == "text" else []
    return {" ".join(fold(text).split()) for text in texts if re.search(r"\w", text)}


def _check_block(block: Any, name: str, report: Report, missing: set[str]) -> dict[str, Any] | None:
    """None when something is wrong with it."""
    good = True

    def wrong(sentence: str) -> None:
        nonlocal good
        good = False
        report(sentence)

    cleaned = BLOCK.clean(_meant(block), name, wrong)
    if good and cleaned:
        return cleaned
    items = block.get("items") if isinstance(block, dict) else None
    for holder in [block, *(items if isinstance(items, list) else [])]:
        if isinstance(holder, dict) and isinstance(holder.get("name"), str):
            missing.add(fold(clean_text(holder["name"])))
    return None


def _meant(block: Any) -> Any:
    """Figures with ``name`` and ``formula``, as in results. Models write that often, and it can only mean one thing."""
    if not isinstance(block, dict) or block.get("kind") != "figures" or not isinstance(block.get("items"), list):
        return block
    also = {"name": "label", "formula": "value"}
    return {**block, "items": [{also[key] if key in also and also[key] not in item else key: value for key, value in item.items()}
                               if isinstance(item, dict) else item for item in block["items"]]}


def _own(fields: Fields) -> str:
    return describe_fields({key: kind for key, kind in fields.fields.items() if EVERY.get(key) != kind})


EXAMPLE = """{"sheets": [{"name": "Overview", "title": "Sales at a glance", "rows": [
 [{"kind": "figures", "items": [{"label": "Revenue", "value": "SUM(Sales[Revenue])"}, {"label": "After rent", "value": "left", "emphasis": true}]}],
 [{"kind": "chart", "title": "North sells most", "chart": "bar", "table": "Regions", "series": ["Revenue"]},
  {"kind": "table", "name": "Regions", "group_by": "Sales[Region]", "sort_by": "Revenue", "columns": [{"name": "Region"}, {"name": "Revenue", "formula": "SUM(Sales[Revenue])", "total": "sum"}, {"name": "Share", "formula": "[Revenue] / SUM([Revenue])", "unit": "%"}]}],
 [{"kind": "inputs", "items": [{"name": "rent", "label": "Rent", "value": 500, "unit": "€"}]}, {"kind": "results", "items": [{"name": "left", "label": "After rent", "formula": "SUM(Sales[Revenue]) - rent"}]}]]},
 {"name": "Data", "title": "All sales", "rows": [[{"kind": "table", "name": "Sales", "columns": [{"name": "Date"}, {"name": "Region"}, {"name": "Units"}, {"name": "Price", "unit": "€"}, {"name": "Revenue", "formula": "[Units] * [Price]"}], "rows": [["2026-01-05", "North", 3, 20], ["2026-01-09", "South", 2, 25]]}]]}]}"""


def describe() -> str:
    """What the model reads. The blocks and their limits come from the code that checks and draws them."""
    def listed(entries: dict[str, str]) -> str:
        return "; ".join(f"{name} = {line}" for name, line in entries.items())

    blocks = "\n".join(f"- {name}: {_own(b.fields)}. {b.line}".rstrip(". ") for name, b in BLOCKS.items())
    return f"""Make a professional Excel workbook with live formulas and charts. FIRST CHOICE for every new workbook; the older tools are for existing files.
You write data, meaning and words. The program decides every cell, width and colour. Never write an address such as B5.

PLAN: first a sheet with what matters (figures, a chart, takeaways), then the calculation, then the data. Titles say the message. Only facts that the user gave or a tool found; mark examples as examples.
filename ends in .xlsx. language is the code of the workbook's language ("en", "el"); write all texts in it. sheets has 1 to {MAX_SHEETS} entries.
Sheet: {describe_fields(SHEET)}, rows [1-{MAX_ROWS}: rows of 1-{MAX_IN_ROW} blocks side by side].
Block: kind, {describe_fields(EVERY)}, and its own fields. "?" = may be left out; "max" = characters; [2-6: ...] = a list of so many entries.
{blocks}

TABLE: give rows (a cell for each column without a formula, null = empty), or source_filename (an .xlsx or .csv in the working folder; columns then choose and rename, source = its name in the file), or group_by ("Sales[Region]": one row per region; the first column shows it, and SUM(Sales[Amount]) in the others counts only that row's group). The answer tells the values of results, figures, grouped tables and calculated columns, so check them: to write about a data file, put all groupings you need in one workbook. period turns dates into groups. Groups come by number, calendar (Jan, Feb) or alphabet, and sort_by puts the largest first; for real dates use period. A table over 60 rows comes last on its sheet.
SCENARIOS: a formula is the same in all rows of its column, so each row needs its own value, such as a column "Change" (unit "%") with -1, 0, 1, 2, which one formula uses: rate + [Change]. Rows that differ only in their name all give the same result.
Column: total = {", ".join(("sum", "average", "min", "max", "count"))} or a formula such as SUM([Profit]) / SUM([Revenue]). mark = largest, smallest, bars or a condition such as [Stock] < 5. highlight of a table = a condition for whole rows. states are status words by meaning, which get colours and a list to choose from. input = blue cells to fill in.
UNITS: "%", a currency or any other; also "date" and "text" where the rows do not show it. Write 5 for 5 %, and dates as "2026-11-30". In formulas a "%" value is already the fraction, 20 % is 0.2: write price * discount and rate / 12, never / 100 or / 1200. Formulas find their unit themselves; a share needs unit "%" and no * 100.
FORMULAS: names of inputs and results: price * (1 - fee). [Column] = the cell of this row, Table[Column] = a whole column, on any sheet. SUM([A]) adds the column, SUM([A], [B]) or SUM([A]:[C]) the cells of this row. + - * / ^ & % = <> < > <= >= and {", ".join(FUNCTIONS)}. XLOOKUP("Athens", Prices[City], Prices[Price]) finds one cell. Nothing else is possible.
Titles, subtitles, labels, notes, hints, sources and texts may hold live numbers in braces: "Rent takes {{rent / total}} of all." Such a value brings its own unit: write "{{rent}} a month" and not "{{rent}} € a month".

theme: {describe_fields(THEME.fields)}. Choose name by the topic and mood by the audience. Colours are hex, only for the brand of the user. image_path is the logo file; logo_text holds its place.
name: {listed({name: line for name, (line, _) in PALETTES.items()})}.
mood: {listed(MOODS)}.
illustration, for the first sheet: {", ".join(ILLUSTRATIONS)}.

EXAMPLE: {EXAMPLE}

If something is wrong, no file is made and you get all problems at once: correct them in the way that the answer asks for. To change a finished workbook use read_workbook_plan and revise_workbook."""
