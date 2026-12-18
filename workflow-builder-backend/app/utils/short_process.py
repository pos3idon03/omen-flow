"""Work on a file of somebody in a process of its own, which ends with the work.

What reads PDF and Office files holds Python's lock, so in a thread it would stop the whole server as
well. It takes much memory, and a bad file can break it: that ends this process and nothing else.
"""

import asyncio
import os
import pickle
import resource
import signal
import time
from collections.abc import Callable, Iterable
from contextlib import nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

MOST = 3  # processes at once
MEMORY = 900 * 1024 * 1024  # bytes of addresses for each. With Word files that is up to 620 MB of real memory
SECONDS = 60  # for one step of the work, such as a page
SECONDS_FOR_A_FILE = 180
MAX_CHARS = 10_000_000  # of the text of a file


@dataclass
class Allowance:
    """What all the work on one file may still take, in one process or more. Waiting for a turn takes nothing."""

    seconds: float = field(default_factory=lambda: SECONDS_FOR_A_FILE)
    bytes: int = field(default_factory=lambda: 2 * MAX_CHARS)  # two for a Greek letter, one for a Latin one


# Of the files of one message, which are read at the same time: one process at once, so that no message takes the
# memory or the turns of several. It is held only while the process works.
turn_in_message: ContextVar[asyncio.Lock | None] = ContextVar("turn_in_message", default=None)
_turns: asyncio.Semaphore | None = None


def _get_turns() -> asyncio.Semaphore:
    """Lazily create the semaphore on first use (must be inside a running loop)."""
    global _turns
    if _turns is None:
        _turns = asyncio.Semaphore(MOST)
    return _turns


def _work(pipe: Connection) -> None:
    """What the other process does."""
    signal.signal(signal.SIGALRM, signal.SIG_DFL)  # ends the process: a handler in Python would wait for the lock
    with suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000")  # without memory this process has to go, not the server
    os.environ["OPENBLAS_NUM_THREADS"] = "1"  # each of its threads reserves addresses, and there is one for each core
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    with pipe:
        seconds, for_all, work, args = pipe.recv()
        end = time.monotonic() + for_all

        def begin_step() -> None:
            signal.setitimer(signal.ITIMER_REAL, max(0.001, min(seconds, end - time.monotonic())))

        begin_step()
        with suppress(Exception):  # it can quote the file, and would be printed
            for made in work(*args):
                signal.setitimer(signal.ITIMER_REAL, 0)
                pipe.send((made, False))
                begin_step()
        pipe.send((None, True))


def _talk(pipe: Connection, allowance: Allowance, *task: Any) -> tuple[list[Any], bool]:
    made: list[Any] = []
    with pipe, suppress(EOFError, OSError):
        pipe.send(task)
        while True:
            data = pipe.recv_bytes(allowance.bytes)  # an OSError when it is more
            one, finished = pickle.loads(data)
            if finished:
                return made, True
            allowance.bytes -= len(data)
            made.append(one)
    return made, False


async def in_short_process(
    work: Callable[..., Iterable[Any]], *args: Any, allowance: Allowance | None = None,
) -> tuple[list[Any], bool]:
    """What ``work`` made, one step after the other, and whether it came to its end. An exception is one.

    Never wait for anything else in ``work``, such as a model: others wait for their turn.
    """
    allowance = allowance or Allowance()
    if allowance.seconds <= 0:
        return [], False
    async with turn_in_message.get() or nullcontext(), _get_turns():
        began = time.monotonic()
        context = get_context("spawn")  # a copy of a process with threads can hang
        here, there = context.Pipe()
        process = context.Process(target=_work, args=(there,), daemon=True)
        process.start()
        there.close()
        try:
            return await asyncio.to_thread(_talk, here, allowance, SECONDS, allowance.seconds, work, args)
        finally:
            process.kill()  # also when nobody waits for it any more, which ends ``_talk`` too
            process.join()
            allowance.seconds -= time.monotonic() - began
