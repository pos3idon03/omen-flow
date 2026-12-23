"""Counts each finished call of a model, whoever makes it: one ``llm_response`` line in the activity log.

``CallCounter`` is on the model itself, so a call that is made without the callbacks of its run counts too. Who makes the
call is in a context variable: ``calls_of`` is put around whatever asks a model, and the innermost one counts. A call of
LiteLLM itself is inside ``counted_answer``.

Not counted: the models of a knowledge graph (``graph_extractor``: LlamaIndex asks them and does not say what they used),
and what is not paid by tokens: voice messages (``voice_transcriber``) and OCR models such as Mistral's (``ocr_extractor``).
"""

import asyncio
import functools
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import LLMResult

from app.utils.logger import get_logger

logger = get_logger(__name__)

NO_RUN = "no_run"  # the "thread_id" of the calls that belong to no run
_PATIENCE_SECONDS = 1.0  # how long a call waits for its line. The line is written all the same

_LAST_PATIENCE_SECONDS = 5.0  # how long a process that ends waits for the lines. Docker gives it 10 s

_saving: set[asyncio.Task] = set()  # a task that nobody holds can be lost


@dataclass(frozen=True)
class Caller:
    """Who asks a model, as the activity log has it."""

    source: str
    actor_name: str = ""
    node_name: str = ""
    node_type: str = ""
    thread_id: str = ""
    workflow_id: str | None = None
    workflow_name: str = ""


_NOBODY = Caller("other")
_caller: ContextVar[Caller | None] = ContextVar("model_caller", default=None)
_waits: ContextVar[bool] = ContextVar("waits_for_lines", default=True)


def current_caller() -> Caller:
    """Whose calls are counted here."""
    return _caller.get() or _NOBODY


@contextmanager
def calls_of(caller: Caller) -> Iterator[None]:
    """The calls inside are made by ``caller``. Never around a ``yield`` of an async generator: whoever reads it would
    get the caller too. Without a thread of its own, ``caller`` works for the run that it is in."""
    outer = _caller.get()
    if outer and not caller.thread_id:
        caller = replace(
            caller, thread_id=outer.thread_id, workflow_id=caller.workflow_id or outer.workflow_id,
            workflow_name=caller.workflow_name or outer.workflow_name,
        )
    token = _caller.set(caller)
    try:
        yield
    finally:
        _caller.reset(token)


@contextmanager
def calls_outside_runs(source: str) -> Iterator[None]:
    """As ``calls_of``, for a helper that also works without a run. In a run its calls stay those of whoever uses it."""
    with calls_of(_caller.get() or Caller(source)):
        yield


def counted_as[**P, T](source: str) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """``calls_outside_runs`` around a coroutine function."""
    def around(work: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @functools.wraps(work)
        async def counted(*args: P.args, **kwargs: P.kwargs) -> T:
            with calls_outside_runs(source):
                return await work(*args, **kwargs)

        return counted

    return around


async def stream_counted_as[T](source: str, stream: AsyncGenerator[T]) -> AsyncGenerator[T]:
    """``calls_outside_runs`` around each step of a stream."""
    async with aclosing(stream):
        while True:
            with calls_outside_runs(source):
                try:
                    item = await anext(stream)
                except StopAsyncIteration:
                    return
            yield item


def node_of(caller: Caller, node: Callable[[Any], Awaitable[Any]]) -> Callable[[Any], Awaitable[Any]]:
    """This node of a graph, whose calls are made by ``caller``. The state says which run it is, where it knows that, and
    ``calls_of`` in it whose calls these are: it is saved with the run, for when it goes on after a question."""
    @functools.wraps(node)
    async def counted(state: Any) -> Any:
        known = replace(caller, **(state.get("calls_of") or {}))
        with calls_of(replace(
            known,
            thread_id=str(state.get("thread_id") or caller.thread_id),
            workflow_id=state.get("workflow_id") or caller.workflow_id,
            workflow_name=str(state.get("workflow_name") or known.workflow_name),
        )):
            return await node(state)

    return counted


class CallCounter(AsyncCallbackHandler):
    """Goes into the ``callbacks`` of a model when it is built. ``model`` is its name as LiteLLM has it, with the vendor."""

    def __init__(self, model: str) -> None:
        self._model = model
        self._began: dict[UUID, datetime] = {}

    async def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: UUID, **_: Any) -> None:
        self._began[run_id] = datetime.now(UTC)

    async def on_llm_error(self, error: BaseException, *, run_id: UUID, **_: Any) -> None:
        self._began.pop(run_id, None)

    async def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        replies = [generation for some in response.generations for generation in some]
        # A reply without any generation has its price too.
        reply = replies[0].message if replies else AIMessage("", response_metadata=response.llm_output or {})
        await count_call(reply, self._model, self._began.pop(run_id, None))


async def count_call(reply: AIMessage, model: str, began: datetime | None) -> None:
    """Write the line of a call that is over. It never raises, holds the call up for long, or is lost when the run is
    stopped meanwhile."""
    task = asyncio.create_task(_write(reply, model, began, datetime.now(UTC)))
    _saving.add(task)
    task.add_done_callback(_saving.discard)
    if _waits.get():
        await asyncio.wait({task}, timeout=_PATIENCE_SECONDS)


async def counted_answer[T](model: str, answer: Awaitable[T]) -> T:
    """The answer of LiteLLM itself, where no model of LangChain is asked, and its line. ``answer`` is the call."""
    began = datetime.now(UTC)
    response = await answer
    spent = getattr(getattr(response, "usage", None), "model_dump", dict)()
    images = response.data if type(response).__name__ == "ImageResponse" else None
    await count_call(
        AIMessage("", response_metadata={"token_usage": spent}, additional_kwargs={"images": images or []}), model, began,
    )
    return response


@contextmanager
def nobody_waits_for_lines() -> Iterator[None]:
    """The calls inside go on before their lines are written, for whoever has only so much time for an answer."""
    token = _waits.set(False)
    try:
        yield
    finally:
        _waits.reset(token)


async def finish_lines() -> None:
    """Wait for the lines that are still being written, before the database is let go."""
    here = asyncio.get_running_loop()
    if left := {task for task in _saving.copy() if task.get_loop() is here}:
        _, lost = await asyncio.wait(left, timeout=_LAST_PATIENCE_SECONDS)
        if lost:
            logger.warning("The usage of %d model calls may not be logged: the database does not answer", len(lost))


async def _write(reply: AIMessage, model: str, began: datetime | None, ended: datetime) -> None:
    from app.features.observability import activity_manager

    caller = current_caller()
    thread_id = caller.thread_id or NO_RUN
    vendor, slash, name = model.partition("/")
    try:
        usage = await activity_manager.extract_usage_details(reply, vendor if slash else "", name if slash else model)
        await activity_manager.log_event(
            workflow_id=caller.workflow_id, workflow_name=caller.workflow_name, thread_id=thread_id,
            source=caller.source, event_type="llm_response", actor_name=caller.actor_name,
            node_name=caller.node_name, node_type=caller.node_type, started_at=began, finished_at=ended, **usage,
        )
    except Exception as exc:
        logger.warning(
            "Failed to log the usage of %s for thread %s: %s",
            caller.actor_name or caller.source, thread_id, type(exc).__name__,
        )
