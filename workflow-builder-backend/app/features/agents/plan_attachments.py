"""The files of a deep agent conversation.

They come with a plan request, are read once and kept with the conversation in a message of its own
(``ATTACHMENTS_NOTE``). The planner gets the beginning of each, and every step of its plans all of them.
"""

import asyncio
from contextlib import aclosing
from typing import Any, AsyncIterator

from app.dal import deep_agent_conversation_dal, storage_dal
from app.features.channels import file_processor
from app.features.guardrails.pii_guardrails import with_images_held_back
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The type in the metadata of the message that keeps the files. Its twin: NOTE.attachments in
# chat-frontend/src/utils/storedPlan.ts
ATTACHMENTS_NOTE = "attachments"


async def attachments_of(conversation_id: str, owner: str) -> list[dict[str, Any]]:
    """The files of a conversation, as read when they came with a plan request. Empty for anybody but its owner."""
    if not await deep_agent_conversation_dal.get_conversation(conversation_id, owner):
        return []
    return [
        file
        for message in await deep_agent_conversation_dal.list_messages(conversation_id)
        if (note := message.get("metadata") or {}).get("type") == ATTACHMENTS_NOTE
        for file in note.get("attachments") or []
    ]


async def with_fresh_links(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``files`` with new links, for a model: those that were kept have expired. A file that has none keeps its own."""
    return list(await asyncio.gather(*map(_with_fresh_link, files)))


async def _with_fresh_link(file: dict[str, Any]) -> dict[str, Any]:
    if not file.get("storage_path"):
        return file
    try:
        link = await storage_dal.get_signed_url(file["storage_path"])
    except Exception as exc:  # the step still has the text of the file
        logger.warning("A file of a plan got no new link: %s", type(exc).__name__)
        return file
    if not link:
        return file
    return {**file, "file_url": link, **({"image_url": link} if file.get("image_url") else {})}


def _file_key(file: dict[str, Any]) -> Any:
    return file.get("storage_path") or file.get("file_url")


async def add_attachments(
    conversation_id: str, owner: str, kept: list[dict[str, Any]], sent: list[dict[str, Any]],
) -> AsyncIterator[dict[str, Any]]:
    """Read the files that the conversation does not have yet, once, and keep them with it.

    Yields the events of ``file_processor.read_new_files``, with the ``index`` of a file in ``sent``, and the last one
    with all the files of the conversation.
    A file that cannot be read raises ``FileNotReadError``, and none of them is kept: the steps would go on without it.
    The agents of the steps are not known yet, so no model reads an image here: each step reads it as its guard allows.
    """
    known, new, places = {_file_key(file) for file in kept}, [], []
    for place, file in enumerate(sent):
        if _file_key(file) not in known:
            known.add(_file_key(file))
            new.append(file)
            places.append(place)
    if not new:
        yield {"type": "read", "attachments": kept}
        return
    reading = file_processor.read_new_files(new, owner, None, with_images_held_back(None), keep_unreadable=False)
    read = []
    async with aclosing(reading) as events:
        async for event in events:
            if event["type"] == "read":
                read = event["attachments"]
            else:
                yield {**event, "index": places[event["index"]]}
    # Not best-effort: without this the steps would go on without the files.
    await deep_agent_conversation_dal.save_message({
        "conversation_id": conversation_id, "role": "system", "message_type": "message",
        "content": "Attached: " + ", ".join(str(file.get("original_name", "file")) for file in read),
        "metadata": {"type": ATTACHMENTS_NOTE, "attachments": read},
    })
    yield {"type": "read", "attachments": kept + read}
