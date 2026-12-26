"""Which files go to a channel with the answer of a workflow.

Those of the step that gave the answer, and any other that the answer links to or names. When it was written by what
makes no files, as the final response node, the last step that worked counts as that step. None after a reviewer has
rejected something in the run, and none of a step that the guard for personal data has blocked.
"""

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.dal import agent_dal, approval_dal
from app.features.channels import answer_sender
from app.features.guardrails.pii_guardrails import output_to_show
from app.features.workflow import made_files, pause_gate
from app.features.workflow.agent_text import is_note, said_by_agent
from app.utils.errors import PIIDetectedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

REJECTED_NOTE = "The files of this run are not sent, because a step of it was not approved."
# Without names, as others may read the channel. It does not say to ask again: that would run the whole workflow again.
EARLIER_NOTE = "This run also made files in earlier steps. They are not attached."
NOT_CHECKED_NOTE = "The files of this run could not be sent."
_JOINED = "\n\n---\n\n"  # between the texts of several steps, when the final response node could not sum them up
_BLOCKED = f":failure:{PIIDetectedError.__name__}"


@dataclass
class Chosen:
    files: list[dict[str, Any]] = field(default_factory=list)
    held: set[str] = field(default_factory=set)  # ``marks_of`` those that no text may link to either
    note: str = ""  # for the sender


async def choose(thread_id: str, workflow_id: str, answer: str) -> Chosen:
    """What to send with the ``answer`` of the run on this thread. Never raises: what cannot be checked is held back."""
    from app.features.workflow.workflow_manager import get_manifest

    links = answer_sender.linked_files(answer, thread_id)
    linked = {answer_sender.key_of(file["storage_path"]): file for file in links}
    made: list[tuple[str, str, dict[str, Any]]] = []  # the step, the key and the file
    try:
        state = await pause_gate.state_of(thread_id)
        messages = state.get("messages") or []
        made = [
            (step, answer_sender.key_of(file["storage_path"]), file) for step, file in _made_by_steps(messages, thread_id)
        ]
        if not made and not linked:
            return Chosen()
        if any(row["status"] == "rejected" for row in await approval_dal.list_on_thread(thread_id)):
            return Chosen(held=_marks([*links, *(file for *_, file in made)]), note=REJECTED_NOTE)
        blocked = {action.partition(_BLOCKED)[0] for action in state.get("actions") or [] if _BLOCKED in action}
        held = {key for step, key, _ in made if step in blocked}
        manifest = await get_manifest(workflow_id)
        steps, is_written = _steps_of(answer, messages, manifest["nodes"])
        wanted = {
            key for step, key, file in made if step in steps or key in linked or _names(answer, file["original_name"])
        }
        newest = {key: file for _, key, file in made if key in wanted}
        files = {key: file for key, file in {**linked, **newest}.items() if key not in held}
        if is_written and not files and not held:
            return Chosen(note=EARLIER_NOTE)
        chosen = _guarded(files, held, manifest)
        # Of the older links to one of them too.
        chosen.held = _marks(
            file for file in [*links, *(file for *_, file in made)]
            if answer_sender.key_of(file["storage_path"]) in chosen.held
        )
        return chosen
    except Exception as exc:
        logger.error("Files of an answer not checked, none sent: thread=%s error=%s", thread_id, type(exc).__name__)
        held = _marks([*links, *(file for *_, file in made)])
        return Chosen(held=held, note=NOT_CHECKED_NOTE if held else "")


async def choose_for_agent(agent_id: str, thread_id: str, answer: str, files: list[dict[str, Any]]) -> Chosen:
    """What to send with the ``answer`` of an agent: its ``files``, of which ``made_files.to_deliver`` has checked the names,
    and those that only the answer links to. Their names go through its guard here. Never raises, as ``choose``.
    """
    known = {answer_sender.key_of(file["storage_path"]) for file in files if file.get("storage_path")}
    links = answer_sender.linked_files(answer, thread_id)
    linked = {key: file for file in links if (key := answer_sender.key_of(file["storage_path"])) not in known}
    if not linked:
        return Chosen(files)
    try:
        config = (await agent_dal.get_agent_of_chat(agent_id, thread_id))["config"] or {}
        chosen = _guarded(linked, set(), {"pii_guard_config": config.get("pii_guard_config"), "nodes": []})
        chosen.held = _marks(file for file in links if answer_sender.key_of(file["storage_path"]) in chosen.held)
    except Exception as exc:
        logger.error("Files of an answer not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        chosen = Chosen(held=_marks(linked.values()), note=NOT_CHECKED_NOTE)
    chosen.files += files
    return chosen


def _marks(files: Iterable[dict[str, Any]]) -> set[str]:
    return {mark for file in files for mark in answer_sender.marks_of(file["storage_path"])}


def _made_by_steps(messages: list[Any], thread_id: str) -> list[tuple[str, dict[str, Any]]]:
    """The files that the tools of each step have made, oldest first. The messages of a step end with one that names it."""
    made, step = [], ""
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            step = message.additional_kwargs.get("agent") or step
        elif isinstance(message, ToolMessage):
            made += [(step, file) for file in reversed(made_files.from_results([message], thread_id))]
    return made[::-1]


def _steps_of(answer: str, messages: list[Any], nodes: list[dict[str, Any]]) -> tuple[set[str], bool]:
    """The step that counts as that of this ``answer``, and whether it was written by something that makes no files.

    The last that has said it; the app may have added lines to its end. When none has, it is the last step that worked:
    for an answer of the final response node, a supervisor or a transformer, and without one, as at the step limit.
    """
    no_makers = {node["name"] for node in nodes if node["node_type"] != "agent"}
    by_step = [
        (step, said_by_agent(message)) for message in messages if isinstance(message, AIMessage) and not is_note(message)
        and not (step := message.additional_kwargs.get("agent") or "").startswith("_") and step not in no_makers
    ]
    exact = [step for step, text in by_step if text and answer == text]
    begun = [
        step for step, text in by_step
        if text and answer.startswith(f"{text}\n") and not answer.startswith(f"{text}{_JOINED}")
    ]
    if said := exact or begun:
        return {said[-1]}, False
    return {step for step, _ in by_step[-1:]}, True


def _names(answer: str, name: str) -> bool:
    """Whether the answer has the whole name of this file. One without an ending can be any word."""
    return bool(os.path.splitext(name)[1]) and re.search(rf"(?<![\w.-]){re.escape(name)}(?!\w|[.-]\w)", answer, re.IGNORECASE) is not None


def _guarded(files: dict[str, dict[str, Any]], held: set[str], manifest: dict[str, Any]) -> Chosen:
    """These files with their names as each guard of the workflow lets them out. One whose name is blocked is held."""
    nodes = [(node.get("config") or {}).get("pii_guard_config") for node in manifest["nodes"]]
    # Each by itself: ``guard_of_whole_run`` is for what a model gets, and knows neither the output nor a block.
    guards = [shown for guard in (manifest["pii_guard_config"], *nodes) if (shown := output_to_show(guard))]
    chosen = Chosen(held=held)
    for key, file in files.items():
        name = file["original_name"]
        try:
            for shown in guards:
                name = made_files.guarded_name(name, shown)
        except PIIDetectedError:
            held.add(key)
            continue
        chosen.files.append({**file, "original_name": name})
    return chosen
