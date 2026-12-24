"""Asks a model for its next reply: it tries again, helps with broken tool calls, and then asks the fallback models.

The supervisor has a loop of its own, as it asks for a plan and not for a reply.
"""

import asyncio
import random
from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import aclosing
from typing import Any, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, message_chunk_to_message
from langchain_core.runnables import RunnableBinding
from pydantic import BaseModel

from app.utils.agent_summary import truncate_preserving_links
from app.utils.errors import PIIDetectedError
from app.utils.llm_compat.base import (
    MALFORMED_CALL,
    UNKNOWN_TOOL,
    FallbackModel,
    Fallbacks,
    MalformedFunctionCallError,
    VendorAdapter,
)
from app.utils.llm_compat.fallback_sanitizer import sanitize_messages_for_fallback
from app.utils.llm_compat.registry import adapter_for
from app.utils.llm_compat.shared import joined_content
from app.utils.llm_compat.transient_errors import is_rate_limit_error, is_transient_llm_error, parse_retry_delay
from app.utils.llm_compat.written_calls import ANSWER_IN_TEXT, MAKE_A_REAL_CALL, is_written_call
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_errors import is_of_a_provider

logger = get_logger(__name__)

_Form = TypeVar("_Form", bound=BaseModel)

_EMPTY_MAX_ATTEMPTS = 3
_NO_TEXT_MAX_ATTEMPTS = 2  # when a text is asked for: the next model is the better chance
_RETRY_BASE_DELAY = 1.0
_TRANSIENT_MAX_RETRIES = 4
_TRANSIENT_BASE_DELAY = 2.0
_TRANSIENT_MAX_DELAY = 60.0
_BROKEN_CALL_MAX_ATTEMPTS = 3
_FORM_SECONDS = 90  # of one model, see ``ask_for_form``
# Tool results longer than this are shortened when the model fails on them again. Large enough for typical JSON.
_RETRY_TRUNCATE_CHARS = 30_000

_FALLBACK_TIER_LABELS = ("secondary", "tertiary", "fallback-3", "fallback-4")

_UNKNOWN_TOOL_NUDGE = (
    "SYSTEM: Your previous response attempted to call {tool_names}, "
    "which {verb} NOT available as {noun} callable function tool. "
    "You can ONLY call tools that appear in your function declarations. "
    "Do NOT attempt to call tools by name that are not in your tool list. "
    "{available_hint}"
    "If you need information you do not have, state your assumptions and "
    "proceed with the task using ONLY the tools from your function declarations."
)

_MALFORMED_CALL_NUDGE = (
    "SYSTEM: Your previous function call had invalid syntax and could not be "
    "parsed. This is a formatting error, NOT a logic error — all prior tool "
    "results are preserved. You MUST retry the intended tool call with correct "
    "JSON formatting. Do NOT give up, do NOT summarize as if the task is "
    "complete — call the tool again with valid syntax."
)

_NO_TEXT_NUDGE = (
    "SYSTEM: Your previous response held no text to read. There are no tools in this step. Give your answer now, in normal "
    "text, from what is above."
)


async def invoke_model(
    llm: Any,
    messages: list[Any],
    *,
    adapter: VendorAdapter,
    node_name: str = "",
    fallbacks: Sequence[FallbackModel] | None = None,
    available_tool_names: Collection[str] | None = None,
    broken_call_attempts: int = _BROKEN_CALL_MAX_ATTEMPTS,
    text_only: bool = False,
) -> AIMessage:
    """The normalised reply of ``llm``, or of the first of ``fallbacks`` that gives one, when it fails for any reason.

    ``messages`` are the original ones: each model gets them as its own adapter prepares them. ``available_tool_names``
    are the tools bound to the models. A tool that the reply calls is not run here, and its name is never changed: it
    may not exist, and whoever carries out the calls tells the model so (``unknown_tool_answer``).
    ``broken_call_attempts`` is how often each model is asked while its calls cannot be read.
    ``text_only`` is for ``ask_for_text``.

    When all models fail, the last error is raised. One that says why is preferred to that of an empty reply, and one that
    may go away to the refusal of another model: then it is worth to try again. But when the
    calls of ``llm`` could not be read, that is raised: whoever asks can help it to go on, whatever the others fail with.

    A model that was silent for as long as it may is not asked again while another one is left. With the ``Fallbacks`` of a
    run, the later calls of it go to the one that answered, and to ``llm`` only when all of them fail.
    """
    failures: list[Exception] = []

    async def ask(model: Any, its_adapter: VendorAdapter, label: str, waits_again: bool) -> AIMessage | None:
        given = messages if model is llm else sanitize_messages_for_fallback(messages)
        try:
            reply = await _ask(
                model, its_adapter.prepare_messages(given, available_tool_names), its_adapter, node_name, label,
                available_tool_names, broken_call_attempts, text_only, waits_again and not text_only,
            )
        except Exception as exc:
            if text_only and isinstance(exc, PIIDetectedError):
                raise
            failures.append(exc)
            return None
        if model is not llm:
            reply.additional_kwargs["fallback_model"] = label
        return reply

    if reply := await _first_answer(llm, adapter, fallbacks, ask, failures, node_name):
        return reply
    if isinstance(failures[0], (MalformedFunctionCallError, _NoText)):
        raise failures[0]
    last = next((failure for failure in reversed(failures) if not isinstance(failure, IndexError)), failures[-1])
    if is_of_a_provider(last) and not is_transient_llm_error(last):
        last = next(filter(is_transient_llm_error, reversed(failures)), last)
    last.all_failures = failures  # for ``cut_off.may_be_too_long``
    raise last


async def _first_answer(
    llm: Any, adapter: VendorAdapter, fallbacks: Sequence[FallbackModel] | None,
    ask: Callable[[Any, VendorAdapter, str, bool], Awaitable[Any]], failures: list[Exception], node_name: str,
) -> Any:
    """What the first model that can answer says to ``ask``, which returns None after it has added to the ``failures``.

    ``llm`` is asked first, and then the ``fallbacks``. One that was silent in this run is asked last. ``ask`` is also told
    the name of the model for the log, and whether it may wait for a silent model again, as there is no other one.
    """
    run = fallbacks if isinstance(fallbacks, Fallbacks) else Fallbacks(fallbacks or [])

    async def said(model: Any, its_adapter: VendorAdapter, label: str, waits_again: bool) -> Any:
        before = len(failures)
        answer = await ask(model, its_adapter, label, waits_again)
        if len(failures) > before:
            what = "primary LLM failed" if model is llm else f"{label} fallback LLM also failed"
            logger.warning("Agent '%s': %s: %s", node_name, what, type(failures[-1]).__name__)
        return answer

    if not run.main_was_silent:
        if answer := await said(llm, adapter, "primary", not run):
            return answer
        run.main_was_silent = bool(run) and _was_silent(failures[0])

    order = sorted(range(len(run)), key=lambda i: i != run.answered)  # the one that answered last, then as they are
    for idx in order:
        tier = _FALLBACK_TIER_LABELS[idx] if idx < len(_FALLBACK_TIER_LABELS) else f"fallback-{idx + 1}"
        try:
            fallback_llm = await run[idx].build()
        except Exception as exc:
            logger.warning("Agent '%s': failed to build %s fallback LLM: %s", node_name, tier, type(exc).__name__)
            continue

        logger.info("Agent '%s': asking %s LLM in the place of the primary", node_name, tier)
        is_last = idx == order[-1] and not run.main_was_silent
        if answer := await said(fallback_llm, adapter_for(run[idx].llm_config), tier, is_last):
            run.answered = idx
            return answer

    if run.main_was_silent and (answer := await said(llm, adapter, "primary", False)):
        run.main_was_silent = False
        return answer
    return None


async def ask_for_form(
    llm: Any, schema: type[_Form], messages: list[Any], adapter: VendorAdapter, tool_names: Collection[str],
    *, node_name: str = "", fallbacks: Sequence[FallbackModel] | None = None,
) -> _Form:
    """This form as the first model fills it in that can, such as a plan. The last error is raised when none can.

    Each model is asked once, and stopped after ``_FORM_SECONDS`` or the idle limit, if that is less: its reply does not
    come in parts, so one that is slow cannot be told from one that hangs. All of them together get twice that. What the
    guard for personal data blocks is raised at once, and no other model is asked.
    """
    from app.utils import config

    most = min(_FORM_SECONDS, config.get_llm_idle_seconds())
    clock = asyncio.get_running_loop().time
    end = clock() + 2 * most
    failures: list[Exception] = []

    async def ask(model: Any, its_adapter: VendorAdapter, _label: str, _waits_again: bool) -> _Form | None:
        given = messages if model is llm else sanitize_messages_for_fallback(messages)
        try:
            async with asyncio.timeout(min(most, end - clock())):
                form = await model.with_structured_output(schema, method="function_calling").ainvoke(
                    its_adapter.prepare_messages(given, tool_names),
                )
            if form is None:
                raise ValueError("The model has not filled in the form")
            return form
        except PIIDetectedError:
            raise
        except Exception as exc:
            failures.append(exc)
            return None

    if form := await _first_answer(llm, adapter, fallbacks, ask, failures, node_name):
        return form
    raise failures[-1]


async def ask_for_text(
    llm: Any, messages: list[Any], adapter: VendorAdapter | None = None, tool_names: Collection[str] | None = None,
    *, node_name: str = "", fallbacks: Sequence[FallbackModel] | None = None,
) -> AIMessage:
    """The reply of a model that may call no tool in this step, such as to sum up what was done with some.

    As ``invoke_model``, but a reply without a text or a picture is none: the model is asked once more, and then the
    ``fallbacks``. When the first model has said nothing and no other one answers, its empty reply is returned, which
    tells why it ended. Calls of tools, which some of the models have bound, are never in the reply. What the guard for
    personal data blocks is raised at once, and no other model is asked.
    """
    try:
        return await invoke_model(
            llm, messages, adapter=adapter or VendorAdapter(), node_name=node_name, fallbacks=fallbacks,
            available_tool_names=tool_names, text_only=True,
        )
    except _NoText as exc:
        return exc.reply


async def _ask(
    llm: Any,
    messages: list[Any],
    adapter: VendorAdapter,
    node_name: str,
    model_label: str,
    available_tool_names: Collection[str] | None,
    broken_call_attempts: int,
    text_only: bool,
    waits_again: bool,
) -> AIMessage:
    """Ask one model until it gives a reply that can be used. Raises when it does not, at once when the error will stay.

    A reply with no generation at all is an ``IndexError`` of LangChain. A model that sends nothing for a while is
    stopped (``_streamed``), so that one that hangs does not block the worker. Only with ``waits_again`` it is asked again.
    """
    from app.utils import config

    if getattr(llm, "only_draws", False) is True:  # asked once: an image is paid each time, and comes in one piece
        return adapter.normalize_reply(await llm.ainvoke(messages))
    idle = config.get_llm_idle_seconds()
    most_empty = _NO_TEXT_MAX_ATTEMPTS if text_only else _EMPTY_MAX_ATTEMPTS
    empty_replies = transient_failures = broken_calls = 0

    while True:
        try:
            reply = await _streamed(llm, messages, idle)
            if text_only and not _is_text(reply, adapter):
                raise _NoText(reply)
        except IndexError:
            empty_replies += 1
            if empty_replies >= most_empty:
                logger.error(
                    "Agent '%s' [%s]: LLM returned empty generations on all %d attempts",
                    node_name, model_label, most_empty,
                )
                raise
            if text_only:
                messages = _with_nudge(messages, _NO_TEXT_NUDGE)
            if empty_replies >= 2:
                messages = _shorten_tool_results(messages, node_name)
            logger.warning(
                "Agent '%s' [%s]: LLM returned empty generations (attempt %d/%d), retrying…",
                node_name, model_label, empty_replies, most_empty,
            )
            await asyncio.sleep(_RETRY_BASE_DELAY * empty_replies)
            continue
        except Exception as exc:
            reply = adapter.reply_in_error(exc)
            if reply is None:
                if not (isinstance(exc, asyncio.TimeoutError) or is_transient_llm_error(exc)):
                    raise
                if isinstance(exc, _WholeAnswerLate):
                    logger.warning("Agent '%s' [%s]: no answer within %ss, not asked again", node_name, model_label, idle)
                    raise
                if not waits_again and _was_silent(exc):  # the others are the better chance, and somebody waits
                    logger.warning("Agent '%s' [%s]: silent for %ss, not asked again", node_name, model_label, idle)
                    raise
                transient_failures += 1
                if transient_failures >= _TRANSIENT_MAX_RETRIES:
                    logger.error(
                        "Agent '%s' [%s]: transient LLM error persisted after %d attempts: %s",
                        node_name, model_label, transient_failures, type(exc).__name__,
                    )
                    raise
                wait = _transient_delay(exc, transient_failures)
                logger.warning(
                    "Agent '%s' [%s]: transient LLM error (attempt %d/%d), retrying in %.1fs: %s",
                    node_name, model_label, transient_failures, _TRANSIENT_MAX_RETRIES, wait, type(exc).__name__,
                )
                await asyncio.sleep(wait)
                continue

        problem = adapter.tool_call_problem(reply)
        written = (text_only or bool(available_tool_names)) and not reply.tool_calls and is_written_call(reply.content)
        if written:
            problem = MALFORMED_CALL
        if problem is None:
            return adapter.normalize_reply(reply)

        broken_calls += 1
        if broken_calls >= broken_call_attempts:
            logger.warning(
                "Agent '%s' [%s]: %s persisted after %d attempts", node_name, model_label, problem, broken_calls,
            )
            if problem == UNKNOWN_TOOL and reply.tool_calls:
                return adapter.normalize_reply(reply)  # it can be told where the calls are carried out, without another model
            raise MalformedFunctionCallError(f"{problem} persisted after {broken_calls} attempts on {model_label}")

        called = [call["name"] for call in reply.tool_calls if call["name"]]
        if text_only:
            messages = _with_nudge(messages, ANSWER_IN_TEXT)
        elif problem == MALFORMED_CALL:
            messages = _with_nudge(messages, MAKE_A_REAL_CALL if written else _MALFORMED_CALL_NUDGE)
        elif called:
            messages = _with_nudge(messages, _unknown_tool_nudge(called, available_tool_names))
        if broken_calls >= 2:
            messages = _shorten_tool_results(messages, node_name)
        logger.warning(
            "Agent '%s' [%s]: %s (attempt %d/%d), retrying…",
            node_name, model_label, problem, broken_calls, broken_call_attempts,
        )
        await asyncio.sleep(_RETRY_BASE_DELAY * broken_calls)


def _was_silent(exc: Exception) -> bool:
    """Whether the model sent nothing for too long, also when the library of its vendor noticed it first."""
    return isinstance(exc, TimeoutError) or any(cls.__name__ == "APITimeoutError" for cls in type(exc).__mro__)


class _NoText(IndexError):
    """A model was asked for a text, and its reply has none."""

    def __init__(self, reply: AIMessage) -> None:
        super().__init__("the model sent no text")
        extra = {key: value for key, value in reply.additional_kwargs.items() if key not in ("tool_calls", "function_call")}
        # Nobody will answer its calls, and what it says beside them is no answer.
        self.reply = reply.model_copy(
            update={"content": "", "tool_calls": [], "invalid_tool_calls": [], "additional_kwargs": extra},
        )


def _is_text(reply: AIMessage, adapter: VendorAdapter) -> bool:
    if reply.tool_calls:
        return False
    reply = adapter.normalize_reply(reply)
    return bool(extract_text_content(reply.content).strip(" \n\u200b") or reply.additional_kwargs.get("images"))


class _WholeAnswerLate(TimeoutError):
    """A model that sends its whole answer at the end took longer than it may be silent.

    It is not asked again: the same prompt would only be paid again. Its fallback models are.
    """


async def _streamed(llm: Any, messages: list[Any], idle: float) -> AIMessage:
    """The reply of ``llm``, read as a stream: it may take as long as it needs while it sends something.

    ``TimeoutError`` when it sends nothing for ``idle`` seconds, ``_WholeAnswerLate`` when it sends all at the end.
    Each chunk also reaches the callbacks of the run, so that the run sees the model work. Something without
    ``astream`` has its own limit.
    """
    if not hasattr(llm, "astream"):
        return await llm.ainvoke(messages)
    loop = asyncio.get_running_loop()
    reply = None
    try:
        async with asyncio.timeout(idle) as limit, aclosing(llm.astream(messages)) as chunks:
            async for chunk in chunks:
                limit.reschedule(loop.time() + idle)
                reply = chunk if reply is None else reply + chunk
    except TimeoutError as exc:
        if limit.expired() and not _can_stream(llm):
            raise _WholeAnswerLate from exc
        raise
    except ValueError as exc:
        if reply is None and "No generation chunks" in str(exc):  # LangChain's words for a stream without any
            raise IndexError("the model sent no reply") from exc
        raise
    if reply is None:
        raise IndexError("the model sent no reply")
    return message_chunk_to_message(reply)


def _can_stream(llm: Any) -> bool:
    """Whether a reply of ``llm`` comes in parts. Gemini with tools and a model that only draws send it all at the end."""
    bound: dict[str, Any] = {}
    while True:
        if isinstance(llm, RunnableBinding):
            bound = {**llm.kwargs, **bound}
            llm = llm.bound
        elif isinstance(getattr(type(llm), "underlying", None), property):  # the guard of personal data
            llm = llm.underlying
        else:
            break
    return isinstance(llm, BaseChatModel) and llm._should_stream(async_api=True, **{**bound, "stream": True})


def _transient_delay(exc: Exception, failures: int) -> float:
    """How long to wait before the next try. A little of it is random, so that many calls do not come back at once."""
    delay = _TRANSIENT_BASE_DELAY * (2 ** (failures - 1))
    if is_rate_limit_error(exc):
        delay = max(parse_retry_delay(exc, default=0.0) + 1.0, delay)
    delay = min(delay, _TRANSIENT_MAX_DELAY)
    return delay + random.uniform(0, delay * 0.25)


def _unknown_tool_nudge(called: list[str], available: Collection[str] | None) -> str:
    plural = len(called) > 1
    hint = (
        f"Your available tools are: {', '.join(f"'{name}'" for name in available)}. "
        "Please retry using one of these exact tool names. "
    ) if available else ""
    return _UNKNOWN_TOOL_NUDGE.format(
        tool_names=", ".join(f"'{name}'" for name in called),
        verb="are" if plural else "is",
        noun="" if plural else "a",
        available_hint=hint,
    )


def _with_nudge(messages: list[Any], nudge: str) -> list[Any]:
    """These messages with this text at the end, in the last message when that is of the user."""
    if messages and isinstance(messages[-1], HumanMessage):
        last = messages[-1]
        return [*messages[:-1], last.model_copy(update={"content": joined_content(last.content, nudge)})]
    return [*messages, HumanMessage(content=nudge)]


def _shorten_tool_results(messages: list[Any], node_name: str) -> list[Any]:
    """These messages with long tool results cut. Links stay, as download addresses are needed later."""
    shortened: list[Any] = []
    for msg in messages:
        if isinstance(msg, ToolMessage) and isinstance(msg.content, str) and len(msg.content) > _RETRY_TRUNCATE_CHARS:
            length = len(msg.content)
            logger.warning(
                "Agent '%s': truncating ToolMessage '%s' from %d to %d chars for retry",
                node_name, msg.name, length, _RETRY_TRUNCATE_CHARS,
            )
            cut = truncate_preserving_links(msg.content, limit=_RETRY_TRUNCATE_CHARS)
            msg = msg.model_copy(update={"content": f"{cut}\n...[truncated from {length} chars for retry]"})
        shortened.append(msg)
    return shortened
