"""The files that an agent has made a link for: its chat delivers them, as its answer must not repeat the link.

Only what the tools have answered counts, and only files of the run itself.
"""

import os
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.dal import agent_dal, agent_chat_dal, storage_dal
from app.features.guardrails.pii_guardrails import output_to_show
from app.features.shared_files import whose
from app.features.workflow import agent_history, pause_gate
from app.graph.nodes.agent_node.schema_utils import files_made
from app.utils.errors import PIIDetectedError
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.run_thread import FILES_OF, path_part

logger = get_logger(__name__)


def from_results(messages: list[Any], files_of: str) -> list[dict[str, Any]]:
    """The files in these results of tools that are in the folder of the thread ``files_of``."""
    folder = f"{storage_dal.MADE_BY_RUNS}/{path_part(files_of)}"
    return [file for file in files_made(messages) if whose.is_in(file.get("storage_path") or "", folder)]


def from_tool(name: str, output: Any, files_of: str) -> list[dict[str, Any]]:
    """``from_results`` for what one tool has returned: a deep agent's gives a message, any other a text."""
    text = extract_text_content(output.content) if isinstance(output, ToolMessage) else output
    if not isinstance(text, str):
        return []
    return from_results([ToolMessage(content=text, name=name, tool_call_id="")], files_of)


async def to_deliver(agent_id: str, thread_id: str, made: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the chat shows of ``made``: the last link of each file, without the files that it has already.

    The name goes through the agent's guard, as its answer does. The address is a new one of our own storage: that in
    the result of a tool can lead anywhere. It is empty when none can be made now: the path is enough to ask for one.
    Nothing when the guard is not known. Never raises.
    """
    if not made:
        return []
    try:
        agent = await agent_dal.get_agent_of_chat(agent_id, thread_id)
        if not agent:
            return []
        shown = output_to_show((agent.get("config") or {}).get("pii_guard_config"))
        rows = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
        there = {file.get("storage_path") for row in rows for file in row.get("attachments") or []}
        files = []
        for file in {file["original_name"]: file for file in made}.values():
            if file["storage_path"] in there:
                continue
            try:
                name = guarded_name(file["original_name"], shown)
            except PIIDetectedError:
                continue
            files.append({**file, "original_name": name, "file_url": await _own_link(file["storage_path"])})
        return files
    except Exception as exc:
        logger.error("Files not delivered: agent=%s thread=%s error=%s", agent_id, thread_id, type(exc).__name__)
        return []


def guarded_name(name: str, shown: Any) -> str:
    """The name as the guard lets it out, with its ending when that is no part of what it hides."""
    if not shown:
        return name
    whole = shown(AIMessage(name)).content
    stem, ending = os.path.splitext(name)
    clean = shown(AIMessage(stem)).content
    return whole if clean == stem else clean + ending


async def _own_link(path: str) -> str:
    try:
        return await storage_dal.get_signed_url(path)
    except Exception as exc:
        logger.warning("A made file got no link: %s", type(exc).__name__)
        return ""


async def before_the_question(thread_id: str) -> list[dict[str, Any]]:
    """The files that the step has made which now waits for an answer. A failure is only logged."""
    try:
        said = await pause_gate.said_by_waiting_step(thread_id)
        if not said:
            return []
        files_of = (await pause_gate.state_of(thread_id)).get(FILES_OF) or thread_id
        return from_results(said, files_of)
    except Exception as exc:
        logger.warning("Files of a waiting step not found: thread=%s error=%s", thread_id, type(exc).__name__)
        return []


async def keep(agent_id: str, thread_id: str, made: list[dict[str, Any]]) -> None:
    """Add the files of a turn that has no answer to bring them. ``chat_turns.save_result`` tells them with its end."""
    if files := await to_deliver(agent_id, thread_id, made):
        await agent_history.save(agent_id, thread_id, "assistant", agent_history.FILES_MADE, attachments=files)


async def keep_those_before_the_question(thread_id: str) -> None:
    """For a question that ends without an answer, just before it does."""
    if agent_id := (await pause_gate.state_of(thread_id)).get("agent_id"):
        await keep(agent_id, thread_id, await before_the_question(thread_id))
