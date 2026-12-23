"""The runs that a planning conversation waits for, and how each one leaves its result there exactly once.

Used by the conversations of plans (``plan_conversation``) and those of the agent planner
and the workflow planner (``agent_planner_turns``). Their tables have the same columns, so their DALs have the
same functions, and ``dal`` is one of them.

Which conversation a run belongs to is kept in Redis, where only the server writes: a client may write
anything in its own rows, also the id of somebody else's run.
"""

import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

from postgrest.exceptions import APIError

from app.dal import approval_dal
from app.dal.agent_planner_dal import PlannerDal
from app.features.queue.queue_manager import is_job_waiting
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.chat_turns import ON_ITS_WAY, is_on_its_way
from app.features.workflow.run_event_stream import (
    RUN_OWNER_TTL_SECONDS,
    begun_thread,
    is_cancellation_requested,
    mark_deleted,
    run_until_stopped,
    terminal_status,
)
from app.features.workflow.run_publisher import publish_event
from app.utils.errors import RunStoppedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

Conversations = ModuleType | PlannerDal  # with the same functions: see above

RUNS_PREFIX = "planning_runs:"  # + a conversation: its runs, each as "<when it was asked for>|<run>"
RUN_PREFIX = "planning_run:"  # + a run: its conversation

STOPPED = "Planning was stopped."
RESTARTED = "The server was restarted while it worked on this, so nothing was made. Please ask again."
LOST = "The server does not know any more what came of this request, so nothing was made. Please ask again."

_RESULT = uuid.UUID("5b0f5f1e-6a0c-4f0e-9d55-0f5a3a1c8e21")  # any fixed one
EXISTS = "23505"  # of Postgres: a row with this id
FOR_RUN = "for_run"  # in the metadata of what a person said to start a run that is no planning
_OF_WHO_TOOK_IT = ("taken_by", "taken_at", "selected_tool_names")  # what ``take`` adds to a row


# ---------------------------------------------------------------------------
# Which run is at work
# ---------------------------------------------------------------------------


async def expect(conversation_id: str, run_id: str) -> None:
    """Remember that the conversation waits for this run. Before its job is queued."""
    key = f"{RUNS_PREFIX}{conversation_id}"
    await redis_manager.redis.set(f"{RUN_PREFIX}{run_id}", conversation_id, ex=RUN_OWNER_TTL_SECONDS)
    await redis_manager.redis.sadd(key, f"{time.time()}|{run_id}")
    await redis_manager.redis.expire(key, RUN_OWNER_TTL_SECONDS)


async def conversation_of(run_id: str) -> str | None:
    """None when nothing is known about the run."""
    return await redis_manager.redis.get(f"{RUN_PREFIX}{run_id}")


async def belongs_to(run_id: str, conversation_id: str) -> bool:
    return await conversation_of(run_id) == conversation_id


async def is_at_work(run_id: str) -> bool:
    """Whether this run is queued or at work. Not while it waits for a person, or once it was stopped before it acted."""
    status = await terminal_status(run_id)
    if status and status != "waiting":
        return False
    began = await begun_thread(run_id)  # only a plan that is carried out has this mark
    if not began and await is_cancellation_requested(run_id):
        return False
    if not status and await conversation_of(run_id):
        # The lock is for when a second try of the job was refused, which ends the job.
        if await is_job_waiting(run_id) or await thread_lock.holder_of(pause_gate.plan_run_thread(run_id)):
            return True
    # After the answer of a reviewer the same run goes on in another job.
    return bool(began) and any(
        [await is_job_waiting(f"plan_step:{approval['id']}") for approval in await approval_dal.list_for_plan(run_id)]
    )


async def running(conversation_ids: list[str]) -> dict[str, str]:
    """By conversation: its newest run that is at work. One without any, or of which nobody can tell, is left out."""
    found: dict[str, str] = {}
    try:
        calls = redis_manager.redis.pipeline(transaction=False)
        for conversation_id in conversation_ids:
            calls.smembers(f"{RUNS_PREFIX}{conversation_id}")
        for conversation_id, runs in zip(conversation_ids, await calls.execute(), strict=True):
            for entry in sorted(runs, key=lambda e: float(e.partition("|")[0]), reverse=True):
                asked_at, _, run_id = entry.partition("|")
                if await is_at_work(run_id):
                    found.setdefault(conversation_id, run_id)
                elif await terminal_status(run_id) != "waiting" and time.time() - float(asked_at) > ON_ITS_WAY.total_seconds():
                    await redis_manager.redis.srem(f"{RUNS_PREFIX}{conversation_id}", entry)
    except Exception as exc:
        logger.error("Runs at work not read: error=%s", type(exc).__name__)
    return found


async def forget(conversation_id: str) -> None:
    """Stop what is queued or at work for a conversation that was just deleted, or waits. A failure is only logged.

    In this order a run that is just being queued ends too: it looks for the mark before it does anything.
    """
    from app.features.agents import waiting_steps
    from app.features.workflow import stop, video_jobs

    thread_id = waiting_steps.plan_thread(conversation_id)
    try:
        await mark_deleted(thread_id)
        await video_jobs.forget_plan(conversation_id)
    except Exception as exc:
        logger.error("Deleted conversation not marked: conversation=%s error=%s", conversation_id, type(exc).__name__)
    await stop.stop_thread(thread_id)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def meta(row: dict[str, Any]) -> dict[str, Any]:
    return row.get("metadata") or {}


def result_id(conversation_id: str, run_id: str) -> str:
    """The id of the row with what came of this run, so that the database takes only one."""
    return str(uuid.uuid5(_RESULT, f"{conversation_id}:{run_id}"))


def result_of(messages: list[dict[str, Any]], conversation_id: str, run_id: str) -> dict[str, Any] | None:
    wanted = result_id(conversation_id, run_id)
    return next((m for m in messages if m["id"] == wanted), None)


async def save_result(dal: Conversations, conversation_id: str, run_id: str, **row: Any) -> bool:
    """Save what came of this run. False when it had a result already, which stays."""
    new = {"id": result_id(conversation_id, run_id), "conversation_id": conversation_id, **row}
    for is_last in (False, True):  # a connection that was idle for long fails once
        try:
            if await dal.get_message(new["id"], conversation_id):
                return False
            await dal.save_message(new)
            return True
        except APIError as exc:
            if exc.code == EXISTS:
                return False
            raise
        except Exception as exc:
            if is_last:
                raise
            logger.warning("Result not saved, trying again: run=%s error=%s", run_id, type(exc).__name__)
    raise AssertionError("not reached")


async def take(dal: Conversations, row: dict[str, Any], run_id: str, **more: Any) -> bool:
    """Let this run have what the row offers. In one step: False when another run has taken it since the row was read."""
    taken = {**meta(row), "taken_by": run_id, "taken_at": datetime.now(UTC).isoformat(), **more}
    return bool(await dal.update_message(
        row["id"], row["conversation_id"], {"metadata": taken}, only={"metadata->>taken_by": meta(row).get("taken_by")},
    ))


async def give_back(dal: Conversations, row: dict[str, Any], run_id: str) -> None:
    """Undo ``take``. The ``row`` is the one from before it."""
    await dal.update_message(
        row["id"], row["conversation_id"], {"metadata": row.get("metadata")}, only={"metadata->>taken_by": run_id},
    )


async def take_back(dal: Conversations, conversation_id: str, run_id: str) -> None:
    """Delete what was kept for a run that never begins, and open again what it had taken. Safe to repeat."""
    for row in await dal.list_messages(conversation_id):
        if run_id in (meta(row).get("run_id"), meta(row).get(FOR_RUN)):
            await dal.delete_message(row["id"], conversation_id)
        elif meta(row).get("taken_by") == run_id:
            as_was = {key: value for key, value in meta(row).items() if key not in _OF_WHO_TOOK_IT}
            await give_back(dal, {**row, "metadata": as_was}, run_id)


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------

Save = Callable[[dict[str, Any]], Awaitable[bool]]  # saves what an event says, if it is a result. See ``save_result``


async def tell(run_id: str, events: AsyncGenerator[dict[str, Any], None], save: Save) -> str:
    """Publish the events of a planning until the person stops it. What it made is saved before anybody hears of it."""
    async def go() -> None:
        async with aclosing(events):
            async for event in events:
                await save(event)
                await publish_event(run_id, event)

    try:
        await run_until_stopped(run_id, go())
    except RunStoppedError:
        await end(run_id, save, {"type": "terminated", "message": STOPPED})
        return "terminated"
    return "completed"


async def end_taken_back(run_id: str) -> str:
    """End a planning whose request is gone: it was taken back, or its conversation is deleted. Returns how."""
    if not await terminal_status(run_id):
        await publish_event(run_id, {"type": "terminated", "message": STOPPED})
    return "terminated"


async def end(run_id: str, save: Save, event: dict[str, Any]) -> None:
    """End a planning from outside with this event, unless it has ended. One that had made its result is done."""
    if await terminal_status(run_id):
        return
    is_new = True
    try:
        is_new = await save(event)
    except Exception as exc:  # whoever reads the conversation ends it: see ``end_lost``
        logger.error("End of a planning not saved: run=%s error=%s", run_id, type(exc).__name__)
    await publish_event(run_id, event if is_new else {"type": "done"})


async def end_lost(dal: Conversations, conversation_id: str, run_id: str, asked_at: Any, save: Save) -> bool:
    """End a planning without a result whose job is gone. Returns whether it has ended now."""
    is_known = await belongs_to(run_id, conversation_id)
    stopped = is_known and await is_cancellation_requested(run_id)
    if (is_known and await is_at_work(run_id)) or (not stopped and is_on_its_way(asked_at)):
        return False
    event = {"type": "terminated", "message": STOPPED} if stopped else {"type": "error", "content": LOST}
    if await save(event):
        logger.warning("A planning was ended when it was read: run=%s", run_id)
        if is_known and not await terminal_status(run_id):
            await publish_event(run_id, event)
    return True
