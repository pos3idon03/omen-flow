"""Classify tool calls as read or write based on name patterns.

``is_write_tool`` judges what a run has done. Whether a guarded tool needs a
reviewer is decided by ``only_reads``, which is stricter.

Tool names from MCP servers or library tools often carry a service
prefix (e.g. ``gdrive_google_drive_read_file``, ``slack_send_message``).
The classifier strips common separators and checks every segment so
that ``gdrive_google_drive_read_file`` is correctly recognised as a
read operation even though its raw prefix is ``gdrive_``.
"""

import re

_READ_KEYWORDS = (
    "get", "search", "list", "read", "fetch", "query",
    "find", "browse", "check", "view", "lookup", "retrieve",
    "describe", "show", "count", "exists", "is", "has",
)

_WRITE_KEYWORDS = (
    "send", "create", "add", "update", "delete", "post",
    "put", "write", "remove", "submit", "publish", "move",
    "set", "modify", "insert", "patch", "upload", "approve",
    "reject", "assign", "unassign", "archive", "restore",
    "execute", "run", "trigger", "invoke", "deploy",
    "reply", "forward", "share", "transfer", "notify",
    "compose", "draft", "broadcast", "tweet", "comment",
    "invite", "revoke", "cancel", "close", "reopen",
    "trash", "star", "label",
)

# More words for something that changes, where a wrong guess would skip a reviewer.
_ALSO_WRITE_KEYWORDS = (
    "append", "ban", "change", "clear", "destroy", "disable", "drop", "edit",
    "enable", "erase", "grant", "import", "install", "kill", "merge", "overwrite",
    "pay", "purge", "refund", "rename", "replace", "reset", "save", "start",
    "stop", "sync", "uninstall", "upsert", "wipe",
)
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


def only_reads(tool_name: str) -> bool:
    """Whether the name says that the tool reads, and no part of it says that it changes something."""
    words = {word.lower() for word in _WORD.findall(tool_name)}
    return bool(words & set(_READ_KEYWORDS)) and not words & {*_WRITE_KEYWORDS, *_ALSO_WRITE_KEYWORDS}


def _action_segment(tool_name: str) -> str | None:
    """Return the first segment that matches a known read or write keyword."""
    segments = tool_name.lower().replace("-", "_").split("_")
    for seg in segments:
        if seg in _READ_KEYWORDS:
            return seg
        if seg in _WRITE_KEYWORDS:
            return seg
    return None


def is_read_tool(tool_name: str) -> bool:
    seg = _action_segment(tool_name)
    return seg is not None and seg in _READ_KEYWORDS


def is_write_tool(tool_name: str) -> bool:
    seg = _action_segment(tool_name)
    if seg is None:
        return True  # default to write (safer — requires approval)
    return seg in _WRITE_KEYWORDS


def classify_tool_action(tool_name: str) -> str:
    """Return ``'read'`` or ``'write'`` for the given tool name."""
    return "read" if is_read_tool(tool_name) else "write"
