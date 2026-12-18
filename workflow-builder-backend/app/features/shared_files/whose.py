"""Whose a stored file is. Its path in the storage says it.

- ``people/<user id>/...``: what a person uploaded, or sent to their own bot
- ``channels/<channel id>/...``: what somebody sent to a shared bot
- ``agent-outputs/<thread id>/...``: what a run made (``storage_dal`` adds the thread)

A person may read their own uploads and what the runs of their conversations made,
an administrator everything. Any other path has no owner, so only administrators may.
The server writes these paths; whoever sends one only proves with it which file they mean.
"""

import re
from collections.abc import Collection
from typing import Any

from app.dal.storage_dal import MADE_BY_RUNS
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.utils.errors import ConversationNotFoundError, WorkflowBuilderError
from app.utils.run_thread import is_path_part

_NAME = re.compile(r"(?!\.+$)[\w.-]{1,300}")  # of a file, in any alphabet. Ids and folders have plain letters
_SENT_BY_CLIENTS = ("attachments", "input_attachments", "query_attachments")
_SAID_BY_SERVER = ("document_id", "shared_filename", "long_document", "unread")


class FileNotFoundForCallerError(WorkflowBuilderError):
    """It does not exist, or the caller may not know that it does."""

    def __init__(self) -> None:
        super().__init__("File not found", status_code=404)


class NotYourAttachmentError(WorkflowBuilderError):
    """A request names a file that its sender has not uploaded."""

    def __init__(self) -> None:
        super().__init__(
            "An attached file is not one of your uploads, so nothing was started. Please attach it again.",
            status_code=422,
        )


def folder_of_person(user_id: str | None) -> str:
    if not is_path_part(user_id or ""):
        raise ValueError("a file needs an owner")
    return f"people/{user_id}"


def folder_of_channel(channel: dict[str, Any]) -> str:
    """Where a bot puts what it is sent. A personal bot only listens to its owner."""
    return folder_of_person(channel["user_id"]) if channel.get("user_id") else f"channels/{channel['id']}"


def is_in(path: str, folder: str) -> bool:
    """Whether a path leads to a file in this folder, and not out of it again."""
    *folders, name = path.split("/")
    return all(map(is_path_part, folders)) and bool(_NAME.fullmatch(name)) and path.startswith(f"{folder}/")


def may_be_read_by_run(path: str, user_id: str | None, channel_id: str | None) -> bool:
    """Whether the file was sent by whoever a run works for. The path comes out of the text of a message."""
    folders = [f"people/{user_id}"] if user_id else []
    folders += [f"channels/{channel_id}"] if channel_id else []
    return any(is_in(path, folder) for folder in folders)


async def require(path: str, ctx: AuthContext) -> None:
    """``FileNotFoundForCallerError`` unless the caller may read this file."""
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise FileNotFoundForCallerError()
    if ctx.can_manage_roles() or (ctx.user_id and is_in(path, f"people/{ctx.user_id}")):
        return
    if len(parts) > 2 and is_in(path, f"{MADE_BY_RUNS}/{parts[1]}"):
        try:
            await ownership.require(parts[1], ctx)
            return
        except ConversationNotFoundError:
            pass
    raise FileNotFoundForCallerError()


def _sent_attachments(body: Any) -> list[Any]:
    """Every attachment in the body of a request, wherever it stands."""
    found, left = [], [body]
    while left:
        value = left.pop()
        if isinstance(value, dict):
            for key in _SENT_BY_CLIENTS:
                found += value[key] if isinstance(value.get(key), list) else []
            left += value.values()
        elif isinstance(value, list):
            left += value
    return found


def paths_in(body: Any) -> set[str]:
    """Where the attachments in ``body`` are stored."""
    return {sent["storage_path"] for sent in _sent_attachments(body) if isinstance(sent, dict) and sent.get("storage_path")}


def check_read(attachments: list[dict[str, Any]], user_id: str | None, channel_id: str | None = None) -> None:
    """``check_sent`` once more, where a run reads the files that this person, or a message to this bot, sent to it."""
    if not all(may_be_read_by_run(path, user_id, channel_id) for path in paths_in({"attachments": attachments})):
        raise NotYourAttachmentError()


def check_sent(body: Any, ctx: AuthContext, held: Collection[str] = ()) -> None:
    """``NotYourAttachmentError`` unless every attachment in the body of a request is an upload of its sender.

    That also goes for administrators. ``held`` are files that the request may name as well:
    what it changes has them already. What the server finds out about a file when a run
    starts (its name in the shared folder, its id at the documents-reader, whether it could be read) no client can say.
    """
    for sent in _sent_attachments(body):
        if not isinstance(sent, dict):
            continue
        path = sent.get("storage_path")
        own = isinstance(path, str) and (path in held or may_be_read_by_run(path, ctx.user_id, None))
        if any(sent.get(key) for key in _SAID_BY_SERVER) or (path and not own):
            raise NotYourAttachmentError()
