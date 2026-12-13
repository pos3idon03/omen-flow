"""The conversation that a tool call belongs to, and ids as a part of a storage path."""

import asyncio
import re
from collections.abc import Coroutine
from typing import Any

from langchain_core.runnables.config import set_config_context
from langgraph.config import get_config

_PART = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,300}")
NOBODYS = "nobody="  # no id can be written like this
FILES_OF = "files_of"  # in the "configurable" of a run whose files are those of another thread


def _configurable() -> dict[str, Any]:
    try:
        return get_config()["configurable"]
    except RuntimeError:  # outside of a run
        return {}


def current_thread() -> str:
    """The thread of the run that calls. Empty outside of a run."""
    return _configurable().get("thread_id") or ""


def thread_of_files() -> str:
    """The thread whose files the calling run works with: its own, or that of the plan it is a step of."""
    return _configurable().get(FILES_OF) or current_thread()


async def as_run[T](config: dict[str, Any], work: Coroutine[Any, Any, T]) -> T:
    """Do this as the run with ``config`` does its own work, where no graph runs."""
    with set_config_context(config) as context:
        return await asyncio.create_task(work, context=context)


def is_path_part(text: str) -> bool:
    return bool(_PART.fullmatch(text))


def path_part(identifier: str) -> str:
    """``identifier`` as the name of a folder. One that cannot be a name gets the folder that belongs to nobody."""
    return identifier if is_path_part(identifier) else NOBODYS
