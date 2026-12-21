"""After a refused file the model sends only what changes, and here that becomes the whole call again.

The refused call is taken from the messages that the model itself was given, so nothing is stored, and a plan is never found
in another conversation. ``made_whole`` puts the whole call in the place of the short one as soon as the model has made it:
the check, the reviewer, the logs and the messages only ever see whole calls. What cannot be used is never run.

Another kind of file needs its tools in ``CORRECTED`` and what its places begin with in ``_BEGINS``, its arguments in
``_HOLD_MORE``, its list of parts in ``_LISTS``, an example in ``_EXAMPLES``, what is a cell in ``_remove``, the words of its
service in ``check._IN_THE_PLAN``, and its instructions changed. As for decks it can also have: how to give a whole part
(``_A_WHOLE_SLIDE``) or several for one (``_is_several``), what its service writes beside a number (``_OF_A_SLIDE``), other ways to
write a place (``_paths``), and which problems are about parts that the call does not hold (``has_places``).
"""

import copy
import json
import re
from collections.abc import Iterable, Iterator
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.features.claims.plans import NO_TEXT
from app.utils.logger import get_logger
from app.utils.tool_outcome import not_allowed, outcome_of

logger = get_logger(__name__)

# The tools whose refused calls can be corrected, and the one that takes the corrections: its ``changes`` can hold any object.
_DECK = "powerpoint_revise_presentation"
CORRECTED = {
    "excel_design_workbook": "excel_revise_workbook", "excel_revise_workbook": "excel_revise_workbook",
    "powerpoint_design_presentation": _DECK, _DECK: _DECK,
}
_PARTS_OF_A_NEW_FILE = {"excel_design_workbook": "sheets", "powerpoint_design_presentation": "slides"}
_EXAMPLES = {
    "excel_design_workbook": "Sheet 1 row 2 place 1, items 1 title", "excel_revise_workbook": "Change 1 block items 1 title",
    "powerpoint_design_presentation": "Slide 2 notes", _DECK: "Change 1 slide notes",
}
_A_WHOLE_SLIDE = {
    "powerpoint_design_presentation": ' The place "Slide 2" alone takes a whole slide, or a list of slides that come in its place.',
    _DECK: ' The place "Change 1 slide" alone takes a whole slide.',
}
# As people call a place, and the argument it is in.
_BEGINS = {"sheet": "sheets", "slide": "slides", "change": "changes", "workbook": "", "deck": ""}
_HOLD_MORE = frozenset({"sheets", "slides", "changes", "theme"})  # the arguments that are a list or an object
_LISTS = {"sheets": "sheet", "slides": "slide", "changes": "change"}  # never replaced as a whole
# What the service says of a slide beside its number: its type, and the change that it comes from.
_OF_A_SLIDE = re.compile(r"^(slide \d+) \([\w -]*\)(?:, (change \d+ slide)\b)?", re.IGNORECASE)
# What only dresses a block or names it: without a text, a list or a table beside it nothing is shown.
_OF_A_BLOCK = NO_TEXT - {"image_path"} | {"title", "note", "name", "columns", "labels", "caption", "source"}
_OF_A_PART = _OF_A_BLOCK | {"subtitle", "notes", "theme"}
_MOST_CORRECTIONS = 100  # in a call. A refusal names at most 40 problems
_MOST_WORK = 100_000  # entries of the plan that are looked at for one call, far less than a second. The largest workbook takes a third
_LONGEST_PLACE = 200  # characters
_ACTION, _WHY = "correct", "not_usable"
_NOTHING = "Nothing was changed. These corrections could not be used:"  # ``tool_outcome`` knows these words
_NO_PLAN = (
    'there is no refused call for this file to correct. Make the whole call again, or use the other actions for a file that is made.'
)
_TOO_MUCH = "they are too many, or the plan is too large or too deeply nested for them. Make the whole call again."
_IN_ONE_CALL = "Send all corrections of this file in one call."
_OTHER_CALL = "There is another call for this file in the same reply, and only that one counts. If it is refused, correct that one."
Path = tuple[str | int, ...]


def how_to_correct(tool_name: str, filename: str) -> str:
    """What the model is told to do after a refusal. Empty when it has to make the whole call again."""
    if tool_name not in CORRECTED:
        return ""
    places = "Each place begins with the number of the change in your call" if "_revise_" in tool_name else "Write each place as below"
    return (
        f"Correct all of them without the whole plan: call {CORRECTED[tool_name]} with filename {json.dumps(filename, ensure_ascii=False)} and "
        f'changes [{{"action": "{_ACTION}", "place": "{_EXAMPLES[tool_name]}", "value": "the whole new text of this place"}}, ...]. {places}, and only '
        'once. "value": null removes the place, also a whole item such as "... items 1".'
        f"{_A_WHOLE_SLIDE.get(tool_name, '')}"
    )


def has_places(tool_name: str, arguments: dict[str, Any], problems: Iterable[str]) -> bool:
    """Whether the call holds all slides that its service names: a new theme can also spoil one that stays as it is.
    Corrections cannot give a new file its slides or sheets when it has none."""
    if parts := _PARTS_OF_A_NEW_FILE.get(tool_name):
        given = _read(arguments.get(parts))
        return isinstance(given, list) and bool(given)
    changes, work = {"changes": _read(arguments.get("changes"))}, _Work()
    try:
        return tool_name != _DECK or all(_paths(changes, line.partition(":")[0], work) for line in problems)
    except (_TooMuch, RecursionError):
        return False


def made_whole(reply: Any, messages: Iterable[Any]) -> Any:
    """``reply``, in which each call with corrections is the whole call that it corrects. ``messages`` are those before it."""
    if not isinstance(reply, AIMessage) or not any(map(_is_correction, reply.tool_calls)):
        return reply
    messages = list(messages)
    others = {_file(call) for call in reply.tool_calls if call["name"] in CORRECTED and not _is_correction(call)}
    corrected: set[str] = set()
    calls = []
    for call in reply.tool_calls:
        if _is_correction(call):
            # All calls of a reply go on from the same plan and write the same file: one would undo the other.
            why = _OTHER_CALL if _file(call) in others else _IN_ONE_CALL if _file(call) in corrected else ""
            corrected.add(_file(call))
            call = _not_usable(call, why) if why else _whole(call, messages)
        calls.append(call)
    changed = {call["id"] for call in reply.tool_calls if _is_correction(call)}
    # The calls as the vendor sent them would be sent again, and a signature of Gemini belongs to what it has signed.
    extra = {key: value for key, value in reply.additional_kwargs.items() if key not in ("tool_calls", "function_call")}
    for key, value in extra.items():
        if key.endswith("_thought_signatures__") and isinstance(value, dict):
            extra[key] = {call_id: sign for call_id, sign in value.items() if call_id not in changed}
    return reply.model_copy(update={"tool_calls": calls, "additional_kwargs": extra})


def why_not_usable(tool_name: str, arguments: dict[str, Any]) -> str:
    """For the model, when these arguments are corrections that did not become a whole call. Such a call must not run."""
    if not _is_correction({"name": tool_name, "args": arguments}):
        return ""
    if _WHY not in arguments:
        logger.warning("Corrections for '%s' came without ``made_whole``: a loop of an agent has left it out", tool_name)
    return f"{_NOTHING} {' '.join(str(arguments.get(_WHY) or _NO_PLAN).split())}"


def _is_correction(call: dict[str, Any]) -> bool:
    changes = _read((call.get("args") or {}).get("changes")) if call.get("name") in CORRECTED else None
    return isinstance(changes, list) and any(isinstance(change, dict) and change.get("action") == _ACTION for change in changes)


def _whole(call: dict[str, Any], messages: list[Any]) -> dict[str, Any]:
    given = call["args"]
    refused = _refused_call(_file(call), messages)
    if not refused:
        return _not_usable(call, _NO_PLAN)
    name, arguments, answer = refused
    arguments = {key: _read(value) if key in _HOLD_MORE else value for key, value in arguments.items()}
    try:
        whole, wrong = _corrected(arguments, _read(given["changes"]), answer)
    except (_TooMuch, RecursionError):
        return _not_usable(call, _TOO_MUCH)
    return _not_usable(call, " ".join(wrong[:20])) if wrong else {**call, "name": name, "args": whole}


def _not_usable(call: dict[str, Any], why: str) -> dict[str, Any]:
    return {**call, "args": {**call["args"], _WHY: why}}


def _file(call: dict[str, Any]) -> str:
    return " ".join(str((call.get("args") or {}).get("filename")).split())


def _refused_call(filename: str, messages: list[Any]) -> tuple[str, dict[str, Any], str] | None:
    """The last call for this file, when it was refused, and what it was told. Corrections that were not usable do not count."""
    answers = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    for message in reversed(messages):
        for call in reversed(message.tool_calls if isinstance(message, AIMessage) else []):
            if call["name"] not in CORRECTED or _file(call) != filename or _is_correction(call):
                continue
            answer = answers.get(call["id"])
            if answer is None or outcome_of(answer) != "nothing" or not_allowed(answer):
                return None
            return call["name"], call["args"], str(answer.content)
    return None


def _corrected(arguments: dict[str, Any], changes: list[Any], answer: str) -> tuple[dict[str, Any], list[str]]:
    """The arguments with all corrections in them, or what is wrong with these. All places mean the plan as it was."""
    found: dict[Path, Any] = {}
    wrong: list[str] = []
    work = _Work()
    if len(changes) > _MOST_CORRECTIONS:
        raise _TooMuch
    for change in changes:
        if not isinstance(change, dict) or change.get("action") != _ACTION:
            wrong.append(f'Send "{_ACTION}" alone, without other actions.')
            continue
        place = " ".join(str(change.get("place") or "").split())[:_LONGEST_PLACE]
        paths = _paths(arguments, place, work) or _missing(arguments, place, answer, work)
        if len(paths) != 1 or paths == {()}:
            wrong.append(f'The place "{place}" fits {len(paths)} things. Write it with numbers.' if len(paths) > 1 else
                         f'There is no place "{place}" in the refused call.{_by_change(arguments, place)}')
        elif what := next((_LISTS[path[0]] for path in paths if len(path) == 1 and path[0] in _LISTS), ""):
            wrong.append(f'"{place}" is all of them. Give the number of the {what}.')
        elif "value" not in change:
            wrong.append(f'"{place}" has no "value". Give the new one, or null to remove it.')
        elif clash := next((path for path in found for [new] in [paths] if path[:len(new)] == new[:len(path)]), None):
            wrong.append(f'"{place}" is in the same place as another correction ({" ".join(map(_said, clash))}). Give only one of them.')
        elif whole := _would_be_lost(arguments, *paths, change["value"]):
            wrong.append(f'"{place}" holds {whole}. Give the place of one of them, or all of it.')
        else:
            [path] = paths
            found[path] = change["value"]
    if wrong:
        return arguments, list(dict.fromkeys(wrong))
    whole = copy.deepcopy(arguments)
    for path, value in found.items():
        if value is not None and not _is_several(path, value):
            _set(whole, path, value)
    parts, touched = _parts(whole), set()
    for path in sorted((path for path, value in found.items() if value is None or _is_several(path, value)), reverse=True):
        if found[path] is None:  # the last first: numbers move
            touched.add(id(_at(whole, path[:-1])))
            _remove(whole, path)
        else:
            whole["slides"][path[1]:path[1] + 1] = _read(found[path])
    for name, part, frame in parts if touched else ():
        if _without_what_is_empty(part, touched) and frame.issuperset(part):
            wrong.append(f'{name} would have nothing left to show. Give it something new, or remove all of it with "value": null.')
    wrong += [f"No {one} would be left." for key, one in _LISTS.items() if whole.get(key) == [] != arguments[key]]
    return (arguments, wrong) if wrong else (whole, [])


def _parts(whole: dict[str, Any]) -> list[tuple[str, dict[str, Any], frozenset[str]]]:
    """The sheets or slides, as a place calls them, and what each can have without showing anything. Those of changes too."""
    found = [(f"{one.capitalize()} {at}", part, _OF_A_PART) for key, one in _LISTS.items() if key != "changes"
             for at, part in enumerate(whole.get(key) if isinstance(whole.get(key), list) else (), 1)]
    for at, change in enumerate(whole.get("changes") if isinstance(whole.get("changes"), list) else (), 1):
        found += [(f"Change {at} {key}", change[key], frame) for key, frame in (
            ("sheet", _OF_A_PART), ("slide", _OF_A_PART), ("block", _OF_A_BLOCK)) if isinstance(change, dict) and key in change]
    return [one for one in found if isinstance(one[1], dict)]


def _without_what_is_empty(value: Any, touched: set[int]) -> bool:
    """Takes out each list and object in it of which the corrections left nothing. Whether one was, or a block lost its text."""
    lost = False
    for key, inner in reversed(list(value.items() if isinstance(value, dict) else enumerate(value))):
        if isinstance(inner, (dict, list)) and (_without_what_is_empty(inner, touched) or id(inner) in touched) and (
                not inner or isinstance(inner, dict) and _OF_A_BLOCK.issuperset(inner) and "kind" in inner):
            del value[key]
            lost = True
    return lost or id(value) in touched and isinstance(value, dict) and "kind" in value


def _paths(arguments: dict[str, Any], place: str, work: "_Work") -> set[Path]:
    """Every path that this place can mean, also as the service names a slide and the deck."""
    place = _OF_A_SLIDE.sub(lambda found: found[2] or found[1], place)
    first, _, rest = _plain(place).partition(" ")
    changes = arguments.get("changes")
    if first != "deck" or not isinstance(changes, list):
        return _find(arguments, _plain_place(place), work)
    return {  # the title and the theme of a deck that is changed
        ("changes", at, *path) for at, change in enumerate(changes) if isinstance(change, dict) and change.get("action") == "set"
        for path in _find(change, rest, work)
    }


def _by_change(arguments: dict[str, Any], place: str) -> str:
    """How to write it, for a slide that is named by its number in a deck that is changed."""
    return f' Write it with the number of the change, such as "{_EXAMPLES[_DECK]}".' if (
        "changes" in arguments and _plain(place).startswith("slide ")) else ""


def _find(plan: Any, words: str, work: "_Work") -> set[Path]:
    """Every path that these words can mean. Each step is taken once, as a plan can be made in which very many ways meet."""
    found: set[Path] = set()
    steps: list[tuple[Path, Any, str]] = [((), plan, words)]
    known = {((), words)}
    while steps:
        path, value, words = steps.pop()
        if not words:
            found.add(path)
            continue
        if isinstance(value, dict):
            words = re.sub(r"^row (\d+) place (\d+)\b", r"rows \1 \2", words)  # as ``plans`` says it
        for key, names in _entries(value):
            work.one_more()
            for name in names:
                if name and f"{words} ".startswith(f"{name} "):
                    step = ((*path, key), words[len(name):].strip())
                    if step not in known:
                        known.add(step)
                        steps.append((step[0], value[key], step[1]))
    return found


def _entries(value: Any) -> Iterator[tuple[str | int, set[str]]]:
    """The keys of an object, or the entries of a list, with what a place calls them: a number, and also a name if there is one."""
    if isinstance(value, dict):
        yield from ((key, {_short(key)}) for key in value)
    elif isinstance(value, list):
        for at, entry in enumerate(value):
            name = _short(entry.get("name")) if isinstance(entry, dict) else ""
            yield at, {str(at + 1), name, f"{at + 1} {name}".strip()}


def _short(name: Any) -> str:
    """Empty for one that no place can hold: it would only take time."""
    return _plain(name) if isinstance(name, (str, int)) and len(str(name)) <= _LONGEST_PLACE else ""


class _TooMuch(Exception):
    """These corrections would hold up everybody, as they are worked out in the event loop."""


class _Work:
    def __init__(self) -> None:
        self.left = _MOST_WORK

    def one_more(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise _TooMuch


def _missing(arguments: dict[str, Any], place: str, answer: str, work: _Work) -> set[Path]:
    """The place of a field that the refusal calls missing. Any other that is not there is a mistake."""
    key = re.search(r"\w*$", place.rstrip("\"'. "))[0]
    if not key or key not in {said.split()[-1] for said in re.findall(r'"([^"\n]*\w)" is missing', answer)}:
        return set()
    holders = _paths(arguments, place.rstrip("\"'. ").removesuffix(key), work)
    return {(*path, key) for path in holders if isinstance(_at(arguments, path), dict)}


def _would_be_lost(arguments: dict[str, Any], path: Path, value: Any) -> str:
    """What stands there, when a single text would take the place of many: the service names a column whose formula is wrong."""
    holder, key = _at(arguments, path[:-1]), path[-1]
    before = holder[key] if isinstance(holder, list) else holder.get(key)
    if value is None or not isinstance(before, (dict, list)) or isinstance(_read(value), type(before)) or _is_several(path, value):
        return ""
    return f"the fields {', '.join(list(before)[:20])}" if isinstance(before, dict) else "a list"


def _is_several(path: Path, value: Any) -> bool:
    """Whether a slide of a new deck becomes more than one."""
    slides = _read(value)
    return len(path) == 2 and path[0] == "slides" and isinstance(slides, list) and bool(slides) and all(isinstance(s, dict) for s in slides)


def _at(value: Any, path: Path) -> Any:
    for key in path:
        value = value[key]
    return value


def _set(whole: dict[str, Any], path: Path, value: Any) -> None:
    holder, key = _at(whole, path[:-1]), path[-1]
    before = holder[key] if isinstance(holder, list) else holder.get(key)
    holder[key] = _read(value) if isinstance(before, (dict, list)) else value  # some models give an object as a text


def _remove(whole: dict[str, Any], path: Path) -> None:
    holder, key = _at(whole, path[:-1]), path[-1]
    if len(path) > 2 and (path[-3] == "rows" or path[-2] == "values") and not isinstance(holder[key], dict):
        # A cell of a table: without it the others would move. On a slide an empty one is written so.
        holder[key] = "-" if isinstance(holder, list) and {"slides", "slide"} & {*path} else None
        return
    del holder[key]


def _read(value: Any) -> Any:
    """A list or an object, also when the model gave it as a text with JSON."""
    if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            pass
    return value


def _plain(words: Any) -> str:
    """Only letters and numbers, as places are written with different signs between them."""
    return " ".join(re.findall(r"[^\W_]+", str(words or "").casefold()))


def _plain_place(place: str) -> str:
    first, _, rest = _plain(place).partition(" ")
    return f"{_BEGINS.get(first, first)} {rest}".strip()


def _said(key: str | int) -> str:
    return str(key + 1) if isinstance(key, int) else key
