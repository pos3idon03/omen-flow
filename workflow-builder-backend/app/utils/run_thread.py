"""The conversation that a tool call belongs to, and ids as a part of a storage path."""

import re

from langgraph.config import get_config

_PART = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,300}")
NOBODYS = "nobody="  # no id can be written like this


def current_thread() -> str:
    """The thread of the run that calls. Empty outside of a run."""
    try:
        return get_config()["configurable"].get("thread_id") or ""
    except RuntimeError:
        return ""


def is_path_part(text: str) -> bool:
    return bool(_PART.fullmatch(text))


def path_part(identifier: str) -> str:
    """``identifier`` as the name of a folder. One that cannot be a name gets the folder that belongs to nobody."""
    return identifier if is_path_part(identifier) else NOBODYS
