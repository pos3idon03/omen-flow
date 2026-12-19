"""One press of Send starts one run at most, also when its request arrives twice, or after the client gave up on it.

What came of a request is kept in Redis by the person who sent it, for as long as
the records of a run. It is claimed before anything else happens. A claim whose
server crashed stays until the request is withdrawn: then it is found out whether its run had begun.
One that was withdrawn is kept for a day only: a browser sends a request once, and after that only withdraws it.
"""

import asyncio
import json
from typing import Any

from app.features.auth.ownership import PLAN_THREAD
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import chat_turns
from app.features.workflow.run_event_stream import (
    RUN_OWNER_TTL_SECONDS,
    begun_thread,
    get_run_status,
    queued_on,
    request_cancellation,
    terminal_status,
)
from app.utils.errors import RequestBeingStartedError, RequestWithdrawnError
from app.utils.logger import get_logger

logger = get_logger(__name__)

REQUEST_PREFIX = "run_request:"
WAIT_SECONDS = 10.0  # for another request with the same id that is just being started
_LOOK_EVERY = 0.05

_WITHDRAWN = {"withdrawn": True}
WITHDRAWN_TTL_SECONDS = 24 * 3600

# Only what is still there as it was read is replaced, or deleted without a new value.
SWAP_SCRIPT = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] == '' then redis.call('del', KEYS[1]) else redis.call('set', KEYS[1], ARGV[2], 'EX', ARGV[3]) end
return 1
"""


def _key(user_id: str, request_id: str) -> str:
    return f"{REQUEST_PREFIX}{user_id}:{request_id}"


def _life_of(value: dict[str, Any] | None) -> int:
    return WITHDRAWN_TTL_SECONDS if value == _WITHDRAWN else RUN_OWNER_TTL_SECONDS


async def _swap(key: str, known: dict[str, Any], new: dict[str, Any] | None) -> None:
    await redis_manager.redis.eval(SWAP_SCRIPT, 1, key, json.dumps(known), json.dumps(new) if new else "", _life_of(new))


async def _take(key: str, value: dict[str, Any]) -> dict[str, Any] | None:
    """Store ``value`` if nothing is known of the request yet. Otherwise what is known, once it is started or refused."""
    until = asyncio.get_running_loop().time() + WAIT_SECONDS
    while True:
        if await redis_manager.redis.set(key, json.dumps(value), nx=True, ex=_life_of(value)):
            return None
        known = json.loads(await redis_manager.redis.get(key) or "null")
        if known and ("starting" not in known or asyncio.get_running_loop().time() >= until):
            return known
        await asyncio.sleep(_LOOK_EVERY)


async def claim(user_id: str, request_id: str, run_id: str) -> dict[str, Any] | None:
    """None: this request is the first, and starts ``run_id``. Otherwise the answer that the first one got."""
    known = await _take(_key(user_id, request_id), {"starting": run_id})
    if known == _WITHDRAWN:
        raise RequestWithdrawnError()
    if known and "starting" in known:
        raise RequestBeingStartedError()
    return known


async def started(user_id: str, request_id: str, answer: dict[str, Any]) -> None:
    """Never raises, as the run is queued. Without this note the request stays claimed, so it starts nothing else."""
    try:
        await _swap(_key(user_id, request_id), {"starting": answer["run_id"]}, answer)
    except Exception as exc:
        logger.error("Answer to a request not kept: run=%s error=%s", answer["run_id"], type(exc).__name__)


async def release(user_id: str, request_id: str) -> None:
    """The request was refused, so it may be tried again. One that was withdrawn meanwhile stays withdrawn."""
    key = _key(user_id, request_id)
    known = json.loads(await redis_manager.redis.get(key) or "null")
    if known and "starting" in known:
        await _swap(key, known, None)


async def withdraw(user_id: str, request_id: str) -> dict[str, Any]:
    """Make sure that the request never starts. When it has, this is the answer that it got.

    What a conversation of plans or of the agent planner keeps for a run that never begins is taken back. When that
    fails this raises, and the request is as before: the client asks again.
    """
    from app.features.agents import plan_conversation

    key = _key(user_id, request_id)
    known = await _take(key, _WITHDRAWN)
    if known and "starting" in known:  # its server crashed, or is very slow
        answer = await _begun_or_never(known["starting"])
        if not answer:
            await plan_conversation.take_back(known["starting"])
        await _swap(key, known, answer or _WITHDRAWN)
        return answer
    return {} if known in (None, _WITHDRAWN) else known


async def _begun_or_never(run_id: str) -> dict[str, Any]:
    """End this run before it begins, and return nothing. When it had begun it is stopped, and this names it.

    In this order there is no gap: a run is marked as begun before its graph claims the thread, and
    ``claim_thread`` refuses a run with the flag. So one without the mark now does nothing any more, even if
    its job still waits or prepares.
    A planning has no mark. What it made says that it ran, longer than its events do.
    """
    from app.features.agents import plan_conversation

    await request_cancellation(run_id)
    thread_id = await begun_thread(run_id)
    if thread_id is None and await terminal_status(run_id) in (None, "terminated"):
        if not (made_in := await plan_conversation.made_in(run_id)):
            return {}
        thread_id = f"{PLAN_THREAD}{made_in}"
    thread_id = thread_id or (await queued_on(run_id))[0] or ""
    conversation_id, message_id = await chat_turns.place_of(run_id)
    if thread_id.startswith(PLAN_THREAD):
        conversation_id = thread_id.removeprefix(PLAN_THREAD)
    return {
        "run_id": run_id, "thread_id": thread_id, "status": "queued",
        "message_id": message_id, "conversation_id": conversation_id,
    }


async def never_begins(run_id: str) -> bool:
    """After the queue gave no answer: whether the run has not begun. Then it never will, even if its job still arrives."""
    await request_cancellation(run_id)
    return await begun_thread(run_id) is None and await get_run_status(run_id) is None
