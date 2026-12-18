"""Names of tables, inputs and results that a formula cannot hold, such as "Extraction log". Here they become one word, in the
whole plan at once. What nobody can repair safely stays as it is, and the check of the plan refuses it."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from excel_mcp.designer.content import ADDRESS
from excel_mcp.designer.fields import clean_text
from excel_mcp.designer.formulas import BRACES, FUNCTIONS, SAME_AS, FormulaError, fold, parse

ONE_WORD = re.compile(r"[^\W\d]\w{0,39}")
_LONGEST = 40
_MOST, _LONGEST_OLD, _LONGEST_TEXT = 100, 200, 3000  # names to repair, and characters. The check refuses what is more
_OF_FORMULAS = re.compile(r'[\[\]{}"“”„\n]')  # a name with these could end a text or a column in a formula
_RESERVED = {*map(fold, (*FUNCTIONS, *SAME_AS, "TRUE", "FALSE")), "print_area", "print_titles"}  # the last two mean something to Excel
_TEXT_OR_COLUMN = r'["“”„](?:[^"“”„]|"")*["“”„]|\[[^\[\]]*\]'
_FORMULAS = {"formula", "group_by", "total", "mark"}
_DATA = {"name", "rows", "options", "states", "source", "source_filename", "source_sheet", "series", "labels", "sort_by"}


def repair(sheets: list[Any]) -> tuple[list[Any], dict[str, str]]:
    """The sheets with names that are one word, and the new name of each that was not."""
    blocks = [block for sheet in sheets if isinstance(sheet, dict) and isinstance(sheet.get("rows"), list)
              for row in sheet["rows"] if isinstance(row, list) for block in row if isinstance(block, dict)]
    given = [(clean_text(holder["name"]), holder is block) for block in blocks for holder in _named(block) if isinstance(holder.get("name"), str)]
    new = {name: _one_word(name) for name, _ in given if not ONE_WORD.fullmatch(name)}
    if not new or len(new) > _MOST:
        return sheets, {}
    count = Counter(fold(new.get(name) or name) for name, _ in given)
    new = {name: word for name, word in new.items() if word and count[fold(word)] == 1}
    tables, others = ({fold(new.get(name, name)) for name, is_table in given if is_table is wanted} for wanted in (True, False))
    kinds = dict(given)
    clear = {name: word for name, word in new.items() if not _is_a_calculation(
        name, kinds[name], _replacer({old: to for old, to in new.items() if old != name and _in_one_line(old) in _in_one_line(name)}, kinds),
        tables, others)}
    if not clear:
        return sheets, {}
    replace = _replacer(clear, kinds)
    renamed = {fold(old): word for old, word in clear.items()}
    return [_sheet(sheet, renamed, replace) for sheet in sheets], clear


def _named(block: dict) -> list[dict]:
    if block.get("kind") == "table":
        return [block]
    items = block.get("items") if block.get("kind") in ("inputs", "results") else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _in_one_line(name: str) -> str:
    return " ".join(fold(name).split())


def _one_word(name: str) -> str | None:
    if len(name) > _LONGEST_OLD:
        return None
    word = re.sub(r"\W+", "_", name).strip("_")
    word = (f"_{word}" if word[:1].isdigit() else word)[:_LONGEST].rstrip("_")
    good = ONE_WORD.fullmatch(word) and not _OF_FORMULAS.search(name) and not ADDRESS.fullmatch(word) and fold(word) not in _RESERVED
    return word if good else None


def _replacer(new: dict[str, str], is_table: dict[str, bool]) -> Callable[[str], str]:
    """Writes the new names in a formula. The name of a table stands before a [, and the others never do."""
    if not new:
        return lambda words: words
    names = sorted(new, key=len, reverse=True)
    patterns = "|".join(
        rf"({r'\s+'.join(map(re.escape, name.split()))})(?!\w|\.\d)(?{'=' if is_table[name] else '!'}\s*\[)" for name in names)
    found = re.compile(rf"{_TEXT_OR_COLUMN}|(?<![\w.])(?:{patterns})", re.I)
    return lambda words: words if len(words) > _LONGEST_TEXT else found.sub(
        lambda m: new[names[m.lastindex - 1]] if m.lastindex else m[0], clean_text(words))


def _is_a_calculation(name: str, is_table: bool, replace: Callable[[str], str], tables: set[str], others: set[str]) -> bool:
    """Whether a formula with this name could mean other things of the plan, such as net-tax beside net and tax."""
    end = "[x]" if is_table else ""
    try:
        rest = [parse(f"SUM({replace(name + end)})")]
    except FormulaError:
        return False
    while rest:
        node = rest.pop()
        if isinstance(node, list):
            rest += node
        elif node[0] == "name" and fold(node[1]) not in others or node[0] == "col" and node[1] and fold(node[1]) not in tables \
                or node[0] == "call" and SAME_AS.get(node[1], node[1]) not in FUNCTIONS:
            return False
        else:
            rest += [part for part in node[1:] if isinstance(part, (tuple, list))]
    return True


def _sheet(sheet: Any, renamed: dict[str, str], replace: Callable[[str], str]) -> Any:
    if not isinstance(sheet, dict):
        return sheet
    words = {key: _in_braces(value, replace) if key != "name" else value for key, value in sheet.items() if key != "rows"}
    rows = sheet.get("rows")
    return words if rows is None else {**words, "rows": [[_block(block, renamed, replace) for block in row] if isinstance(
        row, list) else row for row in rows] if isinstance(rows, list) else rows}


def _block(block: Any, renamed: dict[str, str], replace: Callable[[str], str]) -> Any:
    if not isinstance(block, dict):
        return block
    kind, own = block.get("kind"), [id(holder) for holder in _named(block)]

    def name(value: Any) -> Any:
        return renamed.get(fold(clean_text(value)), value) if isinstance(value, str) else value

    def read(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {inner: name(entry) if inner == "name" and id(value) in own else read(entry, inner) for inner, entry in value.items()}
        if key in _DATA or key == "value" and kind != "figures" or key == "highlight" and kind != "table":
            return value
        if kind == "chart" and key in ("table", "results"):
            return [name(entry) for entry in value] if isinstance(value, list) else name(value)
        if isinstance(value, list):
            return [read(entry, key) for entry in value]
        if key in _FORMULAS or key in ("value", "highlight"):
            return replace(value) if isinstance(value, str) else value
        return _in_braces(value, replace)

    return read(block)


def _in_braces(value: Any, replace: Callable[[str], str]) -> Any:
    return BRACES.sub(lambda found: replace(found[0]), value) if isinstance(value, str) else value
