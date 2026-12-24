"""What a model that only draws is told. It takes one text, so all that it has to know is in there, the request at the end.

It would draw whatever else stands there, so nothing that the app tells an agent about its work is in it.
"""

import re
from typing import Any

from langchain_core.messages import HumanMessage

from app.features.tools.web_tools import FRAMED
from app.features.workflow.agent_text import ANSWER, APP_NOTE, ASKED_NOW, WRITTEN, conversation, last_request, retrieved_text
from app.features.workflow.llm_provider import makes_videos
from app.features.workflow.human_message import ALL_FILES, SERVER_LINE
from app.graph.nodes.node_utils import handoff_of, normalize_node_name, steps_at_work
from app.graph.state import WorkflowState
from app.utils.agent_summary import sanitize_internal_urls
from app.utils.answer_words import approves
from app.utils.image_upload import without_notes
from app.utils.llm_compat.openai_image import DRAW_NOW
from app.utils.llm_content import extract_text_content

from .settings import AgentSettings, of_this_agent

FILM_NOW = "Make a video of this now:\n"  # as ``DRAW_NOW``
_RULES_CHARS = 4000  # of the task and of the constraints of the agent
_NEWEST_CHARS = 2000  # of the last text that was written before, such as a brief
_OLDER_CHARS = 2000  # of all that was found and written before it
_MAX_OLDER = 50  # older texts
_EARLIER, _EARLIER_CHARS = 5, 400  # how many requests before the last one, and how much of each
_EARLIER_REQUESTS = "Earlier requests of this conversation, oldest first. Where the last request differs, it decides:"

# The lines of the app in what a step of a plan is told, beside its task.
_OF_THE_APP = re.compile(r"^(?:Result from step |Step \d+ \(.*\) failed: |It had said before that\. |Tools that ran in step ).*$", re.MULTILINE)
_LINES_ABOUT_FILES = re.compile(rf"^{SERVER_LINE}.*$|^using the excel_\* tools.*$", re.MULTILINE)


def what_to_draw(
    state: WorkflowState, messages: list[Any], instruction: str, mode: str, settings: AgentSettings, colours: str = "",
) -> str:
    """The prompt for this run. ``instruction`` and ``mode`` are what the supervisor chose, or what the agent has by itself.
    ``colours`` is the line about its palettes."""
    data = of_this_agent(state.get("agent_data") or {}, settings) or {}
    material = ["\n".join(f"{key}: {value}" for key, value in data.items())]
    if mode != "prompt_only":
        material += [
            sanitize_internal_urls(handoff_of(feedback)) for name, feedback in (state.get("agent_feedback") or {}).items()
            if normalize_node_name(name) not in _names(settings) and (feedback or {}).get("status") != "failure"
        ]
    earlier: list[str] = []
    ordered = _has_a_step(state, settings) and of_this_agent(state.get("agent_instructions") or {}, settings)
    if mode == "full" and not ordered:
        messages = [message for message in messages if not _only_approves(message)]
        asked = next((m for i, m in reversed(list(enumerate(messages))) if isinstance(m, HumanMessage) and retrieved_text(messages, i) is None), None)
        if asked and (state.get("waits_for") or asked.additional_kwargs.get(APP_NOTE)):
            before, instruction = _step_of_a_plan(asked)
            material += before
        elif requests := [turn["content"] for turn in conversation(messages) if turn["role"] == "user" and turn["content"]]:
            *earlier, instruction = requests
            material.insert(1, _text_of_files(asked))  # it came before the agents spoke
    return _prompt(instruction, earlier, [text for text in map(without_notes, material) if text.strip()], settings, colours)


def _only_approves(message: Any) -> bool:
    """The yes of a reviewer is no request: the model would draw the word."""
    marks = message.additional_kwargs if isinstance(message, HumanMessage) else {}
    return bool(marks.get(ANSWER)) and not marks.get("in_response_to") and approves(extract_text_content(message.content))


def _prompt(request: str, earlier: list[str], material: list[str], settings: AgentSettings, colours: str) -> str:
    request = request.strip()
    task, rules = ((settings.prompt_data.get(name) or "").strip() for name in ("task", "constraints"))
    if _plain(task) == _plain(request):
        task = ""
    is_video = makes_videos(settings.llm_config)
    parts = [
        ("How to make each video:" if is_video else "How to draw each image:", task[:_RULES_CHARS]),
        ("Always keep to:", "\n".join(filter(None, [rules[:_RULES_CHARS], colours]))),
        ("What it is about:", "\n".join(_shared(material))),
        (_EARLIER_REQUESTS, "\n".join(f"{i}. {_short(text, _EARLIER_CHARS)}" for i, text in enumerate(earlier[-_EARLIER:], 1))),
    ]
    told = [f"{head}\n{text}" for head, text in parts if text]
    return "\n\n".join([*told, f"{FILM_NOW if is_video else DRAW_NOW}{request}"]) if told else request


def _shared(material: list[str]) -> list[str]:
    """The last text is the newest and has room of its own, and the others share theirs."""
    if not material:
        return []
    *older, newest = [" ".join(text.split()) for text in material[-_MAX_OLDER - 1:]]
    return [*(_short(text, _OLDER_CHARS // len(older)) for text in older), _short(newest, _NEWEST_CHARS)]


def _step_of_a_plan(message: HumanMessage) -> tuple[list[str], str]:
    """What the steps before it have found, with the request of the user, and the task of this one."""
    text = message.additional_kwargs.get(WRITTEN) or extract_text_content(message.content)
    if note := message.additional_kwargs.get(APP_NOTE):
        before, _, task = text.rpartition(note)
        task = task.removeprefix(ASKED_NOW)
    else:
        before, _, task = text.partition(ASKED_NOW)
        if not task:
            before, task = "", before
    results = [found["text"] for found in FRAMED.finditer(before)]
    return [_OF_THE_APP.sub("", FRAMED.sub("", before)), *results], task


def _text_of_files(message: HumanMessage | None) -> str:
    """The text of the files that came with this request, without the lines that say how to open them."""
    written = message.additional_kwargs.get(WRITTEN) if message else None
    if not written:
        return ""
    text = extract_text_content(message.content)
    if not text.startswith(written):  # a line of a channel stands around it, or the person only spoke
        return ""
    return _LINES_ABOUT_FILES.sub("", ALL_FILES.sub("", text[len(written):]))


def _has_a_step(state: WorkflowState, settings: AgentSettings) -> bool:
    return not _names(settings).isdisjoint(steps_at_work(state))


def _names(settings: AgentSettings) -> set[str]:
    return {normalize_node_name(settings.graph_name), normalize_node_name(settings.node_name)}


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[:limit - 3]}..."
