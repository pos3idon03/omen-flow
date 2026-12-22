"""The messages of an agent's chat, as ``agent_chat_history`` keeps them."""

import re
import uuid
from typing import Any

from app.dal import agent_chat_dal
from app.features.workflow import pause_gate
from app.features.workflow.run_event_stream import is_deleted
from app.utils.logger import get_logger

logger = get_logger(__name__)


FILES_MADE = "These files were made before the work ended:"
_IS_ID = re.compile(r"[0-9a-f]{32}")  # of a run that a person started


def id_of(run_id: str | None) -> str | None:
    """The id of the person's message that this run is for."""
    return str(uuid.UUID(run_id)) if run_id and _IS_ID.fullmatch(run_id) else None


async def save(agent_id: str, thread_id: str, role: str, text: str, **details: Any) -> None:
    """Add a message, unless the chat was deleted. A failure is only logged: the run does not need it."""
    try:
        if await is_deleted(thread_id):
            return
    except Exception as exc:  # most chats are not, and an answer must not be lost
        logger.warning("Deletion of a chat not checked: thread=%s error=%s", thread_id, type(exc).__name__)
    try:
        await agent_chat_dal.save_message(
            agent_id=agent_id, thread_id=thread_id, role=role, content=text, **details,
        )
    except Exception as exc:
        # The text of a database error can repeat the message.
        logger.warning("Message not saved: agent=%s role=%s error=%s", agent_id, role, type(exc).__name__)


async def files_of_turn(thread_id: str, agent_id: str | None = None) -> list[dict[str, Any]]:
    """The files that the agent has given since the last message of the person. Without ``agent_id``, the one of the last run.

    None when they cannot be read: the end of a run is told all the same.
    """
    files: list[dict[str, Any]] = []
    try:
        agent_id = agent_id or (await pause_gate.state_of(thread_id)).get("agent_id")
        for row in await agent_chat_dal.get_thread_messages(agent_id, thread_id) if agent_id else ():
            files = [] if row["role"] == "user" else [*files, *(row.get("attachments") or [])]
    except Exception as exc:
        logger.warning("Files of a chat not read: thread=%s error=%s", thread_id, type(exc).__name__)
        return []
    return files


async def take_back(run_id: str) -> None:
    """Delete the person's message that this run was for. It was refused, so they have its text again."""
    if message_id := id_of(run_id):
        await agent_chat_dal.delete_message(message_id)


async def save_end(agent_id: str, thread_id: str, text: str) -> None:
    """Add how a run ended without an answer. What the chat says already, as about an action, is not said twice."""
    rows = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    if rows and rows[-1]["role"] == "assistant":
        text = text.replace(rows[-1]["content"], "").strip()
    if text:
        await save(agent_id, thread_id, "assistant", text)
