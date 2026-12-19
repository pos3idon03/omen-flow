"""Redis Streams event bus for durable workflow runs.

Each workflow run publishes SSE-shaped events to a Redis Stream keyed by
``run:{run_id}``.  The API server subscribes to the stream and forwards
events to the browser via SSE.  Because events are persisted in Redis,
clients can reconnect after a page refresh and replay from where they
left off using ``last_event_id``.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any, AsyncIterator, Coroutine

from app.features.queue.redis_pool import redis_manager
from app.utils.errors import RunStoppedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

STREAM_PREFIX = "run:"
CANCEL_PREFIX = "run_cancel:"
BEGUN_PREFIX = "run_begun:"
SCHEDULED_PREFIX = "scheduled_run:"
OWNER_PREFIX = "thread_owner:"
QUEUED_PREFIX = "run_queued:"
QUEUE_PREFIX = "thread_queue:"
PLANS_PREFIX = "plan_runs:"
PLAN_ASKED_PREFIX = "plan_asked:"
PLANS_BEGUN_PREFIX = "plans_begun:"
ANSWERED_PREFIX = "plan_answered:"
RUN_OWNER_PREFIX = "run_owner:"
DELETED_PREFIX = "thread_deleted:"
RUN_TTL_SECONDS = 3600
# Longer than a job can live: an answer is queued up to a day after it was given
# (approval_resume.REQUEUE_UNTIL), arq starts a job up to a day after it was
# queued, and the longest one then runs for 4 hours.
BEGUN_TTL_SECONDS = 3 * 24 * 3600
PLANS_TTL_SECONDS = 30 * 24 * 3600  # a plan may wait for its reviewer much longer than a job lives
RUN_OWNER_TTL_SECONDS = PLANS_TTL_SECONDS  # no record of a run is kept for longer
STOP_CHECK_SECONDS = 0.5
STOP_ANSWER_SECONDS = 5
TERMINAL_EVENT_TYPES = frozenset({"done", "interrupted", "interrupt", "terminated", "error", "route_proposal"})
KEEPALIVE_EVENT_TYPE = "__keepalive__"


def _stream_key(run_id: str) -> str:
    return f"{STREAM_PREFIX}{run_id}"


def _cancel_key(run_id: str) -> str:
    return f"{CANCEL_PREFIX}{run_id}"


async def append_event(run_id: str, event: dict[str, Any], expires_in: int | None = None) -> str:
    """Append *event* to the run's Redis Stream. Returns the stream entry ID. See ``run_publisher.publish_event``.

    Without ``expires_in`` a stream keeps the time it has. A new one gets a long one, as its run may never tell its end.
    One that ends in a question to a reviewer stays until the answer, which is refused without it.
    """
    key = _stream_key(run_id)
    call = redis_manager.redis.pipeline(transaction=True)
    call.xadd(key, {"data": json.dumps(event, default=str)})
    if expires_in:
        call.expire(key, expires_in)
    elif event.get("waits_for_reviewer"):
        call.persist(key)
    else:
        call.ttl(key)
    entry_id, left = await call.execute()
    if left == -1:
        try:
            await redis_manager.redis.expire(key, PLANS_TTL_SECONDS)
        except Exception as exc:  # the event is stored, and the next one does this again
            logger.warning("Events of a run not given a time: run=%s error=%s", run_id, type(exc).__name__)
    return entry_id


async def subscribe_events(
    run_id: str,
    last_event_id: str = "0",
    *,
    block_ms: int = 15_000,
    max_idle_cycles: int = 200,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Yield ``(stream_id, event_dict)`` from the run's stream.

    Starts reading after *last_event_id* (``"0"`` = from beginning).
    Stops when a terminal event is encountered or after *max_idle_cycles*
    of no data (i.e. ``block_ms * max_idle_cycles`` total wait).

    Yields keepalive sentinel events on idle cycles so that the SSE
    transport layer can emit comments that keep reverse-proxy connections
    (e.g. nginx ``proxy_read_timeout``) alive during long-running
    workflow operations.
    """
    redis = redis_manager.redis
    key = _stream_key(run_id)
    cursor = last_event_id
    idle_cycles = 0

    while idle_cycles < max_idle_cycles:
        results = await redis.xread({key: cursor}, block=block_ms, count=50)
        if not results:
            idle_cycles += 1
            yield ("", {"type": KEEPALIVE_EVENT_TYPE})
            continue
        idle_cycles = 0
        for _stream_name, entries in results:
            for entry_id, fields in entries:
                cursor = entry_id
                raw = fields.get("data", "{}")
                try:
                    event = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    event = {"type": "unknown", "raw": raw}
                yield entry_id, event
                if event.get("type") in TERMINAL_EVENT_TYPES:
                    return


async def get_run_status(run_id: str) -> dict[str, Any] | None:
    """Peek at the last event in the run's stream to determine status."""
    redis = redis_manager.redis
    key = _stream_key(run_id)
    entries = await redis.xrevrange(key, count=1)
    if not entries:
        return None
    entry_id, fields = entries[0]
    raw = fields.get("data", "{}")
    try:
        event = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        event = {}
    event_type = event.get("type", "running")
    if event_type in TERMINAL_EVENT_TYPES:
        status = "done" if event_type == "done" else event_type
    else:
        status = "running"
    return {"run_id": run_id, "status": status, "last_event_id": entry_id, "last_event": event}


async def terminal_status(run_id: str) -> str | None:
    """How a run ended, in the words of a job's result. None while the app was not told.

    A plan that waits for the user has ended too: the answer starts a run of its own.
    One that waits for a reviewer goes on in another job.
    """
    last = await get_run_status(run_id)
    if last and last["last_event"].get("waits_for_reviewer"):
        return "waiting"
    if last and last["last_event"].get("type") == "execution_paused":
        return "paused"
    if last is None or last["status"] not in TERMINAL_EVENT_TYPES:
        return None
    return {"done": "completed", "interrupt": "interrupted"}.get(last["status"], last["status"])


async def events_of(run_id: str) -> list[dict[str, Any]]:
    """All that was published for a run, in order."""
    entries = await redis_manager.redis.xrevrange(_stream_key(run_id))
    return [json.loads(fields.get("data", "{}")) for _, fields in reversed(entries)]


async def steps_that_waited(run_id: str) -> set[int]:
    """The steps of a plan's run of which its stream says that they waited for a reviewer."""
    return {event["step"] for event in await events_of(run_id) if event.get("waits_for_reviewer")}


async def mark_begun(run_id: str, thread_id: str, started_at: datetime | None = None) -> None:
    """Store that the graph of a run begins. From here on the run must not be repeated.

    ``started_at`` is the time that the run's activity records have. It is kept for as long as a request that
    started the run (``run_requests.claim``): whoever withdraws that one must not read that nothing has begun.
    """
    mark = f"{(started_at or datetime.now(UTC)).isoformat()}|{thread_id}"
    await redis_manager.redis.set(f"{BEGUN_PREFIX}{run_id}", mark, ex=RUN_OWNER_TTL_SECONDS)


async def _begun(run_id: str) -> tuple[str | None, str | None]:
    mark = await redis_manager.redis.get(f"{BEGUN_PREFIX}{run_id}")
    if mark is None:
        return None, None
    time, bar, thread_id = mark.partition("|")
    return (time, thread_id) if bar else (None, mark)  # a mark from before it had a time


async def begun_thread(run_id: str) -> str | None:
    """The thread on which the graph of this run began, if it did."""
    return (await _begun(run_id))[1]


async def begun_at(run_id: str) -> datetime | None:
    """When the graph of this run began, if it did."""
    time, _ = await _begun(run_id)
    return datetime.fromisoformat(time) if time else None


async def set_run_owner(run_id: str, user_id: str) -> None:
    """Store whom the conversation of a run belongs to (see ``auth.ownership``). Before its job is queued."""
    await redis_manager.redis.set(f"{RUN_OWNER_PREFIX}{run_id}", user_id, ex=RUN_OWNER_TTL_SECONDS)


async def run_owner(run_id: str) -> str | None:
    """See ``set_run_owner``. None for a run that nothing is known about."""
    return await redis_manager.redis.get(f"{RUN_OWNER_PREFIX}{run_id}")


async def mark_deleted(thread_id: str) -> None:
    """Store that the conversation of this thread is deleted: its runs write no more to it, for as long as one can live."""
    await redis_manager.redis.set(f"{DELETED_PREFIX}{thread_id}", "1", ex=BEGUN_TTL_SECONDS)


async def is_deleted(thread_id: str) -> bool:
    return await redis_manager.redis.exists(f"{DELETED_PREFIX}{thread_id}") > 0


async def mark_queued(run_id: str, thread_id: str, asker: str | None = None) -> None:
    """Store where a run will begin, and the run whose question it answers. Before its job is queued."""
    key = f"{QUEUE_PREFIX}{thread_id}"
    await redis_manager.redis.set(f"{QUEUED_PREFIX}{run_id}", f"{asker or ''}|{thread_id}", ex=BEGUN_TTL_SECONDS)
    await redis_manager.redis.sadd(key, run_id)
    await redis_manager.redis.expire(key, BEGUN_TTL_SECONDS)


async def queued_on(run_id: str) -> tuple[str | None, str | None]:
    """The thread of ``mark_queued``, and the run whose question this one answers."""
    asker, _, thread_id = (await redis_manager.redis.get(f"{QUEUED_PREFIX}{run_id}") or "").partition("|")
    return thread_id or None, asker or None


async def queued_or_held(thread_ids: list[str]) -> dict[str, tuple[set[str], str | None]]:
    """By thread, in one call: the runs of ``mark_queued``, of which some may be over, and the value of its lock."""
    from app.features.workflow.thread_lock import KEY_PREFIX  # which uses the flags here

    calls = redis_manager.redis.pipeline(transaction=False)
    for thread_id in thread_ids:
        calls.smembers(f"{QUEUE_PREFIX}{thread_id}")
        calls.get(f"{KEY_PREFIX}{thread_id}")
    found = await calls.execute()
    return {thread_id: (found[2 * i], found[2 * i + 1]) for i, thread_id in enumerate(thread_ids)}


async def queued_for(thread_id: str) -> set[str]:
    """The runs of ``mark_queued`` for this thread that have neither begun nor ended. The others are forgotten."""
    key = f"{QUEUE_PREFIX}{thread_id}"
    runs = await redis_manager.redis.smembers(key)
    over = {run_id for run_id in runs if await begun_thread(run_id) or await terminal_status(run_id)}
    if over:
        await redis_manager.redis.srem(key, *over)
    return runs - over


# The stop flags of the owner and of the run that takes over are read in the same
# step as the change, so a stop comes either before it, and refuses it, or after
# it, and finds the new owner. The owner's flag has no key of its own in KEYS: this
# needs a Redis that is not a cluster, as arq does.
CLAIM_SCRIPT = """
if redis.call('exists', KEYS[2]) == 1 then return ARGV[1] end
local owner = redis.call('get', KEYS[1])
if ARGV[2] == '1' and owner and redis.call('exists', ARGV[3] .. owner) == 1 then return owner end
redis.call('set', KEYS[1], ARGV[1], 'EX', ARGV[4])
return false
"""


async def claim_thread(thread_id: str, run_id: str, *, answers: bool) -> str | None:
    """Make this run the owner of the thread: what the thread asks from here on is asked by this run.

    Returns the stopped run because of which that was refused, and nothing has
    changed then: this one, or, when it ``answers`` the question of the owner, that
    one. Only for the holder of the thread, just before its graph begins.
    """
    return await redis_manager.redis.eval(
        CLAIM_SCRIPT, 2, f"{OWNER_PREFIX}{thread_id}", _cancel_key(run_id),
        run_id, int(answers), CANCEL_PREFIX, BEGUN_TTL_SECONDS,
    )


async def take_answer(pause: str, run_id: str) -> bool:
    """Let this run be the only one that goes on from this pause of a plan. True again for the same run."""
    key = f"{ANSWERED_PREFIX}{pause}"
    await redis_manager.redis.set(key, run_id, nx=True, ex=PLANS_TTL_SECONDS)
    return await redis_manager.redis.get(key) == run_id


async def has_answer(pause: str, run_id: str) -> bool:
    """Whether ``take_answer`` has given this run the pause."""
    return await redis_manager.redis.get(f"{ANSWERED_PREFIX}{pause}") == run_id


async def give_answer_back(pause: str, run_id: str) -> None:
    """Undo ``take_answer``, for a run that does nothing. Nobody else changes what this run has."""
    if await has_answer(pause, run_id):
        await redis_manager.redis.delete(f"{ANSWERED_PREFIX}{pause}")


async def give_thread_back(thread_id: str, run_id: str, owner: str) -> None:
    """Make ``owner`` the owner of the thread again, if ``run_id`` is it, which does nothing."""
    if await owner_of(thread_id) == run_id:
        await redis_manager.redis.set(f"{OWNER_PREFIX}{thread_id}", owner, ex=BEGUN_TTL_SECONDS)


async def adopt_thread(thread_id: str, run_id: str) -> str:
    """Give a thread without an owner this one, to stop it. Returns the owner it has now.

    Its question is from before owners were stored, or from long ago.
    """
    await redis_manager.redis.set(f"{OWNER_PREFIX}{thread_id}", run_id, nx=True, ex=BEGUN_TTL_SECONDS)
    return await owner_of(thread_id)


async def add_plan_run(thread_id: str, run_id: str) -> None:
    """Remember the run of a plan by the thread that Live Runs shows for its conversation."""
    key = f"{PLANS_PREFIX}{thread_id}"
    await redis_manager.redis.sadd(key, run_id)
    await redis_manager.redis.expire(key, PLANS_TTL_SECONDS)


async def plan_runs(thread_id: str) -> set[str]:
    """The runs of ``add_plan_run``, also those that have ended."""
    return await redis_manager.redis.smembers(f"{PLANS_PREFIX}{thread_id}")


async def mark_plan_asked(run_id: str) -> None:
    """Store when the user asked for this run of a plan, once. It may wait in the queue for long."""
    await redis_manager.redis.set(f"{PLAN_ASKED_PREFIX}{run_id}", str(time.time()), nx=True, ex=PLANS_TTL_SECONDS)


async def _plan_asked_at(run_id: str) -> float:
    return float(await redis_manager.redis.get(f"{PLAN_ASKED_PREFIX}{run_id}") or 0)  # 0: from long ago


async def mark_plan_begun(thread_id: str, run_id: str) -> None:
    """Remember that this run of a plan has begun, in the order in which the conversation's plans were asked for."""
    key = f"{PLANS_BEGUN_PREFIX}{thread_id}"
    await mark_plan_asked(run_id)
    await redis_manager.redis.zadd(key, {run_id: await _plan_asked_at(run_id)})
    await redis_manager.redis.expire(key, PLANS_TTL_SECONDS)


async def has_newer_plan(thread_id: str, run_id: str) -> bool:
    """Whether a plan that was asked for after this run has begun in its conversation. False when Redis cannot say it."""
    try:
        asked_at = await _plan_asked_at(run_id)
        return await redis_manager.redis.zcount(f"{PLANS_BEGUN_PREFIX}{thread_id}", f"({asked_at}", "+inf") > 0
    except Exception as exc:
        logger.warning("Newer plans not looked for: run=%s error=%s", run_id, type(exc).__name__)
        return False


async def owner_of(thread_id: str) -> str | None:
    """The last run whose graph began on this thread: the one that its question belongs to."""
    return await redis_manager.redis.get(f"{OWNER_PREFIX}{thread_id}")


async def is_thread_stopped(thread_id: str) -> bool:
    """Whether the user stopped the last run of this thread: nothing that it asked may be answered."""
    owner = await owner_of(thread_id)
    return bool(owner) and await is_cancellation_requested(owner)


async def secret_of_job(job_id: str) -> uuid.UUID:
    """A random value that is the same for every try of this job. It must not be logged.

    The id of a scheduled job can be worked out from its schedule, which every
    user can read, so the ids of its run come from this value instead.
    """
    key = f"{SCHEDULED_PREFIX}{job_id}"
    await redis_manager.redis.set(key, str(uuid.uuid4()), nx=True, ex=BEGUN_TTL_SECONDS)
    return uuid.UUID(await redis_manager.redis.get(key))


async def request_cancellation(run_id: str) -> None:
    """Signal the worker to cancel a run.

    The flag is never removed, it expires: until then no job can start the run.
    """
    redis = redis_manager.redis
    await redis.set(_cancel_key(run_id), "1", ex=BEGUN_TTL_SECONDS)


async def is_cancellation_requested(run_id: str) -> bool:
    """Check if cancellation has been requested for a run."""
    redis = redis_manager.redis
    return await redis.exists(_cancel_key(run_id)) > 0


async def was_stopped(run_id: str) -> bool:
    """``is_cancellation_requested``, or False when Redis cannot say it."""
    try:
        async with asyncio.timeout(STOP_ANSWER_SECONDS):
            return await is_cancellation_requested(run_id)
    except Exception as exc:
        logger.warning("Stop not checked: run=%s error=%s", run_id, type(exc).__name__)
        return False


async def was_thread_stopped(thread_id: str) -> bool:
    """``is_thread_stopped``, or False when Redis cannot say it."""
    try:
        async with asyncio.timeout(STOP_ANSWER_SECONDS):
            return await is_thread_stopped(thread_id)
    except Exception as exc:
        logger.warning("Stop not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        return False


async def run_until_stopped(run_id: str, work: Coroutine[Any, Any, Any]) -> Any:
    """The result of ``work``, which is cancelled as soon as the user asks for it.

    Then ``RunStoppedError`` is raised, after ``work`` has ended; ``work`` does
    not even begin when that was asked before. A cancellation from elsewhere,
    such as a worker shutdown, is passed on to ``work`` and raised.
    """
    begins = False
    try:
        begins = not await was_stopped(run_id)
    finally:
        if not begins:
            work.close()
    if not begins:
        raise RunStoppedError()
    task = asyncio.create_task(work)
    stopped = False
    try:
        while not task.done():
            if not stopped and await was_stopped(run_id):
                stopped = True
                task.cancel()
            await asyncio.wait({task}, timeout=STOP_CHECK_SECONDS)
    except asyncio.CancelledError:
        task.cancel()
        await asyncio.wait({task})
        if not task.cancelled() and (error := task.exception()):
            logger.warning("Run ended with an error: run=%s error=%s", run_id, type(error).__name__)
        raise
    if stopped and (task.cancelled() or task.exception()):
        raise RunStoppedError()
    return task.result()
