"""The sentences in the plans of the tools that design decks, documents, PDFs and workbooks."""

import re
from collections.abc import Callable, Iterator
from typing import Any

from app.features.claims.figures import Sentence

# They choose how something looks, or say again what stands beside them.
_NO_TEXT = frozenset({
    "type", "kind", "chart", "illustration", "unit", "image_path", "icon", "style", "width", "emphasis", "highlight", "level",
})
# Before a figure only after a whole word, so "EUR 2.75 bn. 2025", "3rd qu. 2026" and "νόμος Ν. 5100" stay together.
_END = re.compile(
    r"(?<=[.!?;…])\s+(?=[\"'«“(]?[A-ZΑ-ΩΆ-Ώ])|(?<=[^\W\d_]{5}[.!?;…])\s+(?=[\"'«“(]?[^a-zα-ωά-ώ])|\n+"
)
Sentences = list[Sentence]


def _read(value: Any, where: str, group: int, unit: Any = "") -> Iterator[Sentence]:
    if isinstance(value, dict):
        unit = value.get("unit", unit)
        for key, inner in value.items():
            if key not in _NO_TEXT:
                yield from _read(inner, f"{where} {key}", group, unit)
    elif isinstance(value, list):
        for number, inner in enumerate(value, 1):
            yield from _read(inner, f"{where} {number}", group, unit)
    elif isinstance(value, str):
        yield from (Sentence(where, text.strip(), group) for text in _END.split(value.replace("**", "")) if text.strip())
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield Sentence(where, str(value), group, is_data=True, unit=unit if isinstance(unit, str) else "")


def _of_part(part: Any, name: str, group: int) -> Iterator[Sentence]:
    for key, value in part.items() if isinstance(part, dict) else ():
        if key not in _NO_TEXT:
            yield from _read(value, f"{name}, {key}", group, part.get("unit", ""))


def _of_whole(given: dict[str, Any], name: str) -> Iterator[Sentence]:
    yield from _read(given.get("title"), f"{name}, title", 0)
    theme = given.get("theme")
    yield from _read(theme.get("contact") if isinstance(theme, dict) else None, f"{name}, theme contact", 0)


def _dicts(value: Any) -> Iterator[tuple[int, dict[str, Any]]]:
    return ((number, one) for number, one in enumerate(value, 1) if isinstance(one, dict)) if isinstance(value, list) else iter(())


def new_file(parts: str, part: str, whole: str, of_part: Callable[..., Iterator[Sentence]] = _of_part) -> Callable[..., Sentences]:
    """Reads the plan of a new file: ``parts`` is the argument, and ``part`` and ``whole`` what people call them."""

    def read(arguments: dict[str, Any]) -> Sentences:
        return [*_of_whole(arguments, whole), *(
            sentence for number, one in _dicts(arguments.get(parts)) for sentence in of_part(one, f"{part} {number}", number)
        )]

    return read


def changes(part: str, whole: str, *, by_change: bool = False) -> Callable[..., Sentences]:
    """Reads only what is new: what the file already says was checked when it was made. ``by_change``: a part is called by the
    number of its change, as the agent corrects it by that."""

    def read(arguments: dict[str, Any]) -> Sentences:
        found: Sentences = []
        for number, change in _dicts(arguments.get("changes")):
            found += _of_whole(change, whole)
            name = f"{part} {change['number']}" if "number" in change else f"New {part.lower()} after {change.get('after')}"
            if by_change:
                name = f"Change {number} {part.lower()}"
            found += _of_part(change.get(part.lower()), name, number)
        return found

    return read


# -- workbooks -----------------------------------------------------------------------------------------------------------

# What is no sentence in a sheet, a block or a change: data of the user, formulas, names of columns, tables and files, labels,
# and what is read on its own. All other texts are checked, so one that the Excel service takes in future is too.
_NOT_WORDS = _NO_TEXT | {
    "name", "label", "value", "formula", "rows", "columns", "items", "options", "source_filename", "source_sheet", "group_by", "period",
    "sort_by", "table", "labels", "series", "results", "action", "theme", "sheet", "block",
}
_DATA_ITEMS = ("inputs", "results")  # the blocks with items that are data and formulas
_LIVE = re.compile(r"\{[^{}]*\}")


def _words(holder: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in holder.items() if key not in _NOT_WORDS and isinstance(value, (str, list, dict))}


def _of_block(block: dict[str, Any], name: str, group: int, *, from_file: bool) -> Iterator[Sentence]:
    words = _words(block)
    if block.get("kind") not in _DATA_ITEMS:
        items = block.get("items")
        # Each keeps its number, as the agent corrects an item by that.
        words["items"] = [_words(item) if isinstance(item, dict) else None for item in items] if isinstance(items, list) else []
    for sentence in _of_part(words, name, group):
        if not _LIVE.search(sentence.text):  # the workbook works the number out
            yield Sentence(sentence.where, sentence.text, group, from_file=from_file)


def _of_sheet(sheet: Any, name: str, group: int, *, from_file: bool) -> Iterator[Sentence]:
    if not isinstance(sheet, dict):
        return
    yield from _of_block(sheet, name, group, from_file=from_file)
    for row, blocks in enumerate(sheet["rows"] if isinstance(sheet.get("rows"), list) else [], 1):
        for place, block in _dicts(blocks):
            yield from _of_block(block, f"{name} row {row} place {place}", group, from_file=from_file)


def _takes_a_file(value: Any) -> bool:
    if isinstance(value, dict):
        return bool(value.get("source_filename")) or any(map(_takes_a_file, value.values()))
    return isinstance(value, list) and any(map(_takes_a_file, value))


def of_a_new_workbook(arguments: dict[str, Any]) -> Sentences:
    from_file = _takes_a_file(arguments.get("sheets"))
    return [*_of_whole(arguments, "Workbook"), *(
        sentence for number, sheet in _dicts(arguments.get("sheets"))
        for sentence in _of_sheet(sheet, f"Sheet {number}", number, from_file=from_file)
    )]


def of_changes_to_a_workbook(arguments: dict[str, Any]) -> Sentences:
    from_file = _takes_a_file(arguments.get("changes"))
    found: Sentences = []
    for at, change in _dicts(arguments.get("changes")):
        number = change.get("number")
        name = f"Sheet {number}" if number else f"New sheet after {change['after']}" if "after" in change else "Workbook"
        found += _of_whole({"theme": change.get("theme")}, "Workbook")
        found += _of_block(change, name, at, from_file=from_file)
        found += _of_sheet(change.get("sheet"), name, at, from_file=from_file)
        if isinstance(change.get("block"), dict):
            found += _of_block(change["block"], f"{name} new block", at, from_file=from_file)
    return found
