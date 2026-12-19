"""One run at a time on a conversation, across the API and the worker.

A run holds its thread from before it reads the checkpoint until its pause, and
the approval for it, are stored. Without that, text typed next to a working run
could answer a question the run has not asked yet.

The hold is a Redis key with an owner token and an expiry. It is renewed while
the run lives, so a crashed process blocks a thread for at most HOLD_SECONDS. A
run that loses its hold is stopped. Every graph run goes through ``Hold.steps``,
which makes it the owner of the thread first, and ends it when the user stops it.
The key names the run, so a stop of the thread finds the run that has it.

No call to Redis waits longer than CALL_SECONDS: a connection that stays silent
counts as a failure, so a run always ends before its key does.
"""

import asyncio
import uuid
from contextlib import asynccontextmanager, suppress
from typing import Any, AsyncIterator, Awaitable, Callable

from redis.asyncio.lock import Lock
from redis.exceptions import LockError

from app.features.queue.redis_pool import redis_manager
from app.features.workflow.run_event_stream import STOP_CHECK_SECONDS, claim_thread, was_stopped
from app.utils.errors import (
    QuestionStoppedError,
    RunLockLostError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEY_PREFIX = "thread_run:"
HOLD_SECONDS = 60
RENEW_SECONDS = 15
CALL_SECONDS = 5
SETTLE_SECONDS = 15

_END = object()

Settle = Callable[[], Awaitable[None]]


async def _answered(call: Awaitable[Any]) -> Any:
    """What Redis answers. ``TimeoutError`` when it does not."""
    async with asyncio.timeout(CALL_SECONDS):
        return await call


class Hold:
    """This process's hold on one thread, and the graph that runs under it."""

    def __init__(self, thread_id: str, run_id: str, lock: Lock, taken_at: float, settle: Settle | None) -> None:
        self.thread_id = thread_id
        self.lock = lock
        self.lost = False
        self.stopped = False  # by the user
        self.watched = False  # someone else cancels the run when the user stops it
        self.answers = False  # the graph goes on from a question, which another run may have asked
        self.approved: str | None = None  # the question whose yes lets the graph act
        self.run: Any = None  # the graph's event iterator
        self.step: asyncio.Task | None = None  # the task that waits for its next event
        self.run_id = run_id
        self.note = ""  # what the sender of the message must know before its answer
        self.at_end: Settle | None = None  # done before the release, however the run ended
        self._owned = False
        self._settle = settle
        self._run_closing = asyncio.Lock()
        self._ending: asyncio.Task | None = None  # what ``finish`` does after the run
        self._closing: asyncio.Task | None = None
        self._watching: asyncio.Task | None = None
        self.renewing = asyncio.create_task(self._renew(taken_at + HOLD_SECONDS))

    async def _renew(self, safe_until: float) -> None:
        clock = asyncio.get_running_loop().time
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            asked = clock()
            try:
                await _answered(self.lock.extend(HOLD_SECONDS, replace_ttl=True))
                safe_until = asked + HOLD_SECONDS
            except LockError:
                break  # expired or someone else's
            except Exception as exc:
                logger.warning(
                    "Thread not renewed: thread=%s error=%s", self.thread_id, type(exc).__name__,
                )
                # Stop while the key still exists, if another failure would come too late.
                if clock() + RENEW_SECONDS + CALL_SECONDS >= safe_until:
                    break
        logger.error("Run stopped, it lost its thread: thread=%s", self.thread_id)
        self.lost = True
        await self._stop_run()

    async def _stop_run(self, caller: asyncio.Task | None = None) -> None:
        """End the graph and its steps, whether or not someone waits for its next event."""
        if self.step and self.step is not caller:
            self.step.cancel()
            await asyncio.wait({self.step})
        await self._close_run()

    async def _close_run(self) -> None:
        async with self._run_closing:
            if self.run is not None:
                await self.run.aclose()

    async def claim(self) -> None:
        """Become the owner of the thread, once. The graph must not begin when this raises.

        ``RunStoppedError`` when the user stopped this run, and
        ``QuestionStoppedError`` when the run stopped whose question it answers.
        """
        if self._owned:
            return
        stopped = await _answered(claim_thread(self.thread_id, self.run_id, answers=self.answers))
        if stopped:
            raise RunStoppedError() if stopped == self.run_id else QuestionStoppedError()
        self._owned = True

    async def _watch(self) -> None:
        while not await was_stopped(self.run_id):
            await asyncio.sleep(STOP_CHECK_SECONDS)
        self.stopped = True
        await self._stop_run()

    def _ensure_wanted(self) -> None:
        if self.stopped:
            raise RunStoppedError()
        if self.lost:
            raise RunLockLostError()

    async def steps(self, run: Any) -> AsyncIterator[Any]:
        """The events of a graph ``run``, which ends with this iterator."""
        if self.released:
            raise RuntimeError("the thread was released, so no graph may run on it")
        self.run, self._ending = run, None
        try:
            try:
                await self.claim()
            except (RunStoppedError, QuestionStoppedError):
                raise
            except Exception as exc:
                logger.error("Run refused, not stored: thread=%s error=%s", self.thread_id, type(exc).__name__)
                raise RunLockUnavailableError() from None
            if not self.watched and self._watching is None:
                self._watching = asyncio.create_task(self._watch())
            while True:
                self._ensure_wanted()
                self.step = asyncio.current_task()
                try:
                    event = await anext(run, _END)
                except asyncio.CancelledError:
                    if not (self.lost or self.stopped):
                        raise
                    self.step.uncancel()
                    self._ensure_wanted()
                finally:
                    self.step = None
                if event is _END:
                    return
                yield event
        finally:
            await self._close_run()

    async def finish(self, work: Callable[[], Awaitable[Any]]) -> Any:
        """Do ``work`` after the run, to its end: also when the caller is cancelled.

        The thread is not released before. A second call for the same run waits
        for the first and returns the same.
        """
        if self._ending is None:
            self._ending = asyncio.create_task(self._finish(work, asyncio.current_task()))
        return await asyncio.shield(self._ending)

    async def _finish(self, work: Callable[[], Awaitable[Any]], caller: asyncio.Task | None) -> Any:
        await self._stop_run(caller)
        return await work()

    @property
    def released(self) -> bool:
        return self._closing is not None

    async def release(self) -> None:
        """Let the next message in. The graph is stopped first, if it still runs.

        Called just before a run's last event is sent, because people answer
        it at once, and again, harmlessly, when the run is done. It works in a
        task of its own, so a cancelled caller cannot interrupt it half way.
        """
        if self._closing is None:
            self._closing = asyncio.create_task(self._close(asyncio.current_task()))
        await asyncio.shield(self._closing)

    async def _close(self, caller: asyncio.Task | None) -> None:
        try:
            await self._stop_run(caller)
            if self._ending:
                await asyncio.wait({self._ending})
            finished = self._ending and not self._ending.cancelled() and not self._ending.exception()
            if self._settle and not finished and not self.lost:
                async with asyncio.timeout(SETTLE_SECONDS):
                    await self._settle()
            if self.at_end and not self.lost:
                async with asyncio.timeout(SETTLE_SECONDS):
                    await self.at_end()
        except Exception as exc:
            logger.warning("Run not closed: thread=%s error=%s", self.thread_id, type(exc).__name__)
        self.renewing.cancel()
        if self._watching:
            self._watching.cancel()
        try:
            await _answered(self.lock.release())
        except Exception as exc:  # it expires by itself
            logger.warning(
                "Thread not released: thread=%s error=%s", self.thread_id, type(exc).__name__,
            )
        finally:
            _held.pop(self.thread_id, None)


_held: dict[str, Hold] = {}


async def _take(lock: Lock, run_id: str | None) -> bool:
    # The token is kept before Redis has it, so ``_undo`` can use it whatever happens.
    lock.local.token = f"{run_id or ''}:{uuid.uuid4().hex}".encode()
    return await _answered(lock.do_acquire(lock.local.token))


async def _undo(taking: asyncio.Task, lock: Lock) -> None:
    """Remove the key of a take whose answer nobody has seen, if Redis stored it."""
    await asyncio.wait({taking})
    try:
        await _answered(lock.release())
    except Exception:  # nothing was stored, or it expires by itself
        pass


_undoing: set[asyncio.Task] = set()  # the event loop keeps no reference of its own


def _start_undo(taking: asyncio.Task, lock: Lock) -> asyncio.Task:
    task = asyncio.create_task(_undo(taking, lock))
    _undoing.add(task)
    task.add_done_callback(_undoing.discard)
    return task


async def holder_of(thread_id: str) -> str | None:
    """The run that has the thread. None when it is free, or held only to look at it or to end something."""
    return run_of(await _answered(redis_manager.redis.get(f"{KEY_PREFIX}{thread_id}")))


def run_of(token: str | bytes | None) -> str | None:
    """The run in the value of a lock, which ``holder_of`` reads."""
    return (token.decode() if isinstance(token, bytes) else token or "").rpartition(":")[0] or None


async def free_those_of_runs() -> None:
    """Let go of the threads that runs of a killed worker still hold. Only as the worker starts.

    What only looks at a thread, also in the API, keeps it.
    shortcut: one worker only. With several, each needs to name itself in its locks.
    """
    async for key in redis_manager.redis.scan_iter(f"{KEY_PREFIX}*", count=1000):
        token = await redis_manager.redis.get(key)
        if not run_of(token):
            continue
        lock = redis_manager.redis.lock(key, thread_local=False)
        lock.local.token = token
        with suppress(LockError):  # it has expired, and somebody else has the thread now
            await lock.release()
            logger.warning("Thread of a killed run freed: thread=%s", lock.name)


async def _acquire(thread_id: str, settle: Settle | None, run_id: str | None) -> Hold:
    if thread_id in _held:  # also while a run that lost its key is still stopping
        raise ThreadBusyError()
    asked = asyncio.get_running_loop().time()
    lock = taking = None
    try:
        lock = redis_manager.redis.lock(
            f"{KEY_PREFIX}{thread_id}", timeout=HOLD_SECONDS, blocking=False, thread_local=False,
        )
        taking = asyncio.create_task(_take(lock, run_id))
        acquired = await asyncio.shield(taking)
    except asyncio.CancelledError:
        if taking:
            await asyncio.shield(_start_undo(taking, lock))
        raise
    except Exception as exc:
        if taking:
            _start_undo(taking, lock)
        logger.error("Run refused, no lock: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RunLockUnavailableError() from None
    if not acquired:
        raise ThreadBusyError()
    _held[thread_id] = held = Hold(thread_id, run_id or uuid.uuid4().hex, lock, asked, settle)
    return held


@asynccontextmanager
async def hold(
    thread_id: str, settle: Settle | None = None, run_id: str | None = None,
) -> AsyncIterator[Hold]:
    """Hold the thread, for ``run_id`` when a run needs it. Raises ``ThreadBusyError`` or ``RunLockUnavailableError``.

    ``settle`` is done before the thread is released when the run on it was cut
    off: when nothing, or nothing that succeeded, was done with ``Hold.finish``.
    """
    held = await _acquire(thread_id, settle, run_id)
    try:
        yield held
    finally:
        await held.release()


def goes_on_from_question(thread_id: str, approved: str | None = None) -> None:
    """The run on this thread answers a question, so it may begin only if the run that asked was not stopped.

    ``approved`` is that question, when the answer lets an action run.
    """
    if held := _held.get(thread_id):  # without one, no graph may run anyway
        held.answers, held.approved = True, approved


def approved_on(thread_id: str) -> str | None:
    """The question whose yes the graph on this thread has begun with."""
    held = _held.get(thread_id)
    return held.approved if held and held._owned else None


def current(thread_id: str) -> Hold:
    """The hold under which a run on this thread works in this process."""
    if held := _held.get(thread_id):
        return held
    raise RuntimeError("a graph may run only while its thread is held")


async def ensure_free(thread_id: str | None) -> None:
    """Refuse early, before a job is queued. The job takes the hold itself."""
    if not thread_id:
        return
    try:
        busy = await _answered(redis_manager.redis.exists(f"{KEY_PREFIX}{thread_id}"))
    except Exception as exc:
        logger.error("Thread not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RunLockUnavailableError() from None
    if busy:
        raise ThreadBusyError()
