"""Standalone agent tester: runs an agent from the standalone_agents table with persistent chat history.

A guarded tool pauses the agent as it does in a workflow, and a reviewer is asked
in the same way: the approval has this agent as its target, and the worker goes on
after the answer (``resume_agent_to_stream``). Only a pause that needs no reviewer
is answered in the chat itself.

A chat runs in the worker (``run_agent_to_stream``), as a workflow does: whether its
reader is connected makes no difference.
"""

import asyncio
import uuid
from contextlib import aclosing, asynccontextmanager, suppress
from contextvars import ContextVar
from typing import Any, AsyncIterator, Callable, Coroutine

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import UnknownInterruptError
from langgraph.graph import END, START, StateGraph

from app.dal import agent_dal, agent_chat_dal
from app.features.agents.step_tools import config_for_step, skill_ids
from app.utils.llm_compat import is_written_call
from app.features.tracing.tracing_integration import is_tracing_enabled
from app.features.tracing.tracing_projects import (
    get_agent_testing_project_name,
    project_scope,
    step_span,
)
from app.features.auth import ownership
from app.features.guardrails.pii_guardrails import output_to_show, text_to_search_with, text_to_tell
from app.features.shared_files import names, whose
from app.features.templates.template_manager import begin_with_templates
from app.features.workflow import agent_history, made_files, pause_gate, reviewer_questions, run_origin, stop, thread_lock
from app.features.workflow.agent_text import APP_NOTE, NO_ANSWER, NO_RESPONSE, answer_in, doubts_told, plain, reply_in, unfinished
from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.features.workflow.human_message import build_human_message
from app.features.workflow.live_status import Live, with_live
from app.features.workflow.run_event_stream import (
    KEEPALIVE_EVENT_TYPE,
    mark_begun,
    run_until_stopped,
    was_stopped,
)
from app.features.workflow.run_publisher import publish_event
from app.features.workflow.workflow_executor import (
    _hold,
    _is_expected_interrupt_error,
    _typed_turn,
    _until_stopped,
    _with_note,
    new_graph_run_id,
    told_of_failure,
)
from app.features.workflow.memory_retriever import memories_for, retrieve_relevant_memories
from app.features.workflow.soul_rag import retrieve_soul_context
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.modes import works_in_parts
from app.graph.nodes.agent_node.reviewed_calls import is_approval
from app.graph.state import IN_APP, WorkflowState
from app.utils.config import capped_iterations, get_checked_tool_timeout
from app.utils.errors import (
    AgentNotLoadedError,
    ApprovalOutOfDateError,
    ConversationRefusedError,
    PIIDetectedError,
    QuestionUnknownError,
    RunStoppedError,
    WorkflowBuilderError,
    code_of,
    text_for_people,
)
from app.utils.image_upload import extract_and_upload_images, keep_notice
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import Caller, node_of
from app.utils.model_errors import name_for_logs
from app.utils.run_thread import FILES_OF, as_run
from app.utils.tool_outcome import changes_outside, writes_by_outcome

logger = get_logger(__name__)


STALLED = "This was stopped because it made no progress. Please check what was done before you ask again."
REJECTED_WITHOUT_AGENT = (
    "The action was rejected, so it was not run. The agent could not be loaded, so it did not go on."
)


_turn: ContextVar[dict[str, Any] | None] = ContextVar("facts_of_the_chat_turn", default=None)  # for its trace
_REFUSED_WITH = "chat.refused_with"  # a status code of HTTP


async def _refusals_as_events(events: AsyncIterator[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    """A stream has no status code to refuse with, so the reason is its last event."""
    try:
        async with aclosing(events):
            async for event in events:
                yield event
    except (ConversationRefusedError, ApprovalOutOfDateError) as exc:
        if (turn := _turn.get()) is not None:
            turn[_REFUSED_WITH] = exc.status_code
        yield {"type": "error", "message": exc.message, **code_of(exc)}


KEEPALIVE_SENTINEL = object()
KEEPALIVE_LINE = ": keepalive\n\n"
_HEARTBEAT_INTERVAL_S = 15


class _NoProgress(Exception):
    """The agent did nothing for the time it may."""


async def iter_with_heartbeat(aiterable: Any, interval: float | None = None) -> AsyncIterator[Any]:
    """Wrap an async iterable, yielding ``KEEPALIVE_SENTINEL`` during idle gaps of ``_HEARTBEAT_INTERVAL_S``.

    Prevents SSE connections from timing out when a graph node (e.g. deep-agent
    ``ainvoke``) blocks for minutes without producing ``astream`` updates.
    """
    interval = interval or _HEARTBEAT_INTERVAL_S  # read now, so that a test can shorten it
    aiter = aiterable.__aiter__()
    fut: asyncio.Future | None = None
    try:
        while True:
            fut = asyncio.ensure_future(aiter.__anext__())
            while True:
                done, _ = await asyncio.wait({fut}, timeout=interval)
                if done:
                    try:
                        event = fut.result()
                    except StopAsyncIteration:
                        return
                    yield event
                    break
                yield KEEPALIVE_SENTINEL
    finally:
        # Without this the graph would go on with its step after the reader left.
        if fut and not fut.done():
            fut.cancel()
            await asyncio.wait({fut})
        await aiter.aclose()


async def sse_with_keepalive(events: AsyncIterator[str]) -> AsyncIterator[str]:
    """These SSE events, with a comment in idle gaps, as nginx ends a connection that says nothing for some minutes.
    Each event is made in a task of its own, so ``events`` holds no context variable while it gives one."""
    async with aclosing(iter_with_heartbeat(events)) as beating:
        async for event in beating:
            yield KEEPALIVE_LINE if event is KEEPALIVE_SENTINEL else event


# ---------------------------------------------------------------------------
# Graph compilation helpers
# ---------------------------------------------------------------------------


def _counted(agent_callable: Any, agent_name: str, thread_id: str) -> Any:
    """This agent, whose calls of a model are logged as those of its chat, or of ``calls_of`` in the state of its run."""
    return node_of(Caller("agent_testing", agent_name, agent_name, "agent", thread_id), agent_callable)


async def _compile_agent_graph(agent_callable: Any) -> Any:
    """Build and compile the agent graph with its checkpointer."""
    checkpointer = await get_async_postgres_saver()

    graph = StateGraph(WorkflowState)
    graph.add_node("agent", agent_callable)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", END)

    compiled = graph.compile(checkpointer=checkpointer)
    if not checkpointer:
        logger.warning(
            "Agent graph compiled without checkpointer. Guarded tools are refused "
            "until CHECKPOINT_DB_URI is set, because the agent cannot wait for a reviewer."
        )
    return compiled


async def _what_waits_on(thread_id: str) -> dict[str, Any] | None:
    """The plan step that the agent on this thread worked for when it asked what still waits for an answer.

    None once nothing waits: a new message in its chat is no longer the work of that step.
    """
    from app.features.agents import waiting_steps

    return await waiting_steps.step_of(thread_id) if await pause_gate.waits(thread_id) else None


def _build_agent_run_config(thread_id: str, max_iterations: int) -> dict[str, Any]:
    """Build the LangGraph run config with thread-scoped checkpointing."""
    return {
        "recursion_limit": max(capped_iterations(max_iterations) * 4, 20),
        "configurable": {"thread_id": thread_id, **pause_gate.STRICT_RESUME},
    }


async def _use_files_of_plan(run_config: dict[str, Any], thread_id: str, query: Any) -> None:
    """Let an agent that began as a step of a plan work with the files of that plan, also when it goes on later."""
    state = query if isinstance(query, dict) and FILES_OF in query else await pause_gate.state_of(thread_id)
    if files_of := state.get(FILES_OF):
        run_config["configurable"][FILES_OF] = files_of


# ---------------------------------------------------------------------------
# Message helpers
# ---------------------------------------------------------------------------


async def _load_chat_history(
    agent_id: str,
    thread_id: str,
    run_id: str | None = None,
) -> list[HumanMessage | AIMessage]:
    """Load previous messages from persistent storage into LangChain message objects. Not the one of this run."""
    rows = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    messages: list[HumanMessage | AIMessage] = []
    for row in rows:
        if run_id and row["id"] == agent_history.id_of(run_id):
            continue
        if row["role"] == "user":
            messages.append(HumanMessage(content=row["content"]))
        else:
            messages.append(AIMessage(content=row["content"]))
    return messages


def _build_initial_state(
    history: list[HumanMessage | AIMessage],
    message: str,
    attachments: list[dict[str, Any]] | None = None,
    *,
    agent_id: str,
    max_iterations: int = 10,
    requester_user_id: str | None = None,
    memory_context: str = "",
    soul_summary: str = "",
    waits_for: dict[str, Any] | None = None,
    channel_id: str | None = None,
    channel_type: str = "",
    app_note: str = "",
    calls_of: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a WorkflowState dict including chat history plus the new user message."""
    human_msg = build_human_message(message, attachments)
    if app_note:
        human_msg.additional_kwargs[APP_NOTE] = app_note
    return {
        "messages": [*history, human_msg],
        "run_id": new_graph_run_id(),
        "query_parts": {},
        "max_iterations": max_iterations,
        "invocations": {},
        "actions": [],
        "current_turn": 0,
        "next_nodes": [],
        "agent_id": agent_id,
        "waits_for": waits_for,
        **({FILES_OF: f"{ownership.PLAN_THREAD}{waits_for['conversation_id']}"} if waits_for else {}),
        "requester_user_id": requester_user_id or "",
        "channel_id": channel_id or "",  # each run says its own: the saved state holds that of the last one
        "channel_type": channel_type,
        "calls_of": calls_of or {},
        "memory_context": memory_context,
        "soul_summary": soul_summary,
    }


def _extract_node_response(event: dict[str, Any]) -> str | None:
    """Extract what the agent said last from an ``on_chain_end`` event for the agent node.

    When the agent uses execution modes that run a nested graph internally
    (e.g. deep_agent), the inner LLM calls may not produce ``on_chat_model_end``
    events visible to the outer ``astream_events`` stream.  The node's output
    ``messages`` list always contains the authoritative result, so we extract
    it from there as a fallback.
    """
    output = event.get("data", {}).get("output", {})
    if not isinstance(output, dict):
        return None
    return reply_in(output.get("messages") or []) or None


# ---------------------------------------------------------------------------
# State-based response extraction (fallback for nested execution modes)
# ---------------------------------------------------------------------------


async def _extract_response_from_state(
    compiled: Any,
    run_config: dict[str, Any],
) -> str:
    """Retrieve the final AI response directly from the graph state.

    Execution modes like ``deep_agent`` run a nested compiled graph via
    ``ainvoke``, so their inner LLM calls don't emit ``on_chat_model_end``
    events visible to the outer ``astream_events`` stream.  When the
    streaming layer fails to capture any output, this function reads the
    persisted graph state and extracts what the agent said after the last
    message of the user as a reliable fallback.
    """
    try:
        state = await compiled.aget_state(run_config)
        values = state.values if state else None
        messages = (values or {}).get("messages", [])
        asked = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
        if text := reply_in(messages[asked + 1:]):
            logger.info("Recovered agent response from graph state (%d chars)", len(text))
            return text
        logger.warning("State fallback: no reply found in %d messages", len(messages))
    except Exception as exc:
        logger.warning("Failed to extract response from graph state: %s", type(exc).__name__)
    return ""


# ---------------------------------------------------------------------------
# Shared streaming logic
# ---------------------------------------------------------------------------


async def _agent_events(
    compiled: Any,
    query: Any,
    run_config: dict[str, Any],
    project_name: str,
    *,
    agent_id: str,
    agent_name: str,
    thread_id: str,
    config: dict[str, Any],
    requester_user_id: str | None = None,
    user_message: str = "",
    idle_seconds: float | None = None,
    tells_parts: bool = False,
    made: list[dict[str, Any]],
) -> AsyncIterator[dict[str, Any]]:
    """Run the compiled graph and yield its events for the app. Errors are raised.

    With ``idle_seconds`` it raises ``_NoProgress`` when the graph sends no event for that long: no chunk of
    a model, no tool that begins or ends. It is checked at each heartbeat, so also when nothing comes at all.

    Handles LLM streaming, tool calls, pauses and message persistence. Used by
    the chat and by the worker, for first runs and for resumes. The last event
    is ``done``, or ``guard_pending`` and ``interrupt`` when the agent waits:
    one app knows the first and another the second. ``done`` says in ``unfinished``
    why the last answer of the model is no whole one, if it is not, and brings in
    ``attachments`` the files that the agent has made a link for.

    ``made`` holds these files until somebody has them, see ``_files_kept``.

    An agent that works in parts, as with a plan or a team, makes its answer from them at the end. So its answer is what
    its node returns, and what its model says on the way is not shown. Only with ``tells_parts`` it comes as ``part``
    events: for the plan that the agent works for, which tells them when the agent stalls. Nothing else may ask for them.

    Deduplication: tracks already-emitted text hashes so the same content
    is never sent as both ``thinking`` and ``chunk``.
    """
    held = thread_lock.current(thread_id)
    full_response_parts: list[str] = []
    tool_names: list[str] = []
    last_llm_output: AIMessage | None = None
    last_text_only_output: AIMessage | None = None
    node_response: str | None = None
    node_messages: list[Any] = []
    node_actions: list[str] = []
    doubts: list[str] = []
    _emitted_hashes: set[int] = set()
    shown = output_to_show(config.get("pii_guard_config"))
    in_parts = works_in_parts(config.get("execution_mode"))
    files_of = run_config["configurable"].get(FILES_OF) or thread_id
    if not isinstance(query, dict):  # it goes on after a question
        made.extend(await made_files.before_the_question(thread_id))

    def _dedup_text(text: str) -> bool:
        """Return True if this text was already emitted (skip it)."""
        h = hash(text.strip()[:500])
        if h in _emitted_hashes:
            return True
        _emitted_hashes.add(h)
        return False

    clock = asyncio.get_running_loop().time
    heard = clock()
    try:
        with project_scope(project_name):
            async with aclosing(iter_with_heartbeat(
                with_live(held.steps(compiled.astream_events(query, config=run_config, version="v2"))),
            )) as graph_events:
                async for event in graph_events:
                    if event is KEEPALIVE_SENTINEL:
                        if idle_seconds and clock() - heard >= idle_seconds:
                            raise _NoProgress
                        yield {"type": KEEPALIVE_EVENT_TYPE}
                        continue
                    heard = clock()
                    if isinstance(event, Live):
                        yield event
                        continue

                    kind = event.get("event", "")

                    if kind == "on_chat_model_end":
                        output = event.get("data", {}).get("output")
                        # The model is asked again for a call that it wrote as text, see ``llm_compat``.
                        if isinstance(output, AIMessage) and not (is_written_call(output.content) and not output.tool_calls):
                            try:
                                output = shown(output) if shown else output
                            except PIIDetectedError:
                                continue  # nothing of it is shown, and the agent is told so by its guard
                            last_llm_output = output
                            has_tools = bool(getattr(output, "tool_calls", None))
                            text = extract_text_content(output.content)
                            if not text:
                                logger.info(
                                    "on_chat_model_end: empty text from content_type=%s",
                                    type(output.content).__name__,
                                )
                            if tells_parts and in_parts and not has_tools and (part := _part_to_tell(text, config)):
                                yield {"type": "part", "content": part}
                            if text and (has_tools or not in_parts) and not _dedup_text(text):
                                if has_tools:
                                    yield {"type": "thinking", "content": text}
                                else:
                                    last_text_only_output = output
                                    full_response_parts.append(text)
                                    yield {"type": "chunk", "content": text}

                    elif kind == "on_chain_end":
                        chain_name = event.get("name", "")
                        if chain_name == "agent":
                            node_response = _extract_node_response(event)
                            node_output = (event.get("data") or {}).get("output")
                            doubts = doubts_told(node_output)
                            node_messages = (node_output.get("messages") or []) if isinstance(node_output, dict) else []
                            node_actions = (node_output.get("actions") or []) if isinstance(node_output, dict) else []
                            logger.info(
                                "on_chain_end[agent]: node_response=%s, output_keys=%s",
                                "set" if node_response else "None",
                                list((event.get("data", {}).get("output") or {}).keys())
                                if isinstance(event.get("data", {}).get("output"), dict) else "non-dict",
                            )

                    elif kind == "on_tool_start":
                        tool_name = event.get("name", "")
                        if tool_name:
                            tool_names.append(tool_name)
                            yield {"type": "tool_call", "name": tool_name}

                    elif kind == "on_tool_end":
                        tool_name = event.get("name", "")
                        if tool_name:
                            made.extend(made_files.from_tool(tool_name, (event.get("data") or {}).get("output"), files_of))
                            yield {"type": "tool_result", "name": tool_name}

    except Exception as exc:
        if isinstance(exc, UnknownInterruptError) or not _is_expected_interrupt_error(exc):
            raise
        logger.info("Agent graph interrupted (guard pending): agent_id=%s", agent_id)

    question = None
    if getattr(compiled, "checkpointer", None) is not None:
        question = await held.finish(lambda: reviewer_questions.ask(
            compiled, run_config, thread_id, agent_id,
            requested_by=requester_user_id, workflow_name=agent_name, user_message=user_message,
            target_type="agent",
        ))

    if question:
        made.clear()  # they come with the answer, see ``before_the_question``
        await held.release()
        for event in _question_events(question, agent_id, thread_id):
            yield event
        return

    authoritative_output = answer_in(node_messages).message if in_parts else last_text_only_output or last_llm_output
    if not in_parts and authoritative_output and authoritative_output.tool_calls and node_response:
        authoritative_output = None  # what a model says beside its calls is no answer, and the node has one
    if authoritative_output:
        authoritative_output = await as_run(run_config, extract_and_upload_images(authoritative_output))
    if in_parts and (text := answer_in([*node_messages, authoritative_output]).text):
        full_response_parts.append(text)
        yield {"type": "chunk", "content": text}

    final_text = ""

    joined_parts = "".join(full_response_parts)
    if joined_parts:
        final_text = keep_notice(joined_parts, [extract_text_content(authoritative_output.content)] if authoritative_output else [])
    elif authoritative_output and getattr(authoritative_output, "content", None):
        final_text = extract_text_content(authoritative_output.content)

    if not final_text and node_response:
        if not _dedup_text(node_response):
            final_text = node_response

    logger.info(
        "Stream result: last_llm_output=%s, parts=%d, node_response=%s, final_text_len=%d",
        type(last_llm_output).__name__ if last_llm_output else "None",
        len(full_response_parts),
        "set" if node_response else "None",
        len(final_text),
    )

    if not final_text:
        final_text = await _extract_response_from_state(compiled, run_config)

    why_unfinished = unfinished(node_messages) or ("" if final_text else NO_ANSWER)
    final_text = final_text or NO_RESPONSE
    if missing := [line for line in doubts if line not in final_text]:
        notice = "\n\n" + "\n".join(missing)
        final_text += notice
        yield {"type": "chunk", "content": notice}
    blocked = any(PIIDetectedError.__name__ in action for action in node_actions)
    attachments = [] if blocked else await made_files.to_deliver(agent_id, thread_id, made)
    await save_reply(agent_id, thread_id, final_text, tool_names, attachments)  # while nobody else has the thread
    made.clear()
    await held.release()
    acted = _acted(tool_names, node_messages)
    yield {
        "type": "done", "response": final_text, **({"unfinished": why_unfinished} if why_unfinished else {}),
        **({"acted": acted} if acted else {}), **({"attachments": attachments} if attachments else {}),
    }


def _acted(began: list[str], messages: list[Any]) -> list[str]:
    """The tools that have, or may have, changed something outside: by their results, or as they ``began`` and have none."""
    done, unknown = writes_by_outcome(messages)
    answered = {m.name for m in messages if isinstance(m, ToolMessage) and not m.additional_kwargs.get("rejected_by_reviewer")}
    return list(dict.fromkeys([*done, *unknown, *(n for n in began if changes_outside(n) and n not in answered)]))


def _part_to_tell(text: str, config: dict[str, Any]) -> str:
    """This text of an agent that works in parts, as its guard lets it through. Empty when that blocks it."""
    try:
        return text_to_tell(plain(text), config.get("pii_guard_config"))
    except Exception as exc:
        logger.warning("Part of an answer not kept: error=%s", type(exc).__name__)
        return ""


async def save_reply(
    agent_id: str, thread_id: str, text: str, tool_names: list[str], attachments: list[dict[str, Any]] | None = None,
) -> None:
    """Add what the agent said to its chat's history, with the files that it made."""
    await agent_history.save(
        agent_id, thread_id, "assistant", text, tool_calls=tool_names, attachments=list(attachments or []),
    )


@asynccontextmanager
async def _files_kept(agent_id: str, thread_id: str) -> AsyncIterator[list[dict[str, Any]]]:
    """The files of a run, as ``_agent_events`` notes them. When it breaks off, however that is, its chat keeps them.

    Not when it waits for an answer, which brings them, nor when the guard for personal data has ended it.
    """
    made: list[dict[str, Any]] = []

    async def keep() -> None:
        with suppress(QuestionUnknownError):
            if await pause_gate.open_pauses(thread_id):
                return
        await made_files.keep(agent_id, thread_id, made)

    try:
        yield made
    except BaseException as exc:
        if made and not isinstance(exc, PIIDetectedError) and not isinstance(exc.__cause__, PIIDetectedError):
            await asyncio.shield(keep())
        raise


async def save_question(
    agent_id: str, thread_id: str, text: str, attachments: list[dict[str, Any]] | None, run_id: str | None,
) -> None:
    """Add the message of a person to the chat's history. The same one for its run is there once, however often it is saved."""
    await agent_history.save(
        agent_id, thread_id, "user", text, attachments=list(attachments or []), message_id=agent_history.id_of(run_id),
    )


async def _question_left(
    compiled: Any, run_config: dict[str, Any], agent_id: str, thread_id: str, held: thread_lock.Hold, last: str,
) -> list[dict[str, Any]]:
    """What a run that is cancelled still has to tell: the question that it had asked when ``last`` was its last event."""
    question = await held.finish(lambda: reviewer_questions.question_left(compiled, run_config, thread_id))
    if not question or last in ("interrupt", "done") or await was_stopped(held.run_id):
        return []
    await held.release()
    return _question_events(question, agent_id, thread_id)


def _question_events(question: dict[str, Any], agent_id: str, thread_id: str) -> list[dict[str, Any]]:
    return [
        {"type": kind, "thread_id": thread_id, "agent_id": agent_id, **question}
        for kind in ("guard_pending", "interrupt")
    ]


async def _stream_graph_events(
    compiled: Any, query: Any, run_config: dict[str, Any], project_name: str, *, agent_id: str,
    idle_seconds: float | None = None, **options: Any,
) -> AsyncIterator[dict[str, Any]]:
    """``_agent_events`` for whoever follows the agent, where an error is an event too.

    Ends with ``terminated`` when the agent did nothing for ``idle_seconds``. That is
    only while the graph runs, so never in place of a question. Its ``reason`` says
    why it ended: ``idle`` or ``stopped``. An error has ``may_wait`` when nobody knows
    whether the agent asks something.

    A run that is cancelled tells no end: whoever cut it off does that, or tries it again. If it has asked,
    but could not say so before, it says it now.
    """
    held = thread_lock.current(options["thread_id"])
    last = ""
    try:
        async with _files_kept(agent_id, options["thread_id"]) as made, aclosing(_agent_events(
            compiled, query, run_config, project_name, agent_id=agent_id, idle_seconds=idle_seconds, made=made, **options,
        )) as events:
            async for event in events:
                last = event["type"]
                if last != KEEPALIVE_EVENT_TYPE:
                    yield event
    except _NoProgress:
        logger.warning("Agent stopped: no progress for %ss: agent=%s", idle_seconds, agent_id)
        yield {"type": "terminated", "reason": "idle", "message": f"Stopped: no progress for {idle_seconds:g}s"}
    except asyncio.CancelledError:
        logger.info("Agent stream cancelled: agent_id=%s", agent_id)
        for event in await _question_left(compiled, run_config, agent_id, options["thread_id"], held, last):
            yield event
        raise  # or a plan would go on with its next step
    except RunStoppedError:
        await held.release()
        yield {"type": "terminated", "reason": "stopped", "message": "This was stopped."}
    except (ApprovalOutOfDateError, ConversationRefusedError):
        raise
    except Exception as exc:
        logger.error("Standalone agent execution failed: %s", name_for_logs(exc))
        unknown = {"may_wait": True} if isinstance(exc, QuestionUnknownError) else {}
        action_note, _ = await stop.end_failed_step(options["thread_id"])
        yield {"type": "error", "message": told_of_failure(exc, action_note), **unknown}


# ---------------------------------------------------------------------------
# Memory helpers
# ---------------------------------------------------------------------------


def _extract_skill_ids_from_config(config: dict[str, Any] | None) -> list[str]:
    """The ids of the tools in the saved config of an agent, mirroring ``_extract_tool_map_from_manifest`` for workflows."""
    return [id.strip() for id in skill_ids((config or {}).get("skills")) if id.strip()]


async def _retrieve_agent_memories_safe(
    agent_id: str,
    message: str,
    tool_ids: list[str] | None = None,
) -> str:
    """Retrieve cross-run memories for a standalone agent, swallowing errors."""
    try:
        with memories_for(agent_id):
            return await retrieve_relevant_memories(
                workflow_id=agent_id,
                org_id="default",
                user_message=message,
                tool_ids=tool_ids or [],
            )
    except Exception as exc:
        logger.warning("Agent memory retrieval failed (non-fatal): %s", type(exc).__name__)
        return ""


def _agent_config_to_manifest(agent_row: dict[str, Any]) -> dict[str, Any]:
    """Build a lightweight manifest dict from a standalone agent row for SOUL intent mapping."""
    config = agent_row.get("config", {}) or {}
    prompt = config.get("prompt", {}) or {}
    return {
        "name": agent_row.get("name", ""),
        "description": agent_row.get("description", ""),
        "nodes": [
            {
                "id": "agent",
                "node_type": "agent",
                "name": agent_row.get("name", ""),
                "description": agent_row.get("description", ""),
                "config": {"prompt": prompt},
            },
        ],
        "edges": [],
        "state_config": {"use_soul": config.get("use_soul")},
    }


async def _retrieve_soul_context_safe(agent_row: dict[str, Any]) -> str:
    """Retrieve SOUL context for a standalone agent, swallowing errors."""
    try:
        manifest = _agent_config_to_manifest(agent_row)
        result = await retrieve_soul_context(manifest)
        return result.get("soul_summary", "")
    except Exception as exc:
        logger.warning("Agent SOUL retrieval failed (non-fatal): %s", type(exc).__name__)
        return ""


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def thread_id_for(agent_id: str, suffix: str) -> str:
    """The id of a conversation with this agent. ``suffix`` tells it from its other conversations."""
    return f"ag-{agent_id[:8]}-{suffix}"


def new_chat_id(agent_id: str, *, with_draft: bool = False) -> str:
    return thread_id_for(agent_id, f"{agent_dal.DRAFT_CHAT if with_draft else ''}{uuid.uuid4().hex[:8]}")


def _idle_seconds() -> float:
    """How long the agent of a chat may do nothing: as that of a plan's step, and longer than any tool may take."""
    from app.features.agents.deep_agent_orchestrator import _step_idle_seconds  # which runs agents with this module

    return max(_step_idle_seconds(), get_checked_tool_timeout() + _HEARTBEAT_INTERVAL_S)


def _idle_for(config: dict[str, Any], idle_seconds: float | None) -> float | None:
    """``idle_seconds``, or longer for an agent whose own setting lets its tools take as long."""
    own = config.get("tool_timeout")
    return max(idle_seconds, own + _HEARTBEAT_INTERVAL_S) if idle_seconds and own and own >= idle_seconds else idle_seconds


async def run_standalone_agent_stream(
    agent_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    project_name_override: str | None = None,
    idle_seconds: float | None = None,
    source_override: str | None = None,
    workflow_name_override: str | None = None,
    waits_for: dict[str, Any] | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
    channel_id: str | None = None,
    run_id: str | None = None,
    channel_type: str = "",
    app_note: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """Run a standalone agent with persistent chat and yield its events.

    Whoever starts a run on a ``thread_id`` claims it first. Without one, as for a step of a plan, this gives the
    requester a new conversation.

    Reuses ``create_agent_node`` for identical behaviour to workflow execution.
    Each standalone agent traces to its own Phoenix project ``ag-{name}-{id8}``
    unless ``project_name_override`` is given (used by the deep-agent orchestrator
    to group all traces under a single chain).

    When *idle_seconds* is set, the run ends when the agent does nothing for that long
    (``_agent_events``). A ``terminated`` event follows whatever partial output was captured.

    When *source_override* / *workflow_name_override* are set, observability
    events are logged under that source and workflow name instead of the
    default ``agent_testing``.

    ``waits_for`` is the plan step this run belongs to (see ``waiting_steps``).
    ``app`` says which question the message answers (see ``pause_gate.app_answer``).
    ``channel_id`` is the bot that the message came to: the run may read the files sent to it, as a workflow may.
    ``channel_type`` says where the run was started, as in the state: only whoever knows it was the app says ``IN_APP``.
    ``app_note`` is the part of ``message`` that the app wrote for the agent, and not the person.
    ``run_id`` is the run of a job, which watches for a stop itself. On it is stored that the graph began.
    """
    agent_row = await agent_dal.get_agent_of_chat(agent_id, thread_id)
    if not agent_row:
        raise WorkflowBuilderError(f"Standalone agent '{agent_id}' not found", status_code=404)
    agent_id = agent_row["id"]  # Postgres also accepts other spellings of a UUID
    if not thread_id:
        thread_id = new_chat_id(agent_id)
        await ownership.record(thread_id, requester_user_id)

    async def events() -> AsyncIterator[dict[str, Any]]:
        async with _typed_turn(thread_id, run_id) as held:
            held.watched = bool(run_id)
            async with aclosing(_run_agent_stream(
                agent_row, agent_id, message, thread_id, attachments, requester_user_id,
                project_name_override, idle_seconds, source_override, workflow_name_override,
                waits_for, app, channel_id, run_id, channel_type, app_note,
            )) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _unless_stopped(events: AsyncIterator[dict[str, Any]], run_id: str) -> AsyncIterator[dict[str, Any]]:
    """These events. ``RunStoppedError`` when the user stops the run, after what makes them has ended."""
    async def following() -> dict[str, Any] | None:
        return await anext(events, None)

    async with aclosing(events):
        while event := await run_until_stopped(run_id, following()):
            yield event


async def _prepared(
    agent_row: dict[str, Any], agent_name: str, project_name: str, thread_id: str, waits_for: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Any]:
    """The config of this agent for a chat, and its graph. A step of its own in the traces."""
    with project_scope(project_name), step_span("prepare-agent", **{"session.id": thread_id}):
        try:
            step_config = await config_for_step(agent_row, waits_for or await _what_waits_on(thread_id))
            config = {**step_config, "node_name": agent_name}
            agent_callable = _counted(await create_agent_node(config), agent_name, thread_id)
        except Exception as exc:
            logger.error("Failed to build standalone agent callable: %s", type(exc).__name__)
            raise WorkflowBuilderError(f"The agent could not be started. {text_for_people(exc)}", status_code=400)
        return config, await _compile_agent_graph(agent_callable)


async def _run_agent_stream(
    agent_row: dict[str, Any],
    agent_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    project_name_override: str | None,
    idle_seconds: float | None,
    source_override: str | None,
    workflow_name_override: str | None,
    waits_for: dict[str, Any] | None,
    app: pause_gate.AppAnswer,
    channel_id: str | None = None,
    run_id: str | None = None,
    channel_type: str = "",
    app_note: str = "",
) -> AsyncIterator[dict[str, Any]]:
    from app.features.channels.file_processor import needs_processing, read_files
    to_read = [index for index, attachment in enumerate(attachments or []) if needs_processing(attachment)]
    if to_read:
        whose.check_read(attachments, requester_user_id, channel_id)

    yield {"type": "thread_id", "thread_id": thread_id}

    if to_read:
        from app.features.workflow.pdf_policy import reading_options
        saved = agent_row.get("config") or {}
        options = await reading_options(saved.get("pdf_ocr_mode"), saved.get("pii_guard_config"))
        attachments = list(attachments)
        held = thread_lock.current(thread_id)
        files = read_files(attachments, to_read, options)
        reads = iter_with_heartbeat(files if held.watched else _unless_stopped(files, held.run_id))
        try:
            async with aclosing(reads) as reading:
                async for event in reading:
                    if event is not KEEPALIVE_SENTINEL:
                        yield event
        except RunStoppedError:
            await save_question(agent_id, thread_id, message, attachments, run_id)
            await held.release()
            yield {"type": "terminated", "reason": "stopped", "message": "This was stopped."}
            return

    agent_name = agent_row.get("name", "standalone_agent")
    project_name = project_name_override or get_agent_testing_project_name(agent_name, agent_id)
    config, compiled = await _prepared(agent_row, agent_name, project_name, thread_id, waits_for)
    max_iterations: int = config.get("max_iterations", 10)
    has_checkpointer = getattr(compiled, "checkpointer", None) is not None

    run_config = _build_agent_run_config(thread_id, max_iterations)

    # Determine the graph input:
    # - Pending question → the user message answers it
    # - Checkpointer available → only new message (checkpoint has history)
    # - No checkpointer → full history from DB (guards won't pause)
    answer = await pause_gate.app_answer(compiled, run_config, message, app, requester_user_id)
    if answer is None:
        await run_origin.begin_app_request(thread_id)
    else:
        await run_origin.hand_over_to_app(thread_id)
    if note := answer.note if answer else thread_lock.current(thread_id).note:
        yield {"type": "chunk", "content": note}
    overrides = {"source": source_override, "workflow_name": workflow_name_override}
    calls_of = {key: name for key, name in overrides.items() if name}
    if answer is not None:
        query: Any = answer.query
    else:
        history = [] if has_checkpointer else await _load_chat_history(agent_id, thread_id, run_id)
        own_ids = _extract_skill_ids_from_config(agent_row.get("config"))
        # A step apart from the one above, as a note can be told in between, and no span may be open then.
        with project_scope(project_name), step_span("prepare-context", **{"session.id": thread_id}):
            memory_context, soul_summary = await asyncio.gather(
                _retrieve_agent_memories_safe(
                    agent_id, text_to_search_with(message, config.get("pii_guard_config")), tool_ids=own_ids,
                ),
                _retrieve_soul_context_safe(agent_row),
            )
        query = _build_initial_state(
            history,
            message,
            attachments,
            agent_id=agent_id,
            max_iterations=max_iterations,
            requester_user_id=requester_user_id,
            memory_context=memory_context,
            soul_summary=soul_summary,
            waits_for=waits_for,
            channel_id=channel_id,
            channel_type=channel_type,
            app_note=app_note,
            calls_of=calls_of,
        )

    if run_id:
        await mark_begun(run_id, thread_id)
    await save_question(agent_id, thread_id, message, attachments, run_id)

    await _use_files_of_plan(run_config, thread_id, query)
    if answer is None and waits_for is None:  # a plan does it once, before its first step
        await as_run(run_config, begin_with_templates())
    await as_run(run_config, asyncio.to_thread(names.give, attachments))
    stream = _stream_graph_events(
        compiled,
        query,
        run_config,
        project_name,
        agent_id=agent_id,
        agent_name=agent_name,
        thread_id=thread_id,
        config=config,
        requester_user_id=requester_user_id,
        user_message=message,
        idle_seconds=_idle_for(config, idle_seconds),
        tells_parts=waits_for is not None,  # the plan reads this stream itself
    )
    async with aclosing(stream):
        async for chunk in stream:
            yield chunk


async def resume_standalone_agent_stream(
    agent_id: str,
    thread_id: str,
    human_input: str,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
    run_id: str | None = None,
    idle_seconds: float | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Answer, in the chat, a question of a standalone agent that needs no reviewer.

    Rebuilds the same graph, loads the checkpoint for *thread_id*, and resumes
    with the answer. ``run_id`` and ``idle_seconds`` are as in ``run_standalone_agent_stream``.
    """
    agent_row = await agent_dal.get_agent_of_chat(agent_id, thread_id)
    if not agent_row:
        raise WorkflowBuilderError(
            f"Standalone agent '{agent_id}' not found", status_code=404,
        )

    async def events() -> AsyncIterator[dict[str, Any]]:
        async with _typed_turn(thread_id, run_id) as held:
            held.watched, held.answers = bool(run_id), True
            async with aclosing(
                _resume_agent_stream(
                    agent_row, agent_id, thread_id, human_input, requester_user_id, app, run_id, idle_seconds,
                ),
            ) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _resume_agent_stream(
    agent_row: dict[str, Any],
    agent_id: str,
    thread_id: str,
    human_input: str,
    requester_user_id: str | None,
    app: pause_gate.AppAnswer,
    run_id: str | None,
    idle_seconds: float | None,
) -> AsyncIterator[dict[str, Any]]:
    agent_name = agent_row.get("name", "standalone_agent")
    project_name = get_agent_testing_project_name(agent_name, agent_id)
    config, compiled = await _prepared(agent_row, agent_name, project_name, thread_id)
    if not getattr(compiled, "checkpointer", None):
        raise WorkflowBuilderError(
            "Cannot resume agent: no checkpointer configured (set CHECKPOINT_DB_URI).",
            status_code=503,
        )

    run_config = _build_agent_run_config(thread_id, config.get("max_iterations", 10))

    answer = await pause_gate.app_resume(compiled, run_config, human_input, app, requester_user_id)
    await run_origin.hand_over_to_app(thread_id)
    await _use_files_of_plan(run_config, thread_id, answer.query)
    if run_id:
        await mark_begun(run_id, thread_id)
    if answer.note:
        yield {"type": "chunk", "content": answer.note}

    async for chunk in _stream_graph_events(
        compiled,
        answer.query,
        run_config,
        project_name,
        agent_id=agent_id,
        agent_name=agent_name,
        thread_id=thread_id,
        config=config,
        requester_user_id=requester_user_id,
        user_message=human_input,
        idle_seconds=_idle_for(config, idle_seconds),
    ):
        yield chunk


async def run_agent_to_stream(
    run_id: str,
    agent_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> dict[str, Any]:
    """``execute_workflow_to_stream`` for agents: the chat of ``run_standalone_agent_stream`` in a job."""
    return await _as_one_trace(agent_id, thread_id, lambda: _until_stopped(
        run_id, thread_id, _publish(run_id, thread_id, run_standalone_agent_stream(
            agent_id, message, thread_id, attachments, requester_user_id, app=app, run_id=run_id,
            idle_seconds=_idle_seconds(), channel_type=IN_APP,
        )),
    ))


async def _as_one_trace(
    agent_id: str, thread_id: str, run: Callable[[], Coroutine[Any, Any, dict[str, Any]]],
) -> dict[str, Any]:
    """The result of ``run``, a turn of a chat. All its steps are one trace, from the preparation to the answer."""
    agent_row = None
    if is_tracing_enabled():
        with suppress(Exception):  # ``run`` reads it too, and tells what is wrong
            agent_row = await agent_dal.get_agent_of_chat(agent_id, thread_id)
    if not agent_row:
        return await run()
    name, refused = agent_row.get("name", "standalone_agent"), None
    with (
        project_scope(get_agent_testing_project_name(name, agent_row["id"])),
        step_span("chat-turn", **{"session.id": thread_id, "agent.name": name}) as facts,
    ):
        token = _turn.set(facts)
        try:
            result = await run()
        except (ConversationRefusedError, ApprovalOutOfDateError) as exc:
            result, refused, facts[_REFUSED_WITH] = {"status": "error"}, exc, exc.status_code
        finally:
            _turn.reset(token)
        # A refusal is expected, such as of a message while the last one is still answered. With 5xx something is down.
        status = "refused" if 400 <= facts.get(_REFUSED_WITH, 0) < 500 else result.get("status", "")
        facts["chat.status"] = status
        if status == "error":  # it was told to the person, not raised
            facts["error.type"] = "ChatFailed"
    if refused:
        raise refused
    return result


async def _publish(run_id: str, thread_id: str, stream: AsyncIterator[dict[str, Any]]) -> dict[str, Any]:
    """Publish the events of a chat to the Redis Stream of its run. Returns how it ended."""
    last: dict[str, Any] = {}
    async with aclosing(stream) as events:
        async for event in events:
            if event["type"] in ("guard_pending", "interrupt") and await was_stopped(run_id):
                raise RunStoppedError()  # the question has been ended with the release
            last = event
            await publish_event(run_id, event)
    status = {"done": "completed", "interrupt": "interrupted"}.get(last["type"], last["type"])
    return {**last, "status": status, "thread_id": thread_id}


async def resume_agent_to_stream(
    run_id: str,
    agent_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    approval_id: str | None,
    interrupt_id: str | None,
    is_admin: bool = False,
) -> dict[str, Any]:
    """Pass an answer on to an agent and publish the rest of its run to a Redis Stream.

    ``resume_workflow_to_stream`` for agents: with ``approval_id`` the answer is for the
    pause ``interrupt_id`` only, and ``ApprovalOutOfDateError`` is raised, with nothing
    run, when that has ended or the agent is gone. Without it the answer was typed.
    Neither has ``attachments``.
    """
    return await _as_one_trace(agent_id, thread_id, lambda: _answer_to_stream(
        run_id, agent_id, thread_id, human_input, requester_user_id, approval_id, interrupt_id, is_admin,
    ))


async def _answer_to_stream(
    run_id: str,
    agent_id: str,
    thread_id: str,
    human_input: str,
    requester_user_id: str | None,
    approval_id: str | None,
    interrupt_id: str | None,
    is_admin: bool,
) -> dict[str, Any]:
    from app.features.agents import waiting_steps

    if not approval_id:
        return await _until_stopped(run_id, thread_id, _publish(run_id, thread_id, resume_standalone_agent_stream(
            agent_id, thread_id, human_input, requester_user_id, pause_gate.AppAnswer(interrupt_id, is_admin), run_id,
            _idle_seconds(),
        )))

    async def run() -> dict[str, Any]:
        async with _hold(thread_id, run_id) as held:
            held.watched = held.answers = True
            return await _resume_agent_to_stream(
                run_id, agent_id, thread_id, human_input, requester_user_id, approval_id, interrupt_id, waits_for,
            )

    waits_for = await waiting_steps.step_of(thread_id)
    if waits_for is None:
        return await _until_stopped(run_id, thread_id, run())
    if not await waiting_steps.is_wanted(waits_for):
        logger.warning("Answer for a plan that has ended, nothing run: plan run=%s", waits_for["run_id"])
        await waiting_steps.say_it_is_closed(waits_for, thread_id)
        raise ApprovalOutOfDateError(waiting_steps.PLAN_ENDED)
    # The user's Stop button names the run of the plan.
    return await _until_stopped(waits_for["run_id"], thread_id, _until_stopped(run_id, thread_id, run()))


async def _reject_without_agent(
    run_id: str, agent_id: str, thread_id: str, approval_id: str, interrupt_id: str,
) -> dict[str, Any]:
    """End the question of a rejected action. That needs no agent, only its comment on it is missing."""
    from app.features.approvals import approval_resume

    await pause_gate.ensure_nothing_cut_off(thread_id)
    pause = await pause_gate.find_waiting_pause(thread_id, {"interrupt_id": interrupt_id})
    if pause is None or pause.answered:
        raise ApprovalOutOfDateError()
    await approval_resume.mark_started(approval_id)
    attachments = await made_files.to_deliver(agent_id, thread_id, await made_files.before_the_question(thread_id))
    await pause_gate.end_questions(thread_id)
    await thread_lock.current(thread_id).release()
    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
    await save_reply(agent_id, thread_id, REJECTED_WITHOUT_AGENT, [], attachments)
    answer = {"response": REJECTED_WITHOUT_AGENT, **({"attachments": attachments} if attachments else {})}
    await publish_event(run_id, {"type": "done", **answer})
    return {"status": "completed", "thread_id": thread_id, **answer}


async def _resume_agent_to_stream(
    run_id: str,
    agent_id: str,
    thread_id: str,
    human_input: str,
    requester_user_id: str | None,
    approval_id: str,
    interrupt_id: str,
    waits_for: dict[str, Any] | None,
) -> dict[str, Any]:
    """``waits_for`` is the step of a plan that waits for this answer, if any."""
    from app.features.approvals import approval_resume

    try:
        agent_row = await agent_dal.get_agent_of_chat(agent_id, thread_id)
        if not agent_row:
            logger.warning("Agent of an approval was deleted: agent=%s approval=%s", agent_id, approval_id)
            raise ApprovalOutOfDateError()
        agent_name = agent_row.get("name", "standalone_agent")
        project_name = get_agent_testing_project_name(agent_name, agent_id)
        with project_scope(project_name), step_span("prepare-agent", **{"session.id": thread_id}):
            config = {**await config_for_step(agent_row, waits_for), "node_name": agent_name}
            compiled = await _compile_agent_graph(_counted(await create_agent_node(config), agent_name, thread_id))
    except ApprovalOutOfDateError:
        raise
    except Exception as exc:
        logger.error("Agent of an approval not loaded: agent=%s error=%s", agent_id, type(exc).__name__)
        if is_approval(human_input):
            raise AgentNotLoadedError() from exc
        return await _reject_without_agent(run_id, agent_id, thread_id, approval_id, interrupt_id)

    run_config = _build_agent_run_config(thread_id, config.get("max_iterations", 10))
    answer = await pause_gate.approval_answer(compiled, run_config, interrupt_id, human_input)
    await _use_files_of_plan(run_config, thread_id, answer.query)
    await mark_begun(run_id, thread_id)
    await approval_resume.begin(approval_id, thread_id)
    held = thread_lock.current(thread_id)
    last: dict[str, Any] = {}
    try:
        async with _files_kept(agent_id, thread_id) as made, aclosing(_agent_events(
            compiled, answer.query, run_config, project_name,
            agent_id=agent_id, agent_name=agent_name, thread_id=thread_id, config=config,
            requester_user_id=requester_user_id, user_message=human_input, idle_seconds=_idle_for(config, _idle_seconds()),
            made=made,
        )) as events:
            await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
            async for event in events:
                if event["type"] in ("guard_pending", "interrupt") and await was_stopped(run_id):
                    raise RunStoppedError()  # the question has been ended with the release
                if event["type"] != KEEPALIVE_EVENT_TYPE:
                    last = event
                    await publish_event(run_id, event)
    except asyncio.CancelledError:
        for event in await _question_left(compiled, run_config, agent_id, thread_id, held, last.get("type", "")):
            await publish_event(run_id, event)
        raise
    except RunStoppedError:
        raise
    except (UnknownInterruptError, ApprovalOutOfDateError) as exc:
        await approval_resume.unmark_started(approval_id)
        raise exc if isinstance(exc, ApprovalOutOfDateError) else ApprovalOutOfDateError() from None
    except Exception as exc:
        logger.error("Agent resume failed: agent=%s thread=%s error=%s", agent_id, thread_id, name_for_logs(exc))
        action_note, _ = await stop.end_failed_step(thread_id)
        said = _with_note(STALLED, action_note) if isinstance(exc, _NoProgress) else told_of_failure(exc, action_note)
        await held.release()
        await publish_event(run_id, {"type": "error", "message": said, **code_of(exc)})
        return {"status": "error", "thread_id": thread_id, "error": said, "cut_off": action_note}
    if last["type"] == "done":
        return {**{k: v for k, v in last.items() if k != "type"}, "status": "completed", "thread_id": thread_id}
    return {**last, "status": "interrupted"}
