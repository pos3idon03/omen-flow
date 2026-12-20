"""The plan of a deck: what the model may write, checked as a whole, and the text that tells the model so."""

from __future__ import annotations

import re
from typing import Any

from powerpoint_mcp.designer.elements import ELEMENTS, EVERY, SOURCE
from powerpoint_mcp.designer.fields import Choice, Fields, Report, Text, clean_text, describe_fields
from powerpoint_mcp.designer import diagrams, pages  # noqa: F401  they add their elements
from powerpoint_mcp.designer.grid import BLOCKS
from powerpoint_mcp.designer.grid import EVERY as EVERY_BLOCK
from powerpoint_mcp.designer.illustrations import ILLUSTRATIONS
from powerpoint_mcp.designer.theme import MOODS, PALETTES, move_illustration

MAX_SLIDES = 40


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
    """The cleaned plan, and the problems of each slide by its number. 0 stands for the deck."""
    problems: dict[int, list[str]] = {}

    def reporter(number: int) -> Report:
        return lambda sentence: problems.setdefault(number, []).append(sentence)

    deck = reporter(0)
    title = Text(120).clean(plan.get("title") or "", "title", deck)
    if title == "":
        deck('"title" is missing.')
    language = clean_text(plan.get("language") or "").lower()[:2]
    if not re.fullmatch("[a-z]{2}", language):
        deck('"language" must be a code such as "en" or "el".')
        language = "en"
    theme, slides = plan.get("theme"), plan.get("slides")
    if isinstance(slides, list) and slides:
        theme, first = move_illustration(theme, slides[0], ILLUSTRATIONS if _holds_illustration(slides[0]) else ())
        slides = [first, *slides[1:]]
    theme = THEME.clean(theme or {}, "theme", deck) or {}
    if not isinstance(slides, list) or not 1 <= len(slides) <= MAX_SLIDES:
        deck(f'"slides" must be a list of 1 to {MAX_SLIDES} slides.')
        slides = []
    return {
        "title": title or "", "language": language, "theme": theme,
        "slides": [_check_slide(slide, reporter(number)) for number, slide in enumerate(slides, 1)],
    }, problems


def _holds_illustration(first: Any) -> bool:
    kind = first.get("type") if isinstance(first, dict) else None
    return isinstance(kind, str) and kind in ELEMENTS and "illustration" in ELEMENTS[kind].fields.fields


def _check_slide(slide: Any, report: Report) -> dict[str, Any]:
    kind = slide.get("type") if isinstance(slide, dict) else None
    if not isinstance(kind, str) or kind not in ELEMENTS:
        known = f'must be one of: {", ".join(ELEMENTS)}.'
        report(f'the "type" {known}' if kind else f'"type" is missing. It {known}')  # the backend knows these words
        # It stands beside the number of the slide, where the backend knows only plain words.
        return {"type": " ".join(re.findall(r"[\w-]+", kind))[:30] if isinstance(kind, str) and kind else "no type"}
    rest = {key: value for key, value in slide.items() if key != "type"}
    return {"type": kind, **(ELEMENTS[kind].fields.clean(rest, "", report) or {})}


def _own(fields: Fields, common: dict[str, Any]) -> str:
    return describe_fields({key: kind for key, kind in fields.fields.items() if common.get(key) != kind})


def _line(name: str, fields: str, line: str) -> str:
    return f"- {name}: {fields}. {line}".rstrip(". ")


def describe() -> str:
    """What the model reads. The elements, the blocks and their limits come from the code that checks and draws them."""
    def listed(entries: dict[str, str]) -> str:
        return "; ".join(f"{name} = {line}" for name, line in entries.items())

    elements = "\n".join(_line(name, _own(e.fields, {**EVERY, **SOURCE}), e.line) for name, e in ELEMENTS.items())
    blocks = "\n".join(_line(name, _own(b.fields, EVERY_BLOCK), b.line) for name, b in BLOCKS.items())
    return f"""Make a professional, editable PowerPoint deck. FIRST CHOICE for every new presentation; the older tools are for existing files.
You write the story, the words and the choice of elements. The program decides every position, size and colour.
For a vague request make sensible choices, and ask at most one question.

STORY: one message per slide; its title says that message in a short sentence without a full stop. Say what each figure means for the reader, who must decide something. Start with cover, end with closing. Short, natural sentences; no jargon.
VARY: take the element that fits the content, at least five different ones in a deck of ten, never the same twice in a row, and grid at most twice.
FACTS: only what the user gave or a tool found. Never invent a figure, a cause or a forecast. Say when a figure is provisional. Give a short source on every slide with figures.

filename ends in .pptx. language is the code of the deck's language ("en", "el"); write all texts in it. slides has 1 to {MAX_SLIDES} entries.
theme: {describe_fields(THEME.fields)}. Choose name by the topic and mood by the audience. main to panel are hex colours, only for the brand of the user. image_path is the logo file; logo_text holds its place until there is one.
name: {listed({name: line for name, (line, _) in PALETTES.items()})}.
mood: {listed(MOODS)}.
illustration: {listed({name: line for name, (_, line) in ILLUSTRATIONS.items()})}. Default none.

EVERY SLIDE, of each type below, has: type, {describe_fields(EVERY)}, {describe_fields(SOURCE)} ({_without_source()} have no source). notes are 2 or 3 sentences for the speaker.
"?" = may be left out; "max" = characters; [2-6: ...] = a list of so many entries.
{elements}

BLOCKS of a grid: rows is a list of rows, each a list of blocks, at most 6 blocks in all: "rows": [[{{"kind": "text", ...}}, {{"kind": "chart", ...}}], [...]]
Every block: kind, {describe_fields(EVERY_BLOCK)}. width is relative to the others in its row; emphasis marks the one that matters.
{blocks}

Values are plain JSON numbers (4.8). unit is what follows them, such as "%", "€", "ms"; the program writes it. Numbers inside texts follow the language (Greek: 4,8% and 800.000 €).

If something is wrong, no file is made and you get all problems at once: correct them in the way that the answer asks for. To change a finished deck use read_presentation_plan and revise_presentation."""


def _without_source() -> str:
    return ", ".join(name for name, e in ELEMENTS.items() if "source" not in e.fields.fields)
