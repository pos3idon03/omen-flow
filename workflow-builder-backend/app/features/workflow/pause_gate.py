"""Who may continue a paused run. Every resume command is built here.

A pause that waits for a reviewer continues only through its approval
(``approval_answer``). Everything else a person can send is a typed answer
(``typed_answer``) and is refused there, for every role and every text.

The pause is read from the stored checkpoint, not through the compiled graph: a
thread belongs to no workflow, so a graph other than the one that paused sees no
pause, and its run would silently replace it.
"""

from dataclasses import dataclass
from typing import Any

from langgraph.pregel._task_status import read_task_statuses
from langgraph.types import Command

from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.utils.errors import ApprovalOutOfDateError, ReviewerRequiredError

# LangGraph's strict resume, for the "configurable" of a run: an answer to a
# pause that has ended is refused with UnknownInterruptError. Without it the
# answer goes to the node's next pause. The library has no public name for this
# yet, nor for read_task_statuses.
STRICT_RESUME = {"__pregel_strict_resume": True}

REVIEWER_CHANNELS = frozenset({"approvals_page", "slack"})


@dataclass(frozen=True)
class WaitingPause:
    id: str
    value: Any
    failed: bool  # it was answered, but the step failed afterwards


def channel_of(value: Any) -> str:
    """Where a pause asks. One that does not say goes to the approvals page."""
    channel = value.get("notification_channel") if isinstance(value, dict) else None
    return channel or "approvals_page"


def _needs_reviewer(pause: WaitingPause) -> bool:
    return channel_of(pause.value) in REVIEWER_CHANNELS


async def waiting_pauses(checkpointer: Any, thread_id: str) -> dict[str, WaitingPause]:
    """The pauses the thread waits at, by id."""
    saved = await checkpointer.aget_tuple(
        {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}},
    )
    if saved is None:
        return {}
    return {
        pause.id: WaitingPause(pause.id, pause.value, status.error is not None)
        for status in read_task_statuses(saved.pending_writes or []).values()
        for pause in status.pending_interrupts
    }


async def ensure_typed_allowed(thread_id: str | None) -> None:
    """Refuse early, before files are processed or a job is queued.

    ``typed_answer`` decides again when the run continues.
    """
    checkpointer = await get_async_postgres_saver() if thread_id else None
    if checkpointer is None:
        return
    pauses = (await waiting_pauses(checkpointer, thread_id)).values()
    if pauses and all(_needs_reviewer(pause) for pause in pauses):
        raise ReviewerRequiredError()


async def typed_answer(compiled: Any, config: dict[str, Any], value: Any) -> Command | None:
    """The command that answers the pause the person was shown with ``value``.

    None when the run is not paused. Raises ``ReviewerRequiredError`` when the
    pause waits for a reviewer. Errors while reading are raised, never taken
    for "not paused".
    """
    checkpointer = getattr(compiled, "checkpointer", None)
    if checkpointer is None:
        return None
    pauses = await waiting_pauses(checkpointer, config["configurable"]["thread_id"])
    state = await compiled.aget_state(config)
    if not pauses:
        return Command(resume=value) if state.next else None  # stopped without a question
    shown = [pause.id for task in state.tasks for pause in task.interrupts]
    pause = pauses.get(shown[0]) if shown else None
    if pause is None:  # another graph than the one that paused
        if any(_needs_reviewer(p) for p in pauses.values()):
            raise ReviewerRequiredError()
        return None
    if _needs_reviewer(pause):
        raise ReviewerRequiredError()
    return Command(resume={pause.id: value})


async def typed_resume(compiled: Any, config: dict[str, Any], value: Any) -> Command:
    """``typed_answer`` for callers that always resume, paused or not."""
    return await typed_answer(compiled, config, value) or Command(resume=value)


async def approval_answer(
    compiled: Any, config: dict[str, Any], interrupt_id: str | None, value: Any,
) -> Command:
    """The command that gives an approval's answer to its own pause, and to no other."""
    pauses = await waiting_pauses(compiled.checkpointer, config["configurable"]["thread_id"])
    if interrupt_id not in pauses:
        raise ApprovalOutOfDateError()
    return Command(resume={interrupt_id: value})


# What an approval showed, as _check_interrupt names it and as the node gave it.
_SHOWN = {
    "interrupt_prompt": "prompt", "interrupt_node": "node", "interrupt_content": "content",
    "tool_name": "tool_name", "tool_args": "tool_args",
}


async def find_waiting_pause(thread_id: str, asked: dict[str, Any]) -> WaitingPause | None:
    """The pause that ``asked`` (an approval's interrupt data) was made for.

    None when the run no longer waits there. Data from before ids were recorded
    matches only a pause that shows exactly the same.
    """
    checkpointer = await get_async_postgres_saver()
    if checkpointer is None:
        raise RuntimeError("no checkpointer")
    pauses = await waiting_pauses(checkpointer, thread_id)
    if recorded := asked.get("interrupt_id"):
        return pauses.get(recorded)
    for pause in pauses.values():
        if isinstance(pause.value, dict) and all(
            (asked.get(stored) or None) == (pause.value.get(given) or None)
            for stored, given in _SHOWN.items()
        ):
            return pause
    return None
