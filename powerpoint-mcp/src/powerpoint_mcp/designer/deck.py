"""Makes, reads and changes a designed deck. Every answer is a text for the model."""

from __future__ import annotations

import json
import os
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

from pptx import Presentation

from powerpoint_mcp.designer import store
from powerpoint_mcp.designer.canvas import Canvas
from powerpoint_mcp.designer.elements import ELEMENTS
from powerpoint_mcp.designer.fields import Fields, Number, Report, Text, describe_fields
from powerpoint_mcp.designer.layouts import LAYOUTS, empty_deck, number_shape
from powerpoint_mcp.designer.pictures import PictureError, Source, from_workdir
from powerpoint_mcp.designer.plan import MAX_SLIDES, check_plan
from powerpoint_mcp.designer.theme import Theme, set_illustration
from powerpoint_mcp.utils import check_package, sanitize_filename, workdir_path

_MOST_PROBLEMS = 40
_OTHER_TOOLS = "Use the other tools of this service for this file, beginning with inspect_presentation."


class DeckError(ValueError):
    """A sentence for the model."""


def design_presentation(filename: str, title: str, language: str, slides: list[Any], theme: dict | None = None, *,
                        only_look: bool = False) -> str:
    try:
        name = _name(filename)
        _keep_work(name)
        plan = {"title": title, "language": language, "theme": theme, "slides": slides}
        sources = [from_workdir] * (len(slides) if isinstance(slides, list) else 0)
        return _make(name, plan, sources, from_workdir, only_look=only_look)
    except DeckError as exc:
        return f"The deck was not made. Correct this and call design_presentation again with the whole plan:\n{exc}"


def check_presentation(filename: str, title: str, language: str, slides: list[Any], theme: dict | None, changes: list[Any] | None) -> str:
    """What the answer of design_presentation would be, or with ``changes`` of revise_presentation, if it is a refusal."""
    if changes is None:
        return design_presentation(filename, title, language, slides, theme, only_look=True)
    return revise_presentation(filename, changes, only_look=True)


def read_presentation_plan(filename: str) -> str:
    try:
        _, stored, changed = _open(_name(filename))
    except DeckError as exc:
        return str(exc)
    plan = stored.plan
    told = {**{key: plan.get(key) for key in ("title", "language", "theme")},
            "slides": {str(number): slide for number, slide in enumerate(plan["slides"], 1)}}
    answer = json.dumps(told, ensure_ascii=False)
    if changed:
        answer += f"\nSomebody changed {changed} by hand since, so revise_presentation refuses this file. {_OTHER_TOOLS}"
    return answer


def revise_presentation(filename: str, changes: list[Any], *, only_look: bool = False) -> str:
    numbers = "they were before this call"
    try:
        name = _name(filename)
        prs, stored, changed = _open(name)
        if changed:
            raise DeckError(f"Somebody changed {changed} by hand since the deck was made, and drawing it again would "
                            f"lose that. {_OTHER_TOOLS}")
        plan, sources, logo, origins = _changed(prs, stored, changes)
        numbers = "they would be after the changes"
        return _make(name, plan, sources, logo, stored.plan["slides"], origins, only_look=only_look)
    except DeckError as exc:
        return f"Nothing was changed. Slides are numbered as {numbers}.\n{exc}"


# -- the file -------------------------------------------------------------------------------------------------------


def _name(filename: str) -> str:
    try:
        return sanitize_filename(filename)
    except ValueError as exc:
        raise DeckError(f"{exc}.") from exc


def _open(name: str) -> tuple[Any, store.Stored, str | None]:
    """The file, its plan, and what somebody changed by hand since."""
    path = workdir_path(name)
    if not os.path.isfile(path) or os.path.islink(path):
        raise DeckError(f'There is no file "{name}".')
    try:
        check_package(path)
    except ValueError as exc:
        raise DeckError(f"{exc}.") from exc
    try:
        prs = Presentation(path)
        stored = store.get(prs)
        changed = store.changed_slides(prs, stored) if stored else None
    except Exception as exc:  # a broken file fails in many ways
        raise DeckError(f'"{name}" cannot be opened as a PowerPoint file.') from exc
    if not stored:
        raise DeckError(f'"{name}" holds no plan: design_presentation did not make it. {_OTHER_TOOLS}')
    return prs, stored, changed


def _keep_work(name: str) -> None:
    """A new deck only takes the place of one that we made, and that nobody touched."""
    if not os.path.lexists(workdir_path(name)):
        return
    try:
        _, _, changed = _open(name)
    except DeckError as exc:
        raise DeckError(f'There is already a "{name}" that design_presentation did not make. A new deck with this name would lose '
                        "it. Use another filename.") from exc
    if changed:
        raise DeckError(f'There is already a "{name}", in which somebody changed {changed} by hand. A new deck with this '
                        "name would lose that. Use another filename.")


def _make(name: str, plan: dict[str, Any], sources: list[Source], logo: Source, before: list[dict] | None = None,
          origins: list[int] | None = None, *, only_look: bool = False) -> str:
    """``before`` are the slides of the deck that is changed. With ``only_look`` no file is written."""
    prs, plan, pictures = _draw(plan, sources, logo, origins)
    if only_look:
        return "The plan has no problem."
    store.put(prs, plan, pictures)
    unfinished = workdir_path(f".{uuid.uuid4().hex}.part")
    try:
        prs.save(unfinished)
        os.replace(unfinished, workdir_path(name))
    finally:
        if os.path.exists(unfinished):
            os.unlink(unfinished)
    titles = "\n".join(f"{number}. {slide['title']}" for number, slide in enumerate(plan["slides"], 1))
    gone = Counter(slide["title"] for slide in before or ()) - Counter(slide["title"] for slide in plan["slides"])
    if gone:
        titles += f"\nNo longer in the deck: {', '.join(f'"{title}"' for title in gone.elements())}."
    return f'"{name}" is ready, with {len(plan["slides"])} slides:\n{titles}\nGive the user a download link for this file.'


# -- drawing --------------------------------------------------------------------------------------------------------


def _draw(plan: dict[str, Any], sources: list[Source], logo: Source,
          origins: list[int] | None = None) -> tuple[Any, dict[str, Any], list[dict[str, str]]]:
    """The deck, its cleaned plan and its pictures. All problems come together: of the fields, and of what does not fit.

    ``origins`` says for each slide which change it comes from, or 0.
    """
    plan, problems = check_plan(plan)
    theme = Theme.of(plan["theme"])
    prs = empty_deck(theme, plan["title"])
    layouts = {layout.name: layout for layout in prs.slide_layouts}
    pictures: list[dict[str, str]] = []
    logos: dict[str, str] = {}

    def picture(name: str, source: Source) -> bytes:
        return (logo if name == theme.image_path else source)(name)

    for number, (slide, source) in enumerate(zip(plan["slides"], sources), 1):
        if number in problems:
            continue
        element, found = ELEMENTS[slide["type"]], []
        look = LAYOUTS[kind := element.layout if isinstance(element.layout, str) else element.layout(theme, slide)]
        drawn = prs.slides.add_slide(layouts[kind])
        canvas = Canvas(drawn, theme, plan["language"], lambda name, source=source: picture(name, source), found.append)
        canvas.title(slide["title"], *look.sizes, on=getattr(theme, look.panel or look.ground), low=look.low)
        element.draw(canvas, slide)
        drawn.notes_slide.notes_text_frame.text = slide["notes"]
        if look.numbered:
            drawn.shapes._spTree.append(number_shape(drawn.shapes._next_shape_id))
        logos.update({name: mark for name, mark in canvas.used.items() if name == theme.image_path})
        pictures.append(canvas.used)
        for sentence in found:  # what is wrong with the theme is said once, not on every slide
            at = 0 if sentence.startswith('"theme ') or theme.image_path and f'"{theme.image_path}"' in sentence else number
            if sentence not in problems.setdefault(at, []):
                problems[at].append(sentence)
    if theme.image_path and theme.image_path not in logos and 0 not in problems:
        problems[0] = ['"theme image_path" is the logo of the cover, and this deck has no cover. Leave it out or add one.']
    # The backend finds the slide in the call of the model by these words.
    change = {number: f", change {origin} slide" for number, origin in enumerate(origins or (), 1) if origin}
    said = [f"{f'Slide {number} ({plan['slides'][number - 1]['type']}){change.get(number, '')}' if number else 'Deck'}: {sentence}"
            for number in sorted(problems) for sentence in problems[number]]
    if said:
        more = [f"... and {len(said) - _MOST_PROBLEMS} more."] if len(said) > _MOST_PROBLEMS else []
        raise DeckError("\n".join(said[:_MOST_PROBLEMS] + more))
    return prs, plan, [*pictures, logos]


# -- changes --------------------------------------------------------------------------------------------------------


class _Whole:
    """A slide or a theme, which is checked when the deck is drawn."""

    def __init__(self, what: str, optional: bool = False):
        self.what, self.optional = what, optional

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        return value if isinstance(value, dict) else report(f'"{name}" must be {self.what}.')

    def describe(self) -> str:
        return f" ({self.what})"


_SLIDE, _NUMBER = _Whole("a whole slide as in design_presentation"), Number(lowest=1, highest=MAX_SLIDES)
ACTIONS = {
    "replace": Fields({"number": _NUMBER, "slide": _SLIDE}),
    "insert": Fields({"after": Number(lowest=0, highest=MAX_SLIDES), "slide": _SLIDE}),
    "delete": Fields({"number": _NUMBER}),
    "move": Fields({"number": _NUMBER, "to": _NUMBER}),
    "set": Fields({
        "title": Text(120, optional=True),
        "theme": _Whole("an object with only what changes; null takes one out", optional=True)}),
}


def describe_changes() -> str:
    return "\n".join(f'- {{"action": "{name}", {describe_fields(fields.fields)}}}' for name, fields in ACTIONS.items())


@dataclass
class _Entry:
    slide: Any
    source: Source
    at: tuple[int, int, int]  # sorts the slides: the old number, before or after it, the order of the changes
    change: int = 0  # the one that gave the slide


def _changed(prs: Any, stored: store.Stored, changes: list[Any]) -> tuple[dict[str, Any], list[Source], Source, list[int]]:
    old, problems = stored.plan["slides"], []
    entries: dict[int, _Entry] = {
        number: _Entry(slide, store.pictures_of(prs, names), (number, 0, 0))
        for number, (slide, names) in enumerate(zip(old, stored.pictures), 1)}
    added: list[_Entry] = []
    touched: dict[int, set[str]] = {}
    title, theme, chosen = stored.plan.get("title"), dict(stored.plan.get("theme") or {}), {}
    logo = store.pictures_of(prs, stored.pictures[-1])

    def either(names: dict[str, str]) -> Source:
        """A new slide names files of the workdir. It may also keep a picture of the slide that it replaces."""
        def source(name: str) -> bytes:
            try:
                return from_workdir(name)
            except PictureError:
                try:
                    return store.pictures_of(prs, names)(name)
                except PictureError:
                    pass
                raise
        return source

    if not isinstance(changes, list) or not changes:
        raise DeckError('"changes" must be a list with at least one change.')
    every = {name: mark for names in stored.pictures for name, mark in names.items()}
    for order, change in enumerate(changes, 1):
        report = lambda sentence, order=order: problems.append(f"Change {order}: {sentence}")  # noqa: E731
        action = change.get("action") if isinstance(change, dict) else None
        if not isinstance(action, str) or action not in ACTIONS:
            report(f'the "action" must be one of: {", ".join(ACTIONS)}.')
            continue
        before = len(problems)
        fields = ACTIONS[action].clean({k: v for k, v in change.items() if k != "action"}, "", report) or {}
        for key in ("number", "after", "to"):
            number = fields.get(key)
            if number is not None and not (isinstance(number, int) and (key == "after" and number == 0 or number in entries)):
                report(f'there is no slide {number}. The deck has {len(old)}.')
        number = fields.get("number", 0)
        earlier = touched.setdefault(number, set())
        if number and earlier and {action, *earlier} != {"replace", "move"}:  # any other pair would lose one of the two
            report(f"slide {number} is already changed by an earlier change of this call.")
        earlier.add(action)
        if len(problems) > before:
            continue
        if action == "replace":
            entries[number].slide, entries[number].source = fields["slide"], either(stored.pictures[number - 1])
            entries[number].change = order
        elif action == "insert":
            added.append(_Entry(fields["slide"], either(every), (fields["after"], 1, order), order))
        elif action == "delete":
            entries[number].slide = None
        elif action == "move":
            entries[number].at = (fields["to"], -1 if fields["to"] < number else 1, order)
        else:
            title = fields.get("title", title)
            given = fields.get("theme", {})
            chosen |= given
            if given.get("image_path"):
                logo = either(stored.pictures[-1])
            theme = {key: value for key, value in {**theme, **given}.items() if value is not None}
    if problems:
        raise DeckError("\n".join(problems))
    kept = sorted((entry for entry in [*entries.values(), *added] if entry.slide is not None), key=lambda entry: entry.at)
    if kept:
        kept[0].slide = set_illustration(chosen, kept[0].slide)
    plan = {**stored.plan, "title": title, "theme": theme, "slides": [entry.slide for entry in kept]}
    return plan, [entry.source for entry in kept], logo, [entry.change for entry in kept]
