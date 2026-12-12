"""One run at a time on a conversation, across the API and the worker.

A run holds its thread from before it reads the checkpoint until its pause, and
the approval for it, are stored. Without that, text typed next to a working run
could answer a question the run has not asked yet.

The hold is a Redis key with an owner token and an expiry. It is renewed while
the run lives, so a crashed process blocks a thread for at most HOLD_SECONDS. A
run that loses its hold is stopped. Every graph run goes through ``Hold.steps``.

No call to Redis waits longer than CALL_SECONDS: a connection that stays silent
counts as a failure, so a run always ends before its key does.
"""

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable

from redis.asyncio.lock import Lock
from redis.exceptions import LockError

from app.features.queue.redis_pool import redis_manager
from app.features.workflow.run_event_stream import own_thread
from app.utils.errors import RunLockLostError, RunLockUnavailableError, ThreadBusyError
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

    def __init__(self, thread_id: str, lock: Lock, taken_at: float, settle: Settle | None) -> None:
        self.thread_id = thread_id
        self.lock = lock
        self.lost = False
        self.run: Any = None  # the graph's event iterator
        self.step: asyncio.Task | None = None  # the task that waits for its next event
        self.run_id = uuid.uuid4().hex  # of the run that holds it; one that a job gave is set by the holder
        self.at_end: Settle | None = None  # done before the release, however the run ended
        self._owned = False
        self._settle = settle
        self._run_closing = asyncio.Lock()
        self._ending: asyncio.Task | None = None  # what ``finish`` does after the run
        self._closing: asyncio.Task | None = None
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

    async def own(self) -> str | None:
        """Store that the questions of the thread are this run's from here on. Returns whose they were."""
        before = await _answered(own_thread(self.thread_id, self.run_id))
        self._owned = True
        return before

    async def steps(self, run: Any) -> AsyncIterator[Any]:
        """The events of a graph ``run``, which ends with this iterator."""
        if self.released:
            raise RuntimeError("the thread was released, so no graph may run on it")
        self.run, self._ending = run, None
        try:
            if not self._owned:
                try:
                    await self.own()
                except Exception as exc:
                    logger.error("Run refused, not stored: thread=%s error=%s", self.thread_id, type(exc).__name__)
                    raise RunLockUnavailableError() from None
            while True:
                if self.lost:
                    raise RunLockLostError()
                self.step = asyncio.current_task()
                try:
                    event = await anext(run, _END)
                except asyncio.CancelledError:
                    if not self.lost:
                        raise
                    self.step.uncancel()
                    raise RunLockLostError() from None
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
        try:
            await _answered(self.lock.release())
        except Exception as exc:  # it expires by itself
            logger.warning(
                "Thread not released: thread=%s error=%s", self.thread_id, type(exc).__name__,
            )
        finally:
            _held.pop(self.thread_id, None)


_held: dict[str, Hold] = {}


async def _take(lock: Lock) -> bool:
    # The token is kept before Redis has it, so ``_undo`` can use it whatever happens.
    lock.local.token = uuid.uuid4().hex.encode()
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


async def _acquire(thread_id: str, settle: Settle | None) -> Hold:
    if thread_id in _held:  # also while a run that lost its key is still stopping
        raise ThreadBusyError()
    asked = asyncio.get_running_loop().time()
    lock = taking = None
    try:
        lock = redis_manager.redis.lock(
            f"{KEY_PREFIX}{thread_id}", timeout=HOLD_SECONDS, blocking=False, thread_local=False,
        )
        taking = asyncio.create_task(_take(lock))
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
    _held[thread_id] = held = Hold(thread_id, lock, asked, settle)
    return held


@asynccontextmanager
async def hold(thread_id: str, settle: Settle | None = None) -> AsyncIterator[Hold]:
    """Hold the thread. Raises ``ThreadBusyError`` or ``RunLockUnavailableError``.

    ``settle`` is done before the thread is released when the run on it was cut
    off: when nothing, or nothing that succeeded, was done with ``Hold.finish``.
    """
    held = await _acquire(thread_id, settle)
    try:
        yield held
    finally:
        await held.release()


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
