"""One run at a time on a conversation, across the API and the worker.

A run holds its thread from before it reads the checkpoint until its pause, and
the approval for it, are stored. Without that, text typed next to a working run
could answer a question the run has not asked yet.

The hold is a Redis key with an owner token and an expiry. It is renewed while
the run lives, so a crashed process blocks a thread for at most HOLD_SECONDS. A
run that loses its hold is stopped. Every graph run goes through ``Hold.steps``.
"""

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from redis.asyncio.lock import Lock
from redis.exceptions import LockError

from app.features.queue.redis_pool import redis_manager
from app.utils.errors import RunLockLostError, RunLockUnavailableError, ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEY_PREFIX = "thread_run:"
HOLD_SECONDS = 60
RENEW_SECONDS = 15

_END = object()


class Hold:
    """This process's hold on one thread, and the graph that runs under it."""

    def __init__(self, thread_id: str, lock: Lock) -> None:
        self.thread_id = thread_id
        self.lock = lock
        self.lost = False
        self.run: Any = None  # the graph's event iterator
        self.step: asyncio.Task | None = None  # the task that waits for its next event
        self._closing: asyncio.Task | None = None
        self.renewing = asyncio.create_task(self._renew())

    async def _renew(self) -> None:
        clock = asyncio.get_running_loop().time
        safe_until = clock() + HOLD_SECONDS
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            asked = clock()
            try:
                await self.lock.extend(HOLD_SECONDS, replace_ttl=True)
                safe_until = asked + HOLD_SECONDS
            except LockError:
                break  # expired or someone else's
            except Exception as exc:
                logger.warning(
                    "Thread not renewed: thread=%s error=%s", self.thread_id, type(exc).__name__,
                )
                # Stop before the key can expire, not after.
                if clock() + RENEW_SECONDS >= safe_until:
                    break
        logger.error("Run stopped, it lost its thread: thread=%s", self.thread_id)
        self.lost = True
        if self.step:
            self.step.cancel()

    async def steps(self, run: Any) -> AsyncIterator[Any]:
        """The events of a graph ``run``, which ends with this iterator."""
        if self.released:
            raise RuntimeError("the thread was released, so no graph may run on it")
        self.run = run
        try:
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
            await run.aclose()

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
            if self.step and self.step is not caller:
                self.step.cancel()
                await asyncio.wait({self.step})
            if self.run is not None:
                await self.run.aclose()
        except Exception as exc:
            logger.warning("Run not closed: thread=%s error=%s", self.thread_id, type(exc).__name__)
        self.renewing.cancel()
        try:
            await self.lock.release()
        except Exception as exc:  # it expires by itself
            logger.warning(
                "Thread not released: thread=%s error=%s", self.thread_id, type(exc).__name__,
            )
        finally:
            _held.pop(self.thread_id, None)


_held: dict[str, Hold] = {}


async def _acquire(thread_id: str) -> Hold:
    if thread_id in _held:  # also while a run that lost its key is still stopping
        raise ThreadBusyError()
    try:
        lock = redis_manager.redis.lock(
            f"{KEY_PREFIX}{thread_id}", timeout=HOLD_SECONDS, blocking=False, thread_local=False,
        )
        acquired = await lock.acquire()
    except Exception as exc:
        logger.error("Run refused, no lock: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RunLockUnavailableError() from None
    if not acquired:
        raise ThreadBusyError()
    _held[thread_id] = hold = Hold(thread_id, lock)
    return hold


@asynccontextmanager
async def hold(thread_id: str) -> AsyncIterator[Hold]:
    """Hold the thread. Raises ``ThreadBusyError`` or ``RunLockUnavailableError``."""
    held = await _acquire(thread_id)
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
        busy = await redis_manager.redis.exists(f"{KEY_PREFIX}{thread_id}")
    except Exception as exc:
        logger.error("Thread not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RunLockUnavailableError() from None
    if busy:
        raise ThreadBusyError()
