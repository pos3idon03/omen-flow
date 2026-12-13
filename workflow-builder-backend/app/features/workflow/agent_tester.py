"""Standalone agent tester: runs an agent from the standalone_agents table with persistent chat history.

A guarded tool pauses the agent as it does in a workflow, and a reviewer is asked
in the same way: the approval has this agent as its target, and the worker goes on
after the answer (``resume_agent_to_stream``). Only a pause that needs no reviewer
is answered in the chat itself.
"""

import asyncio
import json
import uuid
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import UnknownInterruptError
from langgraph.graph import END, START, StateGraph

from app.dal import agent_dal, agent_chat_dal
from app.utils.llm_compat import detect_vendor
from app.features.tracing.tracing_projects import (
    get_agent_testing_project_name,
    project_scope,
)
from app.features.auth import ownership
from app.features.observability import activity_manager
from app.features.workflow import pause_gate, run_origin, stop, thread_lock
from app.features.workflow.agent_text import NO_RESPONSE, reply_in, written
from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.features.workflow.run_event_stream import (
    KEEPALIVE_EVENT_TYPE,
    mark_begun,
    publish_event,
    set_run_ttl,
    was_stopped,
)
from app.features.workflow.workflow_executor import (
    _ask,
    _hold,
    _iter_with_heartbeat,
    _KEEPALIVE_SENTINEL,
    _is_expected_interrupt_error,
    _question_left,
    _refusals_as_events,
    _typed_turn,
    _until_stopped,
    _with_note,
    new_graph_run_id,
)
from app.features.workflow.memory_retriever import retrieve_relevant_memories
from app.features.workflow.soul_rag import retrieve_soul_context
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.agent_node.reviewed_calls import is_approval
from app.graph.state import WorkflowState
from app.utils.errors import (
    AgentNotLoadedError,
    ApprovalOutOfDateError,
    ConversationRefusedError,
    QuestionUnknownError,
    RunStoppedError,
    WorkflowBuilderError,
    text_for_people,
)
from app.utils.image_upload import extract_and_upload_images
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.url_validator import is_safe_url

logger = get_logger(__name__)

REJECTED_WITHOUT_AGENT = (
    "The action was rejected, so it was not run. The agent could not be loaded, so it did not go on."
)


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------------------
# Graph compilation helpers
# ---------------------------------------------------------------------------


async def _compile_agent_graph(agent_callable: Any, can_wait: bool = True) -> Any:
    """Build and compile the agent graph with its checkpointer.

    Without ``can_wait`` it has none: nothing could go on after an answer, so guarded tools are refused.
    """
    checkpointer = await get_async_postgres_saver() if can_wait else None

    graph = StateGraph(WorkflowState)
    graph.add_node("agent", agent_callable)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", END)

    compiled = graph.compile(checkpointer=checkpointer)
    if can_wait and not checkpointer:
        logger.warning(
            "Agent graph compiled without checkpointer. Guarded tools are refused "
            "until CHECKPOINT_DB_URI is set, because the agent cannot wait for a reviewer."
        )
    return compiled


def _build_agent_run_config(thread_id: str, max_iterations: int) -> dict[str, Any]:
    """Build the LangGraph run config with thread-scoped checkpointing."""
    return {
        "recursion_limit": max(max_iterations * 4, 20),
        "configurable": {"thread_id": thread_id, **pause_gate.STRICT_RESUME},
    }


# ---------------------------------------------------------------------------
# Message helpers
# ---------------------------------------------------------------------------


def _build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage.

    PDFs with a ``document_id`` are not inlined; the agent reads them
    iteratively via auto-injected tools.
    """
    if not attachments:
        return HumanMessage(content=message)

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    for att in attachments:
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            if url and is_safe_url(url):
                image_blocks.append({
                    "type": "image_url",
                    "image_url": {"url": url, "detail": "high"},
                })
            elif url:
                logger.warning(
                    "Blocked unsafe image URL in attachment: %s", url[:200],
                )
            ocr_text = att.get("extracted_text", "")
            if ocr_text:
                text_parts.append(f"\n[OCR text extracted from {name}]:\n{ocr_text}")
        elif file_type == "voice":
            transcript = att.get("extracted_text", "")
            if transcript:
                text_parts.append(f"\n[Voice message transcription from {name}]:\n{transcript}")
        elif file_type == "excel":
            content = att.get("extracted_text", "")
            if content:
                text_parts.append(f"\n[Excel file content – {name}]:\n{content}")
            text_parts.append(
                f"\nThe Excel file '{name}' is available for detailed analysis "
                f"using the excel_* tools. Note: Some cells may contain formulas. "
                f"If you need to edit this file, first call excel_inspect_workbook "
                f"to see the full formula map before making changes."
            )
        elif file_type == "powerpoint":
            extracted = att.get("extracted_text", "")
            if extracted:
                text_parts.append(f"\n[PowerPoint content – {name}]:\n{extracted}")
        elif file_type == "pdf":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/pdf")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[PDF document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
            elif doc_id:
                msg = (
                    f"\n[PDF document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                pdf_text = att.get("extracted_text", "")
                if pdf_text:
                    text_parts.append(f"\n[PDF content – {name}]:\n{pdf_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
        elif file_type == "document":
            shared_fname = att.get("shared_filename")
            doc_id = att.get("document_id")
            total = att.get("total_pages", 0)
            stor_path = att.get("storage_path", "")
            mime = att.get("mime_type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            if shared_fname:
                shared_fname = sanitize_filename(shared_fname)
                from app.utils.config import get_markitdown_shared_dir
                markitdown_dir = get_markitdown_shared_dir()
                text_parts.append(
                    f"\n[Word document '{name}' uploaded for MarkItDown processing, "
                    f"shared_filename: {shared_fname}, "
                    f'uri: "file:///{markitdown_dir.lstrip("/")}/{shared_fname}"]'
                )
            elif doc_id:
                msg = (
                    f"\n[Word document '{name}' uploaded — {total} pages, "
                    f"document_id: {doc_id}]"
                )
                if stor_path:
                    msg += (
                        f"\n[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )
                text_parts.append(msg)
            else:
                doc_text = att.get("extracted_text", "")
                if doc_text:
                    text_parts.append(f"\n[Word document content – {name}]:\n{doc_text}")
                if stor_path:
                    text_parts.append(
                        f"[Attachment info: storage_path='{stor_path}', "
                        f"filename='{name}', mime_type='{mime}']"
                    )

    combined_text = "\n".join(text_parts)

    if not image_blocks:
        return HumanMessage(content=combined_text, additional_kwargs=written(message, attachments))

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    content.extend(image_blocks)
    return HumanMessage(content=content, additional_kwargs=written(message, attachments))


async def _load_chat_history(
    agent_id: str,
    thread_id: str,
) -> list[HumanMessage | AIMessage]:
    """Load previous messages from persistent storage into LangChain message objects."""
    rows = await agent_chat_dal.get_thread_messages(agent_id, thread_id)
    messages: list[HumanMessage | AIMessage] = []
    for row in rows:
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
) -> dict[str, Any]:
    """Build a WorkflowState dict including chat history plus the new user message."""
    human_msg = _build_human_message(message, attachments)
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
        "requester_user_id": requester_user_id or "",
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
        logger.warning("Failed to extract response from graph state: %s", exc)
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
    source_override: str | None = None,
    workflow_name_override: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run the compiled graph and yield its events for the app. Errors are raised.

    Handles LLM streaming, tool calls, pauses and message persistence. Used by
    the chat and by the worker, for first runs and for resumes. The last event
    is ``done``, or ``guard_pending`` and ``interrupt`` when the agent waits:
    one app knows the first and another the second.

    Deduplication: tracks already-emitted text hashes so the same content
    is never sent as both ``thinking`` and ``chunk``.
    """
    held = thread_lock.current(thread_id)
    full_response_parts: list[str] = []
    tool_names: list[str] = []
    started_at = datetime.now(UTC)
    last_llm_output: AIMessage | None = None
    last_text_only_output: AIMessage | None = None
    node_response: str | None = None
    _emitted_hashes: set[int] = set()

    def _dedup_text(text: str) -> bool:
        """Return True if this text was already emitted (skip it)."""
        h = hash(text.strip()[:500])
        if h in _emitted_hashes:
            return True
        _emitted_hashes.add(h)
        return False

    try:
        with project_scope(project_name):
            async for event in _iter_with_heartbeat(
                held.steps(compiled.astream_events(query, config=run_config, version="v2")),
            ):
                if event is _KEEPALIVE_SENTINEL:
                    yield {"type": KEEPALIVE_EVENT_TYPE}
                    continue

                kind = event.get("event", "")

                if kind == "on_chat_model_end":
                    output = event.get("data", {}).get("output")
                    if isinstance(output, AIMessage):
                        last_llm_output = output
                        has_tools = bool(getattr(output, "tool_calls", None))
                        text = extract_text_content(output.content)
                        if not text:
                            logger.info(
                                "on_chat_model_end: empty text from content_type=%s, repr=%.300s",
                                type(output.content).__name__,
                                repr(output.content)[:300],
                            )
                        if text and not _dedup_text(text):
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
                        yield {"type": "tool_result", "name": tool_name}

    except Exception as exc:
        if isinstance(exc, UnknownInterruptError) or not _is_expected_interrupt_error(exc):
            raise
        logger.info("Agent graph interrupted (guard pending): agent_id=%s", agent_id)

    question = None
    if getattr(compiled, "checkpointer", None) is not None:
        question = await held.finish(lambda: _ask(
            compiled, run_config, thread_id, agent_id,
            requested_by=requester_user_id, workflow_name=agent_name, user_message=user_message,
            target_type="agent",
        ))

    if question:
        await held.release()
        for event in _question_events(question, agent_id, thread_id):
            yield event
        return

    authoritative_output = last_text_only_output or last_llm_output
    if authoritative_output:
        authoritative_output = await extract_and_upload_images(authoritative_output)

    final_text = ""

    joined_parts = "".join(full_response_parts)
    if joined_parts:
        final_text = joined_parts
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

    final_text = final_text or NO_RESPONSE
    await held.release()
    yield {"type": "done", "response": final_text}
    await save_reply(agent_id, thread_id, final_text, tool_names)

    try:
        await _log_agent_test_activity(
            thread_id=thread_id,
            agent_name=agent_name,
            config=config,
            last_llm_output=last_llm_output,
            started_at=started_at,
            source_override=source_override,
            workflow_name_override=workflow_name_override,
        )
    except Exception as exc:
        logger.warning("Failed to log agent test activity: %s", exc)


async def save_reply(agent_id: str, thread_id: str, text: str, tool_names: list[str]) -> None:
    """Add what the agent said to its chat's history."""
    await _save_message(agent_id, thread_id, "assistant", text, tool_calls=tool_names)


async def _save_message(agent_id: str, thread_id: str, role: str, text: str, **details: Any) -> None:
    """Add a message to the chat's history. A failure is only logged: the run does not need it."""
    try:
        await agent_chat_dal.save_message(
            agent_id=agent_id, thread_id=thread_id, role=role, content=text, **details,
        )
    except Exception as exc:
        # The text of a database error can repeat the message.
        logger.warning("Message not saved: agent=%s role=%s error=%s", agent_id, role, type(exc).__name__)


def _question_events(question: dict[str, Any], agent_id: str, thread_id: str) -> list[dict[str, Any]]:
    return [
        {"type": kind, "thread_id": thread_id, "agent_id": agent_id, **question}
        for kind in ("guard_pending", "interrupt")
    ]


async def _stream_graph_events(
    compiled: Any, query: Any, run_config: dict[str, Any], project_name: str, *, agent_id: str,
    timeout_seconds: int | None = None, **options: Any,
) -> AsyncIterator[str]:
    """``_agent_events`` as SSE text for the chat, where an error is an event too.

    Ends with ``terminated`` after ``timeout_seconds``, but never in place of a
    question: its approval is stored by then. An error has ``may_wait`` when
    nobody knows whether the agent asks something.
    """
    clock = asyncio.get_running_loop().time
    deadline = clock() + timeout_seconds if timeout_seconds else None
    try:
        async with aclosing(_agent_events(
            compiled, query, run_config, project_name, agent_id=agent_id, **options,
        )) as events:
            async for event in events:
                yield ": keepalive\n\n" if event["type"] == KEEPALIVE_EVENT_TYPE else _sse_event(event)
                if deadline and clock() >= deadline and "interrupted" not in event:
                    logger.warning("Agent timed out after %ds: agent=%s", timeout_seconds, agent_id)
                    yield _sse_event({
                        "type": "terminated", "message": f"Execution timed out after {timeout_seconds}s",
                    })
                    return
    except asyncio.CancelledError:
        logger.info("Agent stream cancelled: agent_id=%s", agent_id)
        yield _sse_event({"type": "terminated", "message": "Client disconnected"})
        raise  # or a plan would go on with its next step
    except RunStoppedError:
        await thread_lock.current(options["thread_id"]).release()
        yield _sse_event({"type": "terminated", "message": "This was stopped."})
    except (ApprovalOutOfDateError, ConversationRefusedError):
        raise
    except Exception as exc:
        logger.error("Standalone agent execution failed: %s", type(exc).__name__)
        unknown = {"may_wait": True} if isinstance(exc, QuestionUnknownError) else {}
        action_note, _ = await stop.end_failed_step(options["thread_id"])
        yield _sse_event({"type": "error", "message": _with_note(text_for_people(exc), action_note), **unknown})


# ---------------------------------------------------------------------------
# Memory helpers
# ---------------------------------------------------------------------------


def _extract_skill_ids_from_config(config: dict[str, Any]) -> list[str]:
    """Extract skill/tool UUIDs from an agent config, mirroring
    ``_extract_tool_map_from_manifest`` for workflows.

    The ``skills`` list may contain either config dicts (``{"id": "...", "name": "..."}``)
    or plain string IDs; both forms are accepted.
    """
    ids: list[str] = []
    for skill in config.get("skills", []):
        if isinstance(skill, dict):
            tid = str(skill.get("id", "")).strip()
        else:
            tid = str(skill).strip()
        if tid:
            ids.append(tid)
    return ids


async def _retrieve_agent_memories_safe(
    agent_id: str,
    message: str,
    tool_ids: list[str] | None = None,
) -> str:
    """Retrieve cross-run memories for a standalone agent, swallowing errors."""
    try:
        return await retrieve_relevant_memories(
            workflow_id=agent_id,
            org_id="default",
            user_message=message,
            tool_ids=tool_ids or [],
        )
    except Exception as exc:
        logger.warning("Agent memory retrieval failed (non-fatal): %s", exc)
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
    }


async def _retrieve_soul_context_safe(agent_row: dict[str, Any]) -> str:
    """Retrieve SOUL context for a standalone agent, swallowing errors."""
    try:
        manifest = _agent_config_to_manifest(agent_row)
        result = await retrieve_soul_context(manifest)
        return result.get("soul_summary", "")
    except Exception as exc:
        logger.warning("Agent SOUL retrieval failed (non-fatal): %s", exc)
        return ""


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def new_chat_id(agent_id: str) -> str:
    return f"ag-{agent_id[:8]}-{uuid.uuid4().hex[:8]}"


async def run_standalone_agent_stream(
    agent_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    project_name_override: str | None = None,
    timeout_seconds: int | None = None,
    source_override: str | None = None,
    workflow_name_override: str | None = None,
    waits_for: dict[str, Any] | None = None,
    can_wait: bool = True,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> AsyncIterator[str]:
    """Run a standalone agent with persistent chat and stream the response via SSE.

    A route claims its ``thread_id`` first. Without one, as for a step of a plan, this gives the
    requester a new conversation.

    Reuses ``create_agent_node`` for identical behaviour to workflow execution.
    Each standalone agent traces to its own Phoenix project ``ag-{name}-{id8}``
    unless ``project_name_override`` is given (used by the deep-agent orchestrator
    to group all traces under a single chain).

    When *timeout_seconds* is set, the whole graph execution is capped at that
    duration.  If it fires, a ``terminated`` event is emitted with whatever
    partial output was captured.

    When *source_override* / *workflow_name_override* are set, observability
    events are logged under that source and workflow name instead of the
    default ``agent_testing``.

    ``waits_for`` is the plan step this run belongs to (see ``waiting_steps``).
    Without ``can_wait`` no reviewer can be asked, and guarded tools are refused.
    ``app`` says which question the message answers (see ``pause_gate.app_answer``).
    """
    agent_row = await agent_dal.get_agent(agent_id)
    if not agent_row:
        raise WorkflowBuilderError(f"Standalone agent '{agent_id}' not found", status_code=404)
    if not thread_id:
        thread_id = new_chat_id(agent_id)
        await ownership.record(thread_id, requester_user_id)

    async def events() -> AsyncIterator[str]:
        async with _typed_turn(thread_id):
            async with aclosing(_run_agent_stream(
                agent_row, agent_id, message, thread_id, attachments, requester_user_id,
                project_name_override, timeout_seconds, source_override, workflow_name_override,
                waits_for, can_wait, app,
            )) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _run_agent_stream(
    agent_row: dict[str, Any],
    agent_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    project_name_override: str | None,
    timeout_seconds: int | None,
    source_override: str | None,
    workflow_name_override: str | None,
    waits_for: dict[str, Any] | None,
    can_wait: bool,
    app: pause_gate.AppAnswer,
) -> AsyncIterator[str]:
    from app.features.channels.file_processor import needs_processing, process_raw_attachment
    if attachments and any(needs_processing(a) for a in attachments):
        agent_config = agent_row.get("config", {}) or {}
        from app.features.workflow.pdf_policy import normalize_pdf_ocr_mode, resolve_llm_for_ocr
        ocr_mode = normalize_pdf_ocr_mode(agent_config.get("pdf_ocr_mode"))
        llm_kw: dict[str, Any] = {}
        if ocr_mode == "llm_ocr":
            try:
                resolved = await resolve_llm_for_ocr()
                if resolved:
                    llm_kw.update(llm_model=resolved.model, llm_api_key=resolved.api_key,
                                  llm_model_type=resolved.model_type, llm_api_base=resolved.api_base)
                else:
                    ocr_mode = "pymupdf"
            except Exception:
                ocr_mode = "pymupdf"
        enriched: list[dict[str, Any]] = []
        for att in attachments:
            if needs_processing(att):
                att = await process_raw_attachment(att, pdf_ocr_mode=ocr_mode, **llm_kw)
            enriched.append(att)
        attachments = enriched

    yield _sse_event({"type": "thread_id", "thread_id": thread_id})

    config = agent_row.get("config", {}) or {}
    agent_name = agent_row.get("name", "standalone_agent")
    config["node_name"] = agent_name
    max_iterations: int = config.get("max_iterations", 10)

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        logger.error("Failed to build standalone agent callable: %s", type(exc).__name__)
        raise WorkflowBuilderError(f"The agent could not be started. {text_for_people(exc)}", status_code=400)

    compiled = await _compile_agent_graph(agent_callable, can_wait=can_wait)
    has_checkpointer = getattr(compiled, "checkpointer", None) is not None

    project_name = project_name_override or get_agent_testing_project_name(agent_name, agent_id)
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
        yield _sse_event({"type": "chunk", "content": note})
    if answer is not None:
        query: Any = answer.query
    elif has_checkpointer:
        skill_ids = _extract_skill_ids_from_config(config)
        memory_context, soul_summary = await asyncio.gather(
            _retrieve_agent_memories_safe(agent_id, message, tool_ids=skill_ids),
            _retrieve_soul_context_safe(agent_row),
        )
        query = _build_initial_state(
            [],
            message,
            attachments,
            agent_id=agent_id,
            max_iterations=max_iterations,
            requester_user_id=requester_user_id,
            memory_context=memory_context,
            soul_summary=soul_summary,
            waits_for=waits_for,
        )
    else:
        history = await _load_chat_history(agent_id, thread_id)
        skill_ids = _extract_skill_ids_from_config(config)
        memory_context, soul_summary = await asyncio.gather(
            _retrieve_agent_memories_safe(agent_id, message, tool_ids=skill_ids),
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
        )

    await _save_message(agent_id, thread_id, "user", message, attachments=[a for a in (attachments or [])])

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
        source_override=source_override,
        workflow_name_override=workflow_name_override,
        timeout_seconds=timeout_seconds,
    )
    async with aclosing(stream):
        async for chunk in stream:
            yield chunk


async def resume_standalone_agent_stream(
    agent_id: str,
    thread_id: str,
    decision: str,
    feedback: str | None = None,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> AsyncIterator[str]:
    """Answer, in the chat, a question of a standalone agent that needs no reviewer.

    Rebuilds the same graph, loads the checkpoint for *thread_id*, and resumes
    with the decision. A reviewer's answer comes through ``resume_agent_to_stream``.
    """
    agent_row = await agent_dal.get_agent(agent_id)
    if not agent_row:
        raise WorkflowBuilderError(
            f"Standalone agent '{agent_id}' not found", status_code=404,
        )

    async def events() -> AsyncIterator[str]:
        async with _typed_turn(thread_id):
            async with aclosing(
                _resume_agent_stream(agent_row, agent_id, thread_id, decision, feedback, requester_user_id, app),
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
    decision: str,
    feedback: str | None,
    requester_user_id: str | None,
    app: pause_gate.AppAnswer,
) -> AsyncIterator[str]:
    config = agent_row.get("config", {}) or {}
    agent_name = agent_row.get("name", "standalone_agent")
    config["node_name"] = agent_name
    max_iterations: int = config.get("max_iterations", 10)

    try:
        agent_callable = await create_agent_node(config)
    except Exception as exc:
        logger.error("Failed to build agent callable for resume: %s", type(exc).__name__)
        raise WorkflowBuilderError(f"The agent could not be started. {text_for_people(exc)}", status_code=400)

    compiled = await _compile_agent_graph(agent_callable)
    if not getattr(compiled, "checkpointer", None):
        raise WorkflowBuilderError(
            "Cannot resume agent: no checkpointer configured (set CHECKPOINT_DB_URI).",
            status_code=503,
        )

    project_name = get_agent_testing_project_name(agent_name, agent_id)
    run_config = _build_agent_run_config(thread_id, max_iterations)

    if decision == "approved":
        human_input = "approved"
    elif feedback:
        human_input = f"rejected: {feedback}"
    else:
        human_input = "rejected"

    answer = await pause_gate.app_resume(compiled, run_config, human_input, app, requester_user_id)
    await run_origin.hand_over_to_app(thread_id)
    if answer.note:
        yield _sse_event({"type": "chunk", "content": answer.note})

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
    ):
        yield chunk


async def resume_agent_to_stream(
    run_id: str,
    agent_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    approval_id: str,
    interrupt_id: str,
) -> dict[str, Any]:
    """Pass a reviewer's answer on to an agent and publish the rest of its run to a Redis Stream.

    ``resume_workflow_to_stream`` for agents: the answer is for the pause
    ``interrupt_id`` only, and ``ApprovalOutOfDateError`` is raised, with nothing
    run, when that has ended or the agent is gone. An approval has no ``attachments``.
    """
    from app.features.agents import waiting_steps

    async def run() -> dict[str, Any]:
        async with _hold(thread_id, run_id) as held:
            held.watched = held.answers = True
            return await _resume_agent_to_stream(
                run_id, agent_id, thread_id, human_input, requester_user_id, approval_id, interrupt_id,
            )

    step = await waiting_steps.step_of(thread_id)
    if step is None:
        return await _until_stopped(run_id, thread_id, run())
    if not await waiting_steps.is_wanted(step):
        logger.warning("Answer for a plan that has ended, nothing run: plan run=%s", step["run_id"])
        await waiting_steps.say_it_is_closed(step, thread_id)
        raise ApprovalOutOfDateError(waiting_steps.PLAN_ENDED)
    # The user's Stop button names the run of the plan.
    return await _until_stopped(step["run_id"], thread_id, _until_stopped(run_id, thread_id, run()))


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
    await pause_gate.end_questions(thread_id)
    await thread_lock.current(thread_id).release()
    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
    await publish_event(run_id, {"type": "done", "response": REJECTED_WITHOUT_AGENT})
    await save_reply(agent_id, thread_id, REJECTED_WITHOUT_AGENT, [])
    return {"status": "completed", "thread_id": thread_id, "response": REJECTED_WITHOUT_AGENT}


async def _resume_agent_to_stream(
    run_id: str,
    agent_id: str,
    thread_id: str,
    human_input: str,
    requester_user_id: str | None,
    approval_id: str,
    interrupt_id: str,
) -> dict[str, Any]:
    from app.features.approvals import approval_resume

    try:
        agent_row = await agent_dal.get_agent(agent_id)
        if not agent_row:
            logger.warning("Agent of an approval was deleted: agent=%s approval=%s", agent_id, approval_id)
            raise ApprovalOutOfDateError()
        agent_name = agent_row.get("name", "standalone_agent")
        config = {**(agent_row.get("config") or {}), "node_name": agent_name}
        compiled = await _compile_agent_graph(await create_agent_node(config))
    except ApprovalOutOfDateError:
        raise
    except Exception as exc:
        logger.error("Agent of an approval not loaded: agent=%s error=%s", agent_id, type(exc).__name__)
        if is_approval(human_input):
            raise AgentNotLoadedError() from exc
        return await _reject_without_agent(run_id, agent_id, thread_id, approval_id, interrupt_id)

    run_config = _build_agent_run_config(thread_id, config.get("max_iterations", 10))
    answer = await pause_gate.approval_answer(compiled, run_config, interrupt_id, human_input)
    await mark_begun(run_id, thread_id)
    await approval_resume.begin(approval_id, thread_id)
    held = thread_lock.current(thread_id)
    last: dict[str, Any] = {}
    try:
        async with aclosing(_agent_events(
            compiled, answer.query, run_config, get_agent_testing_project_name(agent_name, agent_id),
            agent_id=agent_id, agent_name=agent_name, thread_id=thread_id, config=config,
            requester_user_id=requester_user_id, user_message=human_input,
        )) as events:
            await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
            async for event in events:
                if event["type"] in ("guard_pending", "interrupt") and await was_stopped(run_id):
                    raise RunStoppedError()  # the question has been ended with the release
                if event["type"] != KEEPALIVE_EVENT_TYPE:
                    last = event
                    await publish_event(run_id, event)
    except asyncio.CancelledError:
        question = await held.finish(lambda: _question_left(compiled, run_config, thread_id))
        if question and last.get("type") not in ("interrupt", "done") and not await was_stopped(run_id):
            await held.release()
            for event in _question_events(question, agent_id, thread_id):
                await publish_event(run_id, event)
        raise
    except RunStoppedError:
        raise
    except (UnknownInterruptError, ApprovalOutOfDateError) as exc:
        await approval_resume.unmark_started(approval_id)
        raise exc if isinstance(exc, ApprovalOutOfDateError) else ApprovalOutOfDateError() from None
    except Exception as exc:
        logger.error("Agent resume failed: agent=%s thread=%s error=%s", agent_id, thread_id, type(exc).__name__)
        action_note, _ = await stop.end_failed_step(thread_id)
        said = _with_note(text_for_people(exc), action_note)
        await held.release()
        await publish_event(run_id, {"type": "error", "message": said})
        await set_run_ttl(run_id)
        return {"status": "error", "thread_id": thread_id, "error": said, "cut_off": action_note}
    if last["type"] == "done":
        return {"status": "completed", "thread_id": thread_id, "response": last["response"]}
    return {**last, "status": "interrupted"}


# ---------------------------------------------------------------------------
# Observability
# ---------------------------------------------------------------------------


async def _log_agent_test_activity(
    *,
    thread_id: str,
    agent_name: str,
    config: dict[str, Any],
    last_llm_output: AIMessage | None,
    started_at: datetime,
    source_override: str | None = None,
    workflow_name_override: str | None = None,
) -> None:
    """Log an observability event for a standalone agent test run.

    When *source_override* / *workflow_name_override* are provided the event
    is attributed to that source and virtual workflow (e.g. Deep Agent or
    Free Planning) instead of the default ``agent_testing``.
    """
    try:
        llm_cfg = config.get("llm_config") or {}
        vendor_name = str(llm_cfg.get("vendor_name", ""))
        model_name = str(llm_cfg.get("name") or llm_cfg.get("model_name") or "")
        usage = await activity_manager.extract_usage_details(
            last_llm_output,
            configured_vendor_name=vendor_name,
            configured_model_name=model_name,
            fallback_vendor_name=detect_vendor(llm_cfg),
        )
        await activity_manager.log_event(
            thread_id=thread_id,
            source=source_override or "agent_testing",
            workflow_name=workflow_name_override or "",
            event_type="llm_response",
            actor_name=agent_name,
            node_name=agent_name,
            node_type="agent",
            model_name=usage.get("model_name", model_name),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
            prompt_tokens_cost=usage.get("prompt_tokens_cost", 0.0),
            completion_tokens_cost=usage.get("completion_tokens_cost", 0.0),
            total_cost=usage.get("total_cost", 0.0),
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
    except Exception as exc:
        logger.warning("Failed to log standalone agent test activity: %s", exc)
