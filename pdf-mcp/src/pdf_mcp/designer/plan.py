"""The plan of a PDF: what the model may write, checked as a whole, and the text that tells the model so."""

from __future__ import annotations

import re
from typing import Any

from pdf_mcp.designer import diagrams, stories  # noqa: F401  they add their parts
from pdf_mcp.designer.canvas import FONTS
from pdf_mcp.designer.fields import Choice, Fields, Items, OneKind, Report, Text, clean_text, describe_fields
from pdf_mcp.designer.illustrations import ILLUSTRATIONS
from pdf_mcp.designer.layout import PAPERS
from pdf_mcp.designer.parts import EVERY, PARTS
from pdf_mcp.designer.stories import ICONS
from pdf_mcp.designer.theme import MOODS, PALETTES, move_illustration

MAX_PAGES, MAX_PARTS = 40, 12
FORMATS = {
    "brochure": "each page is one designed sheet", "flyer": "the same for 1 or 2 pages",
    "report": "chapters flow over as many sheets as they need, with running foot and page numbers; for long texts and tables",
}


class Color(Text):
    def clean(self, value: Any, name: str, report: Report) -> str | None:
        color = value.strip().lstrip("#").upper() if isinstance(value, str) else ""
        return color if re.fullmatch("[0-9A-F]{6}", color) else report(f'"{name}" must be a colour such as "1F5F8B".')


THEME = Fields({
    "name": Choice(tuple(PALETTES), optional=True, note="below"),
    "mood": Choice(tuple(MOODS), optional=True, note="below"),
    **{color: Color(optional=True) for color in ("main", "dark", "accent", "text", "panel")},
    "font": Choice(tuple(FONTS), optional=True), "contact": Text(60, optional=True), "image_path": Text(optional=True),
    "logo_text": Text(30, optional=True)})


def _places(page: dict, name: str, report: Report) -> None:
    kinds = [p["kind"] for p in page["parts"] if p]
    if "cover" in kinds:
        if "cover" in kinds[1:]:
            report('"cover" must be the first part of its page, and there only once.')
        if not page.get("title"):
            report('"title" is missing: it is the headline of the cover.')
        if len(kinds) == 1 and page.get("source"):
            report('"source" has no place on a cover. Put it on the page with the figures.')
    if "closing" in kinds[:-1]:
        report('"closing" must be the last part of its page.')
    if "certificate" in kinds and len(kinds) > 1:
        report('"certificate" needs a page of its own.')


PAGE = Fields({
    "title": Text(60, optional=True), "text": Text(250, optional=True), "source": Text(200, optional=True),
    "parts": Items(1, MAX_PARTS, OneKind({name: p.fields for name, p in PARTS.items()}, "part"))}, check=_places)


def _placed(theme: Any, pages: Any) -> tuple[Any, Any]:
    """The illustration of the theme goes to the cover."""
    page = pages[0] if isinstance(pages, list) and pages else None
    parts = page.get("parts") if isinstance(page, dict) else None
    first = parts[0] if isinstance(parts, list) and parts else None
    cover = isinstance(first, dict) and first.get("kind") == "cover"
    theme, first = move_illustration(theme, first, ILLUSTRATIONS if cover else ())
    return theme, [{**page, "parts": [first, *parts[1:]]}, *pages[1:]] if cover else pages


def check_plan(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[int, list[str]]]:
    """The cleaned plan, and the problems of each page by its number. 0 stands for the whole PDF."""
    problems: dict[int, list[str]] = {}

    def reporter(number: int) -> Report:
        return lambda sentence: problems.setdefault(number, []).append(sentence)

    whole = reporter(0)
    title = Text(120).clean(plan.get("title") or "", "title", whole)
    if title == "":
        whole('"title" is missing.')
    language = clean_text(plan.get("language") or "").lower()[:2]
    if not re.fullmatch("[a-z]{2}", language):
        whole('"language" must be a code such as "en" or "el".')
        language = "en"
    chosen = {key: Choice(options).clean(plan.get(key) or options[0], key, whole) or options[0]
              for key, options in (("format", tuple(FORMATS)), ("paper", tuple(PAPERS)))}
    theme, pages = _placed(plan.get("theme"), plan.get("pages"))
    theme = THEME.clean(theme or {}, "theme", whole) or {}
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        whole(f'"pages" must be a list of 1 to {MAX_PAGES} pages.')
        pages = []
    if chosen["format"] == "flyer" and len(pages) > 2:
        whole(f'a flyer has 1 or 2 pages, not {len(pages)}. Use "brochure".')
    cleaned = []
    for number, page in enumerate(pages, 1):
        if not isinstance(page, dict):
            reporter(number)('it must be an object with "parts".')
            page = {}
        else:
            page = PAGE.clean(page, "", reporter(number)) or {}
        cleaned.append(page)
    return {"title": title or "", "language": language, **chosen, "theme": theme, "pages": cleaned}, problems


def describe() -> str:
    """What the model reads. The parts and their limits come from the code that checks and draws them."""
    def listed(entries: dict[str, str]) -> str:
        return "; ".join(f"{name} = {line}" for name, line in entries.items())

    def line(name: str, p) -> str:
        own = describe_fields({key: kind for key, kind in p.fields.fields.items() if EVERY.get(key) is not kind})
        return f"- {name}: {own}. {p.line}".replace(": . ", ": ").rstrip(". ")

    parts = "\n".join(line(name, p) for name, p in PARTS.items())
    alone = ", ".join(name for name, p in PARTS.items() if not p.beside)
    return f"""Make a professional PDF of any kind: brochure, one-pager, report, proposal, property listing, flyer, certificate. FIRST CHOICE for every new PDF.
You write the story, the words and the choice of parts. The program decides every position, size and colour.

STORY: each page has one message; its title says it in a short sentence. Say what each figure means for the reader. Short, natural sentences; no jargon. End with the next step.
VARY: take the part that fits the content, 2-4 parts on a page, different ones from page to page. Figures belong in chart, figures, before_after or comparison, not in text.
FACTS: only what the user gave or a tool found. Never invent a figure, a name or a price. Say when a figure is provisional.

filename ends in .pdf. language is the code of the language of all texts ("en", "el").
format: {listed(FORMATS)}.
paper: {", ".join(PAPERS)}.
theme: {describe_fields(THEME.fields)}. Choose name by the topic and mood by the audience. main to panel are hex colours, only for the brand of the user. image_path is the logo file; logo_text holds its place until there is one.
name: {listed({name: line for name, (line, _) in PALETTES.items()})}.
mood: {listed(MOODS)}.
illustration: {listed({name: line for name, (_, line) in ILLUSTRATIONS.items()})}. Default none.

PAGE: {describe_fields({key: kind for key, kind in PAGE.fields.items() if key != "parts"})}, parts [1-{MAX_PARTS}: part]. text stands under the title. source names where the figures come from.
Example: {{"title": "...", "source": "...", "parts": [{{"kind": "chart", ...}}, {{"kind": "text", ...}}]}}
"?" = may be left out; "max" = characters; [2-6: ...] = a list of so many entries.
PARTS: kind, title? (max 60), text? (max 250) above it, and:
{parts}
A row holds all but {alone}. icon: {", ".join(ICONS)}.

image_path is the name of a PNG or JPEG file in the conversation. Values are plain JSON numbers (4.8). unit is what follows them, such as "%", "€"; the program writes it. Numbers inside texts follow the language (Greek: 4,8% and 800.000 €).

If something is wrong, no file is made and you get all problems at once: correct them and call again with the whole plan. To change a finished PDF use read_pdf_plan and revise_pdf."""
