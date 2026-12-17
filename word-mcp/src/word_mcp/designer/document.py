"""Makes, reads and changes a designed document. Every answer is a text for the model."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from typing import Any

from docx import Document

from word_mcp.designer import store
from word_mcp.designer.fields import Choice, Fields, Number, Report, Text, describe_fields
from word_mcp.designer.look import PAGES
from word_mcp.designer.parts import PARTS
from word_mcp.designer.pictures import PictureError, Source, from_workdir
from word_mcp.designer.plan import MAX_PARTS, check_plan
from word_mcp.designer.theme import Theme, set_illustration
from word_mcp.designer.writer import Writer
from word_mcp.utils import check_package, sanitize_filename, workdir_path

_MOST_PROBLEMS = 40
_OTHER_TOOLS = "Use the other tools of this service for this file, beginning with summarize_structure_for_agent."


class DocumentError(ValueError):
    """A sentence for the model."""


def design_document(filename: str, title: str, language: str, parts: list[Any], theme: dict | None = None,
                    page_size: str = "A4") -> str:
    try:
        name = _name(filename)
        _keep_work(name)
        plan = {"title": title, "language": language, "page_size": page_size, "theme": theme, "parts": parts}
        sources = [from_workdir] * (len(parts) if isinstance(parts, list) else 0)
        return _make(name, plan, sources, from_workdir)
    except DocumentError as exc:
        return f"The document was not made. Correct this and call design_document again with the whole plan:\n{exc}"


def read_document_plan(filename: str) -> str:
    try:
        _, stored, changed = _open(_name(filename))
    except DocumentError as exc:
        return str(exc)
    plan = stored.plan
    told = {**{key: plan.get(key) for key in ("title", "language", "page_size", "theme")},
            "parts": {str(number): part for number, part in enumerate(plan["parts"], 1)}}
    answer = json.dumps(told, ensure_ascii=False)
    if changed:
        answer += f"\nSomebody changed {changed} by hand since, so revise_document refuses this file. {_OTHER_TOOLS}"
    return answer


def revise_document(filename: str, changes: list[Any]) -> str:
    numbers = "they were before this call"
    try:
        name = _name(filename)
        doc, stored, changed = _open(name)
        if changed:
            raise DocumentError(f"Somebody changed {changed} by hand since the document was made, and drawing it again would "
                                f"lose that. {_OTHER_TOOLS}")
        plan, sources, logo = _changed(doc, stored, changes)
        numbers = "they would be after the changes"
        return _make(name, plan, sources, logo)
    except DocumentError as exc:
        return f"Nothing was changed. Parts are numbered as {numbers}.\n{exc}"


# -- the file -------------------------------------------------------------------------------------------------------


def _name(filename: str) -> str:
    try:
        return sanitize_filename(filename)
    except ValueError as exc:
        raise DocumentError(f"{exc}.") from exc


def _open(name: str) -> tuple[Any, store.Stored, str | None]:
    """The file, its plan, and what somebody changed by hand since."""
    path = workdir_path(name)
    if not os.path.isfile(path) or os.path.islink(path):
        raise DocumentError(f'There is no file "{name}".')
    try:
        check_package(path)
    except ValueError as exc:
        raise DocumentError(f"{exc}.") from exc
    try:
        doc = Document(path)
        stored = store.get(doc)
        changed = store.changed_parts(doc, stored) if stored else None
    except Exception as exc:  # a broken file fails in many ways
        raise DocumentError(f'"{name}" cannot be opened as a Word file.') from exc
    if not stored:
        raise DocumentError(f'"{name}" holds no plan: design_document did not make it. {_OTHER_TOOLS}')
    return doc, stored, changed


def _keep_work(name: str) -> None:
    """A new document only takes the place of one that we made, and that nobody touched."""
    if not os.path.lexists(workdir_path(name)):
        return
    try:
        _, _, changed = _open(name)
    except DocumentError as exc:
        raise DocumentError(f'There is already a "{name}" that design_document did not make. A new document with this name would lose '
                            "it. Use another filename.") from exc
    if changed:
        raise DocumentError(f'There is already a "{name}", in which somebody changed {changed} by hand. A new document with this '
                            "name would lose that. Use another filename.")


def _make(name: str, plan: dict[str, Any], sources: list[Source], logo: Source) -> str:
    writer, plan, pictures = _draw(plan, sources, logo)
    doc = writer.doc
    store.put(doc, plan, pictures, writer.ends)
    unfinished = workdir_path(f".{uuid.uuid4().hex}.part")
    try:
        doc.save(unfinished)
        os.replace(unfinished, workdir_path(name))
    finally:
        if os.path.exists(unfinished):
            os.unlink(unfinished)
    pages = writer.flow.page
    outline = "\n".join(f"{number}. {part['type']}" + (f": {part['text']}" if part["type"] == "heading" else "")
                        for number, part in enumerate(plan["parts"], 1))
    return (f'"{name}" is ready, with about {pages} page{"s" * (pages > 1)} and these parts:\n{outline}\n'
            "Give the user a download link for this file.")


# -- drawing --------------------------------------------------------------------------------------------------------


def _draw(plan: dict[str, Any], sources: list[Source], logo: Source) -> tuple[Writer, dict[str, Any], list[dict[str, str]]]:
    """The document, its cleaned plan and its pictures. All problems come together: of the fields, and of what is drawn."""
    plan, problems = check_plan(plan)
    theme, parts = Theme.of(plan["theme"]), plan["parts"]
    found: list[str] = []
    heads = [(part["text"], part.get("level", 1)) for part in parts if part["type"] == "heading" and part.get("text")]
    writer = Writer(theme, plan["language"], plan["title"], plan["page_size"], heads,
                    any(part["type"] == "contents" for part in parts), logo, found.append)
    pictures: list[dict[str, str]] = []
    logos: dict[str, str] = {}
    if theme.image_path:
        writer.load(theme.image_path)
        if found:
            problems.setdefault(0, []).extend(found)
        logos = dict(writer.used)
    for number, (part, source) in enumerate(zip(parts, sources), 1):
        if number in problems:
            continue
        found.clear()
        writer.used = {}
        writer.pictures = lambda name, source=source: (logo if name == theme.image_path else source)(name)
        PARTS[part["type"]].draw(writer, part)
        writer.ends.append(len(writer.doc.element.body) - 1)
        pictures.append(writer.used)
        own = [sentence for sentence in found if not (theme.image_path and f'"{theme.image_path}"' in sentence)]
        if own:
            problems[number] = list(dict.fromkeys(own))
    said = [f"{f'Part {number} ({parts[number - 1]['type']})' if number else 'Document'}: {sentence}"
            for number in sorted(problems) for sentence in problems[number]]
    if said:
        more = [f"... and {len(said) - _MOST_PROBLEMS} more."] if len(said) > _MOST_PROBLEMS else []
        raise DocumentError("\n".join(said[:_MOST_PROBLEMS] + more))
    writer.finish()
    writer.running(parts[0]["type"])
    return writer, plan, [*pictures, logos]


# -- changes --------------------------------------------------------------------------------------------------------


class _Whole:
    """A part or a theme, which is checked when the document is drawn."""

    def __init__(self, what: str, optional: bool = False):
        self.what, self.optional = what, optional

    def clean(self, value: Any, name: str, report: Report) -> dict | None:
        return value if isinstance(value, dict) else report(f'"{name}" must be {self.what}.')

    def describe(self) -> str:
        return f" ({self.what})"


_PART, _NUMBER = _Whole("a whole part as in design_document"), Number(lowest=1, highest=MAX_PARTS)
ACTIONS = {
    "replace": Fields({"number": _NUMBER, "part": _PART}),
    "insert": Fields({"after": Number(lowest=0, highest=MAX_PARTS), "part": _PART}),
    "delete": Fields({"number": _NUMBER}),
    "move": Fields({"number": _NUMBER, "to": _NUMBER}),
    "set": Fields({
        "title": Text(100, optional=True), "page_size": Choice(tuple(PAGES), optional=True),
        "theme": _Whole("an object with only what changes; null takes one out", optional=True)}),
}


def describe_changes() -> str:
    return "\n".join(f'- {{"action": "{name}", {describe_fields(fields.fields)}}}' for name, fields in ACTIONS.items())


@dataclass
class _Entry:
    part: Any
    source: Source
    at: tuple[int, int, int]  # sorts the parts: the old number, before or after it, the order of the changes


def _changed(doc: Any, stored: store.Stored, changes: list[Any]) -> tuple[dict[str, Any], list[Source], Source]:
    old, problems = stored.plan["parts"], []
    entries: dict[int, _Entry] = {
        number: _Entry(part, store.pictures_of(doc, names), (number, 0, 0))
        for number, (part, names) in enumerate(zip(old, stored.pictures), 1)}
    added: list[_Entry] = []
    touched: dict[int, set[str]] = {}
    title, theme, chosen = stored.plan.get("title"), dict(stored.plan.get("theme") or {}), {}
    page_size = stored.plan.get("page_size")
    logo = store.pictures_of(doc, stored.pictures[-1])

    def either(names: dict[str, str]) -> Source:
        """A new part names files of the workdir. It may also keep a picture of the part that it replaces."""
        def source(name: str) -> bytes:
            try:
                return from_workdir(name)
            except PictureError:
                try:
                    return store.pictures_of(doc, names)(name)
                except PictureError:
                    pass
                raise
        return source

    if not isinstance(changes, list) or not changes:
        raise DocumentError('"changes" must be a list with at least one change.')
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
                report(f'there is no part {number}. The document has {len(old)}.')
        number = fields.get("number", 0)
        earlier = touched.setdefault(number, set())
        if number and earlier and {action, *earlier} != {"replace", "move"}:  # any other pair would lose one of the two
            report(f"part {number} is already changed by an earlier change of this call.")
        earlier.add(action)
        if len(problems) > before:
            continue
        if action == "replace":
            entries[number].part, entries[number].source = fields["part"], either(stored.pictures[number - 1])
        elif action == "insert":
            added.append(_Entry(fields["part"], either(every), (fields["after"], 1, order)))
        elif action == "delete":
            entries[number].part = None
        elif action == "move":
            entries[number].at = (fields["to"], -1 if fields["to"] < number else 1, order)
        else:
            title, page_size = fields.get("title", title), fields.get("page_size", page_size)
            given = fields.get("theme", {})
            chosen |= given
            if given.get("image_path"):
                logo = either(stored.pictures[-1])
            theme = {key: value for key, value in {**theme, **given}.items() if value is not None}
    if problems:
        raise DocumentError("\n".join(problems))
    kept = sorted((entry for entry in [*entries.values(), *added] if entry.part is not None), key=lambda entry: entry.at)
    if kept:
        kept[0].part = set_illustration(chosen, kept[0].part)
    plan = {**stored.plan, "title": title, "page_size": page_size, "theme": theme, "parts": [entry.part for entry in kept]}
    return plan, [entry.source for entry in kept], logo
