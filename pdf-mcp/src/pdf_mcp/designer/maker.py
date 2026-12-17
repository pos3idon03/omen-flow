"""Makes, reads and changes a designed PDF. Every answer is a text for the model."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from typing import Any

import anyio
import anyio.to_thread
from pypdf import PdfReader

from pdf_mcp.designer import store
from pdf_mcp.designer.fields import Choice, Fields, Number, Report, Text, describe_fields
from pdf_mcp.designer.layout import PAPERS, Layout, document
from pdf_mcp.designer.pictures import PictureError, Pictures, Source, from_workdir
from pdf_mcp.designer.plan import FORMATS, MAX_PAGES, check_plan
from pdf_mcp.designer.printing import PrintError, to_pdf
from pdf_mcp.designer.theme import Theme, set_illustration
from pdf_mcp.utils import sanitize_filename, workdir_path

_MOST_PROBLEMS = 40
_LARGEST_FILE = 100 * 1024 * 1024
_FEW = anyio.CapacityLimiter(4)  # files drawn or read at once: each takes much memory. Waiting for Gotenberg does not count


class PlanError(ValueError):
    """A sentence for the model."""


async def design_pdf(filename: str, title: str, language: str, pages: list[Any], theme: dict | None = None,
                     format: str = "brochure", paper: str = "A4") -> str:
    try:
        name = _name(filename)
        await anyio.to_thread.run_sync(_keep_work, name, limiter=_FEW)
        plan = {"title": title, "language": language, "format": format, "paper": paper, "theme": theme, "pages": pages}
        return await _make(name, plan, from_workdir)
    except PlanError as exc:
        return f"The PDF was not made. Correct this and call design_pdf again with the whole plan:\n{exc}"
    except PrintError as exc:
        return f"The PDF was not made. {exc}"


async def read_pdf_plan(filename: str) -> str:
    return await anyio.to_thread.run_sync(_read, filename, limiter=_FEW)


def _read(filename: str) -> str:
    try:
        stored, changed = _open(_name(filename))
    except PlanError as exc:
        return str(exc)
    plan = stored.plan
    told = {**{key: plan.get(key) for key in ("title", "language", "format", "paper", "theme")},
            "pages": {str(number): page for number, page in enumerate(plan["pages"], 1)}}
    answer = json.dumps(told, ensure_ascii=False)
    if changed:
        answer += (f"\nSomebody changed {changed} with another program since, so revise_pdf refuses this file. Make a new one with "
                   "design_pdf under another filename.")
    return answer


async def revise_pdf(filename: str, changes: list[Any]) -> str:
    numbers = "they were before this call"
    try:
        name = _name(filename)
        plan, source = await anyio.to_thread.run_sync(_revised, name, changes, limiter=_FEW)
        numbers = "they would be after the changes"
        return await _make(name, plan, source)
    except PlanError as exc:
        return f"Nothing was changed. Pages are numbered as {numbers}.\n{exc}"
    except PrintError as exc:
        return f"Nothing was changed. {exc}"


# -- the file -----------------------------------------------------------------------------------------------------------


def _name(filename: str) -> str:
    try:
        return sanitize_filename(filename, allowed_extensions=frozenset({".pdf"}))
    except (ValueError, AttributeError) as exc:
        raise PlanError(f"{exc}.") from exc


def _open(name: str) -> tuple[store.Stored, str | None]:
    """The plan of the file, and what somebody changed by hand since."""
    path = workdir_path(name)
    if not os.path.isfile(path) or os.path.islink(path):
        raise PlanError(f'There is no file "{name}".')
    try:
        if os.path.getsize(path) > _LARGEST_FILE:
            raise ValueError("too large")
        reader = PdfReader(path)
        stored = None if reader.is_encrypted else store.get(reader)
        changed = store.changed_pages(reader, stored) if stored else None  # a broken page shows itself here
    except Exception as exc:  # a broken file fails in many ways
        raise PlanError(f'"{name}" cannot be opened as a PDF file.') from exc
    if not stored:
        raise PlanError(f'"{name}" holds no plan: design_pdf did not make it, or another program removed the plan. It can be read, '
                        "but not changed here. Make a new PDF with design_pdf.")
    return stored, changed


def _keep_work(name: str) -> None:
    """A new PDF only takes the place of one that we made, and that nobody touched."""
    if not os.path.lexists(workdir_path(name)):
        return
    try:
        _, changed = _open(name)
    except PlanError as exc:
        raise PlanError(f'There is already a "{name}" that design_pdf did not make. A new PDF with this name would lose it. Use another '
                        "filename.") from exc
    if changed:
        raise PlanError(f'There is already a "{name}", in which somebody changed {changed} by hand. A new PDF with this '
                        "name would lose that. Use another filename.")


async def _make(name: str, plan: dict[str, Any], source: Source) -> str:
    plan, html, sheets, pictures = await anyio.to_thread.run_sync(_draw, plan, source, limiter=_FEW)
    printed = await to_pdf(html)
    await anyio.to_thread.run_sync(_save, name, printed, plan, pictures, limiter=_FEW)
    titles = "\n".join(f"{number}. {_title(page)}" for number, page in enumerate(plan["pages"], 1))
    chapters = f", from {len(plan['pages'])} chapters" if plan["format"] == "report" else ""
    return (f'"{name}" is ready, with {sheets} page{"s" if sheets > 1 else ""}{chapters}:\n{titles}\n'
            "Give the user a download link for this file.")


def _title(page: dict[str, Any]) -> str:
    return page.get("title") or next((p["title"] for p in page["parts"] if p.get("title")), page["parts"][0]["kind"])


def _save(name: str, printed: bytes, plan: dict[str, Any], pictures: Pictures) -> None:
    whole = store.finish(printed, plan, {name: one.blob for name, one in pictures.found.items()}, plan["theme"].get("contact", ""))
    unfinished = workdir_path(f".{uuid.uuid4().hex}.part")
    try:
        with open(unfinished, "wb") as file:
            file.write(whole)
        os.replace(unfinished, workdir_path(name))
    finally:
        if os.path.exists(unfinished):
            os.unlink(unfinished)


def _draw(plan: dict[str, Any], source: Source) -> tuple[dict[str, Any], str, int, Pictures]:
    """The HTML, with the cleaned plan. All problems come together: of the fields, and of what does not fit."""
    plan, problems = check_plan(plan)
    theme, pictures = Theme.of(plan["theme"]), Pictures(source)
    good = [number not in problems for number in range(1, len(plan["pages"]) + 1)]

    def problem(number: int, sentence: str) -> None:
        # What is wrong with the theme is said once, not on every page.
        at = 0 if sentence.startswith('"theme ') or theme.image_path and f'"{theme.image_path}"' in sentence else number
        if sentence not in problems.setdefault(at, []):
            problems[at].append(sentence)

    sheets = Layout(plan, theme, pictures, problem).pages(good) if any(good) else []
    if theme.image_path and theme.image_path not in pictures.found and not problems:
        problem(0, '"theme image_path" is the logo of a cover or a certificate, and this PDF has none. Leave it out or add one.')
    if any(problems.values()):
        said = [f"{f'Page {number}' if number else 'PDF'}: {sentence}" for number in sorted(problems) for sentence in problems[number]]
        more = [f"... and {len(said) - _MOST_PROBLEMS} more."] if len(said) > _MOST_PROBLEMS else []
        raise PlanError("\n".join(said[:_MOST_PROBLEMS] + more))
    return plan, document(plan, sheets), len(sheets), pictures


# -- changes ------------------------------------------------------------------------------------------------------------


class _Whole:
    """A page or a theme, which is checked when the PDF is drawn."""

    def __init__(self, what: str, optional: bool = False):
        self.what, self.optional = what, optional

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        return value if isinstance(value, dict) else report(f'"{name}" must be {self.what}.')

    def describe(self) -> str:
        return f" ({self.what})"


_PAGE, _NUMBER = _Whole("a whole page as in design_pdf"), Number(lowest=1, highest=MAX_PAGES)
ACTIONS = {
    "replace": Fields({"number": _NUMBER, "page": _PAGE}),
    "insert": Fields({"after": Number(lowest=0, highest=MAX_PAGES), "page": _PAGE}),
    "delete": Fields({"number": _NUMBER}),
    "move": Fields({"number": _NUMBER, "to": _NUMBER}),
    "set": Fields({
        "title": Text(120, optional=True), "format": Choice(tuple(FORMATS), optional=True),
        "paper": Choice(tuple(PAPERS), optional=True),
        "theme": _Whole("an object with only what changes; null takes one out", optional=True)}),
}


def describe_changes() -> str:
    return "\n".join(f'- {{"action": "{name}", {describe_fields(fields.fields)}}}' for name, fields in ACTIONS.items())


@dataclass
class _Entry:
    page: Any
    at: tuple[int, int, int]  # sorts the pages: the old number, before or after it, the order of the changes


def _revised(name: str, changes: list[Any]) -> tuple[dict[str, Any], Source]:
    stored, changed = _open(name)
    if changed:
        raise PlanError(f"Somebody changed {changed} by hand since the PDF was made, and drawing it again would lose that. "
                        "Make a new PDF with design_pdf under another filename.")
    if not isinstance(changes, list) or not changes:
        raise PlanError('"changes" must be a list with at least one change.')
    old, problems = stored.plan["pages"], []
    entries = {number: _Entry(page, (number, 0, 0)) for number, page in enumerate(old, 1)}
    added: list[_Entry] = []
    touched: dict[int, set[str]] = {}
    given: list[Any] = []  # what came with this call, and may name files of the workdir
    rest, chosen = {**stored.plan, "theme": dict(stored.plan.get("theme") or {})}, {}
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
                report(f"there is no page {number}. The plan has {len(old)}.")
        number = fields.get("number", 0)
        earlier = touched.setdefault(number, set())
        if number and earlier and {action, *earlier} != {"replace", "move"}:  # any other pair would lose one of the two
            report(f"page {number} is already changed by an earlier change of this call.")
        earlier.add(action)
        if len(problems) > before:
            continue
        if action == "replace":
            entries[number].page = fields["page"]
        elif action == "insert":
            added.append(_Entry(fields["page"], (fields["after"], 1, order)))
        elif action == "delete":
            entries[number].page = None
        elif action == "move":
            entries[number].at = (fields["to"], -1 if fields["to"] < number else 1, order)
        else:
            theme = {key: value for key, value in {**rest["theme"], **fields.get("theme", {})}.items() if value is not None}
            rest = {**rest, **fields, "theme": theme}
            chosen |= fields.get("theme", {})
        given += [fields.get("page"), fields.get("theme")]
    if problems:
        raise PlanError("\n".join(problems))
    kept = sorted((entry for entry in [*entries.values(), *added] if entry.page is not None), key=lambda entry: entry.at)
    first = kept[0].page if kept else None
    if isinstance(first, dict) and isinstance(first.get("parts"), list) and first["parts"]:
        kept[0].page = {**first, "parts": [set_illustration(chosen, first["parts"][0]), *first["parts"][1:]]}
    held, new = store.pictures_of(stored), _pictures_in(given)

    def source(name: str) -> bytes:
        """Only a page of this call opens files of the workdir. It may also keep a picture of the PDF."""
        if name not in new:
            return held(name)
        try:
            return from_workdir(name)
        except PictureError:
            try:
                return held(name)
            except PictureError:
                pass
            raise
    return {**rest, "pages": [entry.page for entry in kept]}, source


def _pictures_in(value: Any) -> set[str]:
    if isinstance(value, dict):
        own = value.get("image_path")
        return set().union({own.strip()} if isinstance(own, str) else (), *map(_pictures_in, value.values()))
    return set().union(*map(_pictures_in, value)) if isinstance(value, list) else set()
