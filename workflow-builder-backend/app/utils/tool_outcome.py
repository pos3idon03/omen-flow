"""What is known about a call of a tool: it has done its work, it has done nothing, or nobody knows.

Whoever makes the result knows it best, and marks it there (``outcome``). Whatever can start an agent or a tool
again asks here first: what may have been done must not be done twice. An error means that nothing was done only
when that is certain.
"""

import ast
import json
import re
from collections.abc import Iterable
from typing import Any, Literal

from langchain_core.messages import AIMessage, ToolMessage

from app.utils.errors import is_refused
from app.utils.llm_content import extract_text_content
from app.utils.tool_classifier import READ_KEYWORDS, READ_ONLY_TOOLS, WRITE_KEYWORDS, is_write_tool

NOT_KNOWN = "It is not known whether this was done:"
# For the model, after a write.
MAY_BE_DONE = (
    "It is not known whether this was done: it may have been done before the error. Do not call it again before you have "
    "checked, with a tool that only reads if you have one. If you cannot check it, say in your answer that it is not known."
)
# The marks of a result, in its ``additional_kwargs``.
OUTCOME = "outcome"  # "nothing" or "unknown". Older conversations have ``did_not_run`` for it, True or False
# It works only on files and notes of the agent itself. A document tool has it only when it failed: one that has made a
# document has done something for the person, which a second attempt would do twice.
OWN_FILES = "own_files"
ONLY_READS = "only_reads"  # the names of the tools in this result of which their server says so, see ``only_reads``
DOUBTS_INSIDE = "doubts_inside"  # the tools of a subagent of which nobody knows whether they did their work

NO_SUCH_FILE = "Error: There is no file "  # so begins what a link tool says when nobody has made the file
NOTHING_DONE = "Nothing was done."  # so begins what a connected app says when it was refused before
UNKNOWN_TOOL = "unknown_tool"  # the mark of ``unknown_tool_answer``
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

# Their names do not say that they only read, or write only notes and files of the agent itself.
_CHANGE_NOTHING = frozenset({
    "markitdown_convert_to_markdown", "scrape_url", "calculator", "web_crawl", "load_document",
    "write_scratchpad", "sandbox_write_file", "sandbox_export_file",
}).union(*READ_ONLY_TOOLS.values())

# As the library and as Tavily's MCP server call them. That of the server can have the prefix twice.
_TAVILY = frozenset(
    prefix + name for prefix in ("tavily_", "tavily_tavily_") for name in ("search", "extract", "crawl", "map", "research")
)
_WRITE_WORDS = frozenset(WRITE_KEYWORDS) | {"replace", "checkout", "mark", "subscribe", "unsubscribe"}
# Two tools of Notion that only read, whatever stands before them.
_NOTION = ("_api_post_search", "_api_post_database_query")
# Also the names of things, so that after a word of reading they are what is read. Not after "list", which can be one too.
_ALSO_THINGS = frozenset({
    "post", "comment", "run", "draft", "label", "star", "share", "invite", "set", "trigger", "transfer", "reply", "tweet",
    "update", "patch", "trash", "upload", "archive", "forward", "close", "move", "put", "checkout",
})
_READ_VERBS = frozenset(READ_KEYWORDS) - {"list", "check", "view", "is", "has"}

# As text, or as the beginning of JSON that was cut off. "Errors: 0." says that there is none.
_AN_ERROR = re.compile(
    r"""[\s{\["']*errors?\b(?!["']?\s*[:=]\s*(?:0|none|null|false|no|\[\s*\]|\{\s*\}|""|'')\s*(?:$|[.,;}\n]))""", re.IGNORECASE,
)

# What stands before an error, from whoever passed it on.
_PASSED_ON = re.compile(
    r"""\s*(?:error:|error (?:executing|calling) (?:tool )?["']?[\w.:-]+["']?:)\s*""", re.IGNORECASE,
)
# A whole error from before any work. Anything more in the text, and it may be about something after the action.
_REFUSED = re.compile(
    r"""
      \d+\ validation\ errors?\ for\ (?:\w*Arguments\b|call\[[\w.:-]+\]) .*   # as our servers check what they get
    | input\ validation\ error\b .*
    | (?:mcp\ error\ -32602:\ )?(?:input\ validation\ error:\ )?invalid\ arguments\ for\ tool\ [\w.:-]+: .*
    | invalid_auth | not_authed                                              # Slack
    | error\ invoking\ tool\ ["'][\w.:-]+["']\ with\ kwargs\ .*               # LangGraph, when the schema does not fit
    | ["']?[\w.:-]+["']?\ is\ not\ a\ valid\ tool\b .*
    | unknown\ tool:?\ ["']?[\w.:-]+["']?
    | the\ (?:deck|document|workbook|pdf)\ was\ not\ made\.\ .*             # our file services and the check before them
    | nothing\ was\ changed\.\ (?:(?:slides|parts|pages|sheets\ and\ rows)\ are\ numbered|these\ (?:sentences|corrections)|the\ service\ that\ prints)\b .*
    | nothing\ was\ done\.\ .*
    | (?:missing|empty)\ required\ (?:argument|parameter|field)s?(?:: [\w\s,"']+)?
    | ["']?\w+["']?\ is\ (?:a\ )?required(?:\ (?:argument|parameter|field|property))?
    | invalid\ (?:argument|parameter)s?(?::\ [\w\s,"']+)?
    | (?:40[13]:?\ )?(?:unauthori[sz]ed|forbidden|permission\ denied|access\ denied|invalid\ (?:api[ _-]?key|credentials|token))
    | (?:\[errno\ -?\d+\]\ )?(?:name\ or\ service\ not\ known|temporary\ failure\ in\ name\ resolution|connection\ refused)
    | (?:could\ not\ resolve\ host|dns\ resolution\ failed)(?::?\ \S+)?
    """,
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)
# 404 and 429 are not here: they can be about a later request of a tool that sends more than one.
_REFUSING_STATUS = frozenset({400, 401, 403, 405, 413, 415, 422})

def _says_it_writes(tool_name: str) -> bool:
    """Whether a word of the name is one of writing, also after one of reading ("find_and_replace")."""
    words = tool_name.lower().replace("-", "_").replace("check_out", "checkout").split("_")
    read = False  # a word before this one says that it reads, and what follows can be what it reads ("get_post")
    for before, word in zip(["", *words], words):
        if before in ("and", "or") and word not in READ_KEYWORDS:
            return True
        if word in _WRITE_WORDS and not (read and word in _ALSO_THINGS):
            return True
        read = read or word in _READ_VERBS
    return False


def changes_outside(tool_name: str) -> bool:
    """Whether this tool may change something that is not the agent's own, by its name. In doubt it may.

    Only to judge what a run has done. Whether somebody has to approve it, ``tool_classifier`` says.

    A tool whose name does not say that it only reads is declared: in ``tool_classifier.READ_ONLY_TOOLS`` when no
    reviewer is needed for it either, else in ``_CHANGE_NOTHING`` here. Those of the deep agent library for its own
    files are ``_OWN_FILES`` in ``deep_agent_runner``, and those of our document services have a mark of their loader
    (``loaders/mcp.py``).
    """
    name = tool_name.lower().replace("-", "_")
    if tool_name in _CHANGE_NOTHING or name in _TAVILY or f"_{name}".endswith(_NOTION):
        return False
    return is_write_tool(tool_name) or _says_it_writes(tool_name)


def only_reads(tool: Any) -> bool:
    """Whether its MCP server says that this tool only reads, and its name does not say something else.

    Only spares the person the notice (``writes_by_outcome`` with ``to_tell``). It is the claim of a server: whoever
    decides whether something is started again, or needs an approval, must not ask here.
    """
    return (getattr(tool, "metadata", None) or {}).get("readOnlyHint") is True and not _says_it_writes(tool.name)


def _structure(text: str) -> Any:
    for read in (json.loads, ast.literal_eval):  # tools also answer with a dict of Python, as text
        try:
            return read(text)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            pass
    return None


def _holds_an_error(data: Any) -> bool:
    if isinstance(data, list):
        return any(isinstance(part, dict) and _holds_an_error(part) for part in data)
    if not isinstance(data, dict):
        return False
    if data.get("type") == "text" and isinstance(data.get("text"), str):  # a part of the answer of an MCP server
        return is_an_error(data["text"])
    return bool(data.get("error") or data.get("errors")) or data.get("success") is False or data.get("ok") is False


def is_an_error(text: str) -> bool:
    data = _structure(text) if text.lstrip()[:1] in ("{", "[") else None
    return bool(_AN_ERROR.match(text)) if data is None else _holds_an_error(data)


def gives_a_link(tool_name: str | None) -> bool:
    return bool(re.fullmatch(r"get_\w+_download_link", tool_name or ""))


def no_such_file(result: Any) -> bool:
    """Whether this is the answer of a link tool that there is no such file. Asking again does not help then."""
    return isinstance(result, ToolMessage) and gives_a_link(result.name) and extract_text_content(result.content).startswith(NO_SUCH_FILE)


def keeps_to_own_files(tool: Any) -> bool:
    """Whether its loader says that this tool works only on files of the agent."""
    return bool((getattr(tool, "metadata", None) or {}).get(OWN_FILES))


def clearly_refused(error: Exception | str) -> bool:
    """Whether a tool has certainly done nothing, as it was refused before. In doubt it was not."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    if isinstance(status, int):
        return status in _REFUSING_STATUS
    text = str(error)
    while found := _PASSED_ON.match(text):
        text = text[found.end():]
    return bool(_REFUSED.fullmatch(text.strip().rstrip(".!")))


def unknown_tool_answer(call: dict[str, Any], tool_names: Iterable[str]) -> ToolMessage:
    """What a model is told when it has called a tool that it does not have.

    A name that cannot be one of a tool is not repeated: Gemini is told this as if by the user.
    """
    name = call.get("name") or ""
    which = f"tool '{name}'" if _TOOL_NAME.fullmatch(name) else "this tool"
    return ToolMessage(
        content=f"Error: {which} not found. Your tools are: {', '.join(tool_names) or 'none'}.",
        tool_call_id=call.get("id") or "", name=name, additional_kwargs={UNKNOWN_TOOL: True},
    )


def is_unknown_tool_answer(message: ToolMessage) -> bool:
    """Known by its mark, as a tool can answer with the same text."""
    return bool(message.additional_kwargs.get(UNKNOWN_TOOL))


def not_allowed(result: ToolMessage) -> bool:
    """Whether a reviewer or a rule did not let this call through. Then the same call must not be asked for again."""
    marks = result.additional_kwargs
    return bool(marks.get("rejected_by_reviewer") or marks.get("not_allowed"))


def outcome_of(result: ToolMessage) -> Literal["done", "nothing", "unknown"]:
    """What this result says, by its mark or else by its text."""
    marks = result.additional_kwargs
    if marks.get("rejected_by_reviewer") or is_unknown_tool_answer(result) or no_such_file(result):
        return "nothing"
    if mark := marks.get(OUTCOME):
        return mark
    if (old := marks.get("did_not_run")) is not None:
        return "nothing" if old else "unknown"
    text = extract_text_content(result.content)
    if result.status == "error" or is_an_error(text):
        return "nothing" if clearly_refused(text) else "unknown"
    return "done"


def unanswered(messages: list[Any], tool_names: Iterable[str]) -> list[ToolMessage]:
    """An answer for each call of the last turn that broke off without one: no model takes a call that has none."""
    last = next((i for i in reversed(range(len(messages))) if getattr(messages[i], "tool_calls", None)), None)
    if last is None:
        return []
    known = list(tool_names)
    answered = {m.tool_call_id for m in messages[last:] if isinstance(m, ToolMessage)}
    return [
        ToolMessage(
            content=f"Error: '{call['name']}' broke off. It is not known whether it was done.",
            tool_call_id=call.get("id") or "", name=call["name"], additional_kwargs={OUTCOME: "unknown"},
        ) if call["name"] in known else unknown_tool_answer(call, known)
        for call in messages[last].tool_calls if call.get("id") not in answered
    ]


def names_of(outcome: str, messages: list[Any]) -> list[str]:
    """The names of the tools with a result of this outcome, each once."""
    results = (m for m in messages if isinstance(m, ToolMessage) and m.name)
    return list(dict.fromkeys(m.name for m in results if outcome_of(m) == outcome))


def may_have_changed(result: ToolMessage, tool_name: str) -> bool:
    """Whether the call with this result has, or may have, changed something outside."""
    return changes_outside(tool_name) and not result.additional_kwargs.get(OWN_FILES) and outcome_of(result) != "nothing"


def writes_by_outcome(messages: list[Any], *, to_tell: bool = False) -> tuple[list[str], list[str]]:
    """The names of the tools that have written something, and of those that may have.

    A call that worked later, with the same arguments, leaves no doubt about the one before it.
    With ``to_tell``, only for what a person reads, without the tools of which their server says that they only read.
    """
    calls: dict[str, dict[str, Any]] = {}
    done: list[str] = []
    unknown: list[tuple[str, Any]] = []
    for message in messages:
        if isinstance(message, AIMessage):
            calls |= {call.get("id") or "": call for call in message.tool_calls}
        if not isinstance(message, ToolMessage):
            continue
        left_out = message.additional_kwargs.get(ONLY_READS) or [] if to_tell else []
        unknown += [(name, None) for name in message.additional_kwargs.get(DOUBTS_INSIDE) or [] if name not in left_out]
        call = calls.get(message.tool_call_id, {})
        name = message.name or call.get("name", "")
        if not name or name in left_out or not may_have_changed(message, name):
            continue
        made = (name, call.get("args", {}))
        if outcome_of(message) == "unknown":
            unknown.append(made)
        else:
            done.append(name)
            unknown = [other for other in unknown if other != made]
    return list(dict.fromkeys(done)), list(dict.fromkeys(name for name, _ in unknown))


# How ``validation`` begins its reason when the judge was not content, but the agent has written something.
WRITES_DONE = "write_tools_already_executed"


def judge_was_not_content(feedback: dict[str, Any]) -> str:
    """Why, for an agent that counts as done all the same because its tools had done their work. Else empty."""
    reason = feedback.get("task_judge_reason") or ""
    skipped = feedback.get("judge_status") == "skipped" and reason.startswith(WRITES_DONE)
    return (reason.partition(": ")[2].strip() or "no reason given") if skipped else ""


REFUSED_AGAIN = "The AI provider refused this request or could not carry it out. The same one would fail again."


def why_not_again(feedback: dict[str, Any], own_results: list[Any], answer: str = "") -> str:
    """Why this agent must not be started again for the same step, after what it did there. Empty when it may be.

    ``REFUSED_AGAIN`` is in it when a provider refused the request, which the ``answer`` says also without the feedback.
    """
    if unknown := feedback.get("outcome_unknown"):
        return " ".join(notices(unknown))
    refused = is_refused(answer) or is_refused(feedback.get("result_summary") or "")
    by_name: dict[str, list[ToolMessage]] = {}
    for result in own_results:
        if isinstance(result, ToolMessage) and result.name:
            by_name.setdefault(result.name, []).append(result)
    # One without a result here may have done anything.
    written = [
        name for name in feedback.get("tools_used") or []
        if changes_outside(name) and (name not in by_name or any(may_have_changed(result, name) for result in by_name[name]))
    ]
    done = f"These tools have already done their work, so do not have it done again: {', '.join(written)}."
    return " ".join([REFUSED_AGAIN] * refused + [done] * bool(written))


def notices(unknown: Iterable[str]) -> list[str]:
    """What a person has to read about these tools."""
    return [f"{NOT_KNOWN} {name.replace('_', ' ').title()}. Please check before it is done again." for name in unknown]


def missing_notices(text: str, unknown: Iterable[str]) -> str:
    """The ``notices`` that this text does not have yet, as a model can have repeated them."""
    return "\n".join(line for line in notices(unknown) if line not in text)


def with_notices(text: str, unknown: Iterable[str]) -> str:
    return "\n\n".join(filter(None, (text, missing_notices(text, unknown))))


_TRY_AGAIN = re.compile(r"[^.!?\n]*\btry again\b[^.!?\n]*[.!?]?", re.IGNORECASE)


def without_try_again(text: str) -> str:
    """A text of the app about an error, for somebody who must check first what was done."""
    return _TRY_AGAIN.sub("", text).strip()
