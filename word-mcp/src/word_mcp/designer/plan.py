"""The plan of a document: what the model may write, checked as a whole, and the text that tells the model so."""

from __future__ import annotations

import re
from typing import Any

from word_mcp.designer.fields import Choice, Fields, Report, Text, clean_text, describe_fields
from word_mcp.designer.illustrations import ILLUSTRATIONS
from word_mcp.designer.look import PAGES
from word_mcp.designer.parts import FIRST, PARTS, SOURCE
from word_mcp.designer.theme import MOODS, PALETTES, move_illustration

MAX_PARTS = 150
MAX_TEXT = 300_000  # characters in the whole document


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
    "font": Font(optional=True), "contact": Text(60, optional=True), "image_path": Text(optional=True),
    "logo_text": Text(30, optional=True)})


def check_plan(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[int, list[str]]]:
    """The cleaned plan, and the problems of each part by its number. 0 stands for the document."""
    problems: dict[int, list[str]] = {}

    def reporter(number: int) -> Report:
        return lambda sentence: problems.setdefault(number, []).append(sentence)

    document = reporter(0)
    title = Text(100).clean(plan.get("title") or "", "title", document)
    if title == "":
        document('"title" is missing.')
    language = clean_text(plan.get("language") or "").lower()[:2]
    if not re.fullmatch("[a-z]{2}", language):
        document('"language" must be a code such as "en" or "el".')
        language = "en"
    page_size = Choice(tuple(PAGES)).clean(plan.get("page_size") or "A4", "page_size", document) or "A4"
    theme, parts = plan.get("theme"), plan.get("parts")
    if isinstance(parts, list) and parts:
        theme, first = move_illustration(theme, parts[0], ILLUSTRATIONS if _holds_illustration(parts[0]) else ())
        parts = [first, *parts[1:]]
    theme = THEME.clean(theme or {}, "theme", document) or {}
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        document(f'"parts" must be a list of 1 to {MAX_PARTS} parts.')
        parts = []
    elif _letters(parts) > MAX_TEXT:
        document(f"the document is too long. It may have {MAX_TEXT} characters in all.")
        parts = []
    parts = [_check_part(part, reporter(number)) for number, part in enumerate(parts, 1)]
    _check_order(parts, reporter)
    return {"title": title or "", "language": language, "page_size": page_size, "theme": theme, "parts": parts}, problems


def _holds_illustration(first: Any) -> bool:
    kind = first.get("type") if isinstance(first, dict) else None
    return isinstance(kind, str) and kind in PARTS and "illustration" in PARTS[kind].fields.fields


def _letters(value: Any) -> int:
    if isinstance(value, dict):
        return sum(map(_letters, value.values()))
    return sum(map(_letters, value)) if isinstance(value, list) else len(str(value))


def _check_part(part: Any, report: Report) -> dict[str, Any]:
    kind = part.get("type") if isinstance(part, dict) else None
    if not isinstance(kind, str) or kind not in PARTS:
        report(f'the "type" must be one of: {", ".join(PARTS)}.')
        return {"type": clean_text(kind)[:30] if isinstance(kind, str) else "no type"}
    rest = {key: value for key, value in part.items() if key != "type"}
    return {"type": kind, **(PARTS[kind].fields.clean(rest, "", report) or {})}


def _check_order(parts: list[dict], reporter: Any) -> None:
    kinds = [part["type"] for part in parts]
    if kinds and kinds[0] not in FIRST:
        reporter(1)(f"the first part must be one of: {', '.join(FIRST)}.")
    for number, kind in enumerate(kinds, 1):
        if number > 1 and (kind in FIRST or kind == "contents" and "contents" in kinds[:number - 1]):
            reporter(number)(f"{kind} can only be {'used once' if kind == 'contents' else 'the first part'}.")
    level = 0
    for number, part in enumerate(parts, 1):
        if part["type"] == "heading":
            new = part.get("level", 1)
            if isinstance(new, int) and new > level + 1:
                reporter(number)(f"a heading of level {new} needs one of level {new - 1} before it.")
            level = new if isinstance(new, int) else level
    if "contents" in kinds and kinds.count("heading") < 2:
        reporter(kinds.index("contents") + 1)("contents needs at least 2 headings in the document.")


def describe() -> str:
    """What the model reads. The parts and their limits come from the code that checks and draws them."""
    def listed(entries: dict[str, str]) -> str:
        return "; ".join(f"{name} = {line}" for name, line in entries.items())

    def own(fields: Fields) -> str:
        return describe_fields({key: kind for key, kind in fields.fields.items() if key not in SOURCE}) + (
            ", source?" if SOURCE.keys() & fields.fields.keys() else "")

    parts = "\n".join(f"- {name}: {own(p.fields)}. {p.line}".replace(": . ", ": ").rstrip(". ") for name, p in PARTS.items())
    return f"""Make a professional, editable Word document: report, proposal, offer, letter, minutes, manual. FIRST CHOICE for every new document; the older tools are for existing files.
You write the words and choose the parts. The program decides every position, size, colour, page break and page number.
For a vague request make sensible choices, and ask at most one question.

BEGIN with one of: {", ".join(FIRST)}. A long document has cover, contents, a chapter that says the result first, then the rest. An offer or minutes: title_block, details, then the text. A letter: letter_head, paragraphs, signatures.
WRITE for one reader: the result first, then why, then what to do. Short, natural sentences. A heading says the message. Do not write numbers before headings or items.
SHOW: two to five paragraphs, then a part that shows something; take the one that fits the content, not the same twice in a row.
FACTS: only what the user gave or a tool found. Never invent a figure, name, price or date; write [date] where one is missing. Say when a figure is provisional. Give a short source under figures.

filename ends in .docx. title names the document and stands on its first page and on top of every page, at most 100 characters. language is the code of its language ("en", "el"); write all texts in it. page_size is A4 or Letter. parts has 1 to {MAX_PARTS} entries, each with its type.
theme: {describe_fields(THEME.fields)}. Choose name by the topic and mood by the reader. main to panel are hex colours, only for the brand of the user. contact stands on every page. image_path is the logo file; logo_text holds its place until there is one.
name: {listed({name: line for name, (line, _) in PALETTES.items()})}.
mood: {listed(MOODS)}.
illustration: {listed({name: line for name, (_, line) in ILLUSTRATIONS.items()})}. Default none.

PARTS. "?" = may be left out; "max" = characters; [2-6: ...] = a list of so many entries; source has max {SOURCE["source"].limit}.
{parts}

**word** makes words bold in a text; no other marks. In charts and tables write plain JSON numbers (4.8); the program writes them as the language does, in charts with the unit ("%", "€", "ms"). In a table the column or title names the unit. Numbers inside texts follow the language (Greek: 4,8% and 800.000 €).

If something is wrong, no file is made and you get all problems at once: correct them and call again with the whole plan. To change a finished document use read_document_plan and revise_document."""
