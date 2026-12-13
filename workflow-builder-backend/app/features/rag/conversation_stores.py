"""Knowledge bases that a run made of the files of its conversation: no agent of others may read them."""

import uuid
from typing import Any

from app.dal import rag_dal
from app.utils.errors import WorkflowBuilderError
from app.utils.run_thread import current_thread


class StoreOfAConversationError(WorkflowBuilderError):
    """An agent or a node is to be saved with the files of somebody's conversation."""

    def __init__(self) -> None:
        super().__init__(
            "This knowledge base holds the files of one conversation, so it cannot be connected to an agent "
            "or a workflow. Please choose another one.",
            status_code=422,
        )


def thread_of(store: dict[str, Any]) -> str | None:
    """The conversation whose files this store holds. None for a knowledge base that everybody may use."""
    config = store.get("config")
    return config.get("thread_id") if isinstance(config, dict) else None


def may_be_read_here(thread_id: str | None) -> bool:
    """Whether the run that calls may read a store with this ``thread_of``."""
    return thread_id is None or bool(thread_id) and thread_id == current_thread()


async def check_connection(config: dict[str, Any]) -> None:
    """``StoreOfAConversationError`` when an agent or a node with this config would read such a store."""
    inner = config.get("rag_config")
    for holder in (config, inner if isinstance(inner, dict) else {}):
        try:
            store_id = str(uuid.UUID(str(holder.get("rag_store_id"))))
        except ValueError:  # none, or no id that the database knows
            continue
        store = await rag_dal.get_store(store_id)
        if store and thread_of(store) is not None:
            raise StoreOfAConversationError()
