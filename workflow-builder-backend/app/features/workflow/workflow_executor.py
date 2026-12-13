"""WorkflowExecutor: runs compiled graphs with streaming and thread management."""

import asyncio
import hashlib
import json
import uuid
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime
from typing import Any, AsyncIterator, Coroutine

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphRecursionError, UnknownInterruptError
from langgraph.types import Overwrite

from app.dal import agent_dal, approval_dal, logger_activity_dal, workflow_dal
from app.features.observability import activity_manager
from app.features.observability.activity_manager import STEP_LIMIT
from app.features.tracing.tracing_integration import flush_traces
from app.features.tracing.tracing_projects import get_workflow_project_name, project_scope
from app.features.workflow import pause_gate, run_origin, thread_lock
from app.features.workflow.agent_text import (
    AT_LIMIT,
    NO_RESPONSE,
    NOTHING_TO_SHOW,
    REQUEST,
    WRITTEN,
    last_request,
    not_carried_out,
    plain,
    reply_in,
    written,
)
from app.features.workflow.attachment_batcher import batch_attachments, resolve_batch_size_from_manifest
from app.features.workflow.memory_retriever import retrieve_relevant_memories
from app.features.workflow.run_event_stream import (
    is_cancellation_requested,
    queued_on,
    was_stopped,
    was_thread_stopped,
)
from app.features.workflow.soul_rag import retrieve_soul_context
from app.features.workflow.workflow_compiler import compile_workflow
from app.graph.nodes.agent_node.documents import cleanup_document_resources
from app.graph.nodes.node_utils import open_tasks
from app.utils.errors import (
    AgentNotLoadedError,
    ApprovalOutOfDateError,
    ApprovedToolGoneError,
    ConversationRefusedError,
    NoQuestionError,
    QuestionStoppedError,
    QuestionUnknownError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
    WorkflowExecutionError,
    code_of,
    text_for_people,
)
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_EVALUATION_ENABLED = True


def _get_current_trace_id() -> str | None:
    """Extract the current OTEL trace ID as a hex string, or None."""
    try:
        from opentelemetry import trace as trace_api

        span = trace_api.get_current_span()
        ctx = span.get_span_context()
        if ctx and ctx.trace_id:
            return format(ctx.trace_id, "032x")
    except Exception:
        pass
    return None


async def _dispatch_evaluation(
    thread_id: str,
    workflow_id: str,
    trace_id: str | None,
    node_outputs: list[dict[str, Any]],
    *,
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
    phoenix_project: str = "",
) -> None:
    """Fire-and-forget evaluation dispatch."""
    if not _EVALUATION_ENABLED:
        return
    try:
        from app.features.evaluation import evaluation_manager

        path_taken = [n["node"] for n in node_outputs if n.get("node")]
        await evaluation_manager.trigger_evaluation(
            thread_id=thread_id,
            workflow_id=workflow_id,
            trace_id=trace_id,
            path_taken=path_taken,
            user_message=user_message,
            final_response=final_response,
            workflow_name=workflow_name,
            phoenix_project=phoenix_project,
            node_outputs=node_outputs,
        )
    except Exception as exc:
        logger.warning("Evaluation dispatch failed (non-fatal): %s", exc)


async def _dispatch_memory_extraction(
    workflow_id: str,
    thread_id: str,
    node_outputs: list[dict[str, Any]],
    *,
    user_message: str = "",
    tool_map: dict[str, str] | None = None,
) -> None:
    """Fire-and-forget: enqueue memory extraction for a completed run."""
    try:
        from app.features.queue.redis_pool import redis_manager

        pool = redis_manager.arq_pool
        await pool.enqueue_job(
            "run_memory_extraction",
            workflow_id,
            thread_id,
            node_outputs,
            user_message,
            tool_map or {},
        )
        logger.info("Enqueued memory extraction: workflow=%s thread=%s", workflow_id, thread_id)
    except Exception as exc:
        logger.warning("Memory extraction dispatch failed (non-fatal): %s", exc)

_active_run_tasks: dict[str, asyncio.Task] = {}
_compiled_cache: dict[str, tuple[Any, dict[str, Any], str]] = {}


def _is_expected_interrupt_error(exc: Exception) -> bool:
    """Return True when an exception represents a normal graph interrupt.

    LangGraph versions may bubble interrupt exceptions using different class
    names/modules, so detect known variants across the exception chain.
    A refused answer is not a pause, although its name says "interrupt".
    """
    if isinstance(exc, UnknownInterruptError):
        return False
    current: Exception | None = exc
    while current is not None:
        cls = current.__class__
        name = cls.__name__.lower()
        module = cls.__module__.lower()
        if "graphinterrupt" in name:
            return True
        if module.startswith("langgraph") and "interrupt" in name:
            return True
        next_exc = current.__cause__ or current.__context__
        current = next_exc if isinstance(next_exc, Exception) else None
    return False


async def _ensure_attachments_processed(
    attachments: list[dict[str, Any]] | None,
    workflow_id: str,
    *,
    agent_id: str | None = None,
    publish_fn=None,
    run_id: str | None = None,
) -> list[dict[str, Any]] | None:
    """Process any raw (unprocessed) attachments before the graph runs.

    When the frontend uses deferred upload, attachments arrive without
    ``extracted_text`` / ``document_id``.  This function detects those
    and enriches them via ``process_raw_attachment``, optionally emitting
    ``doc_progress`` / ``doc_done`` SSE events for each file.
    """
    if not attachments:
        return attachments

    from app.features.channels.file_processor import needs_processing, process_raw_attachment
    from app.features.workflow.pdf_policy import (
        normalize_pdf_ocr_mode,
        resolve_llm_for_ocr,
        resolve_pdf_ocr_mode_from_manifest,
    )

    raw_indices = [i for i, a in enumerate(attachments) if needs_processing(a)]
    if not raw_indices:
        return attachments

    pdf_ocr_mode = normalize_pdf_ocr_mode(None)
    try:
        from app.features.workflow.workflow_manager import get_manifest
        manifest = await get_manifest(workflow_id)
        pdf_ocr_mode = resolve_pdf_ocr_mode_from_manifest(manifest)
    except Exception:
        pass

    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_model_type: str = ""
    llm_api_base: str = ""
    if pdf_ocr_mode == "llm_ocr":
        try:
            resolved = await resolve_llm_for_ocr(
                workflow_id=workflow_id, agent_id=agent_id,
            )
            if resolved:
                llm_model = resolved.model
                llm_api_key = resolved.api_key
                llm_model_type = resolved.model_type
                llm_api_base = resolved.api_base
            else:
                pdf_ocr_mode = "pymupdf"
        except Exception:
            pdf_ocr_mode = "pymupdf"

    processed = list(attachments)
    for idx in raw_indices:
        att = attachments[idx]
        filename = att.get("original_name", "file")

        if publish_fn and run_id:
            await publish_fn(run_id, {
                "type": "doc_progress",
                "filename": filename,
                "step": "processing",
                "progress": 0,
                "method": pdf_ocr_mode,
            })

        try:
            enriched = await process_raw_attachment(
                att,
                pdf_ocr_mode=pdf_ocr_mode,
                llm_model=llm_model,
                llm_api_key=llm_api_key,
                llm_model_type=llm_model_type,
                llm_api_base=llm_api_base,
            )
            processed[idx] = enriched
        except Exception as exc:
            logger.warning("Failed to process attachment %s: %s", filename, exc)

        if publish_fn and run_id:
            await publish_fn(run_id, {
                "type": "doc_done",
                "filename": filename,
            })

    return processed


def new_thread_id() -> str:
    return f"thread_{uuid.uuid4().hex[:12]}"


def new_trigger_thread_id() -> str:
    return f"{run_origin.THREAD_PREFIX}{uuid.uuid4().hex[:12]}"


def new_graph_run_id() -> str:
    """The "run_id" in the state of one request, which stays the same when the run goes on after a question."""
    return f"run_{uuid.uuid4().hex[:12]}"


@asynccontextmanager
async def _hold(thread_id: str, run_id: str | None = None) -> AsyncIterator[thread_lock.Hold]:
    """The thread for one run. A question of a run that is cut off gets its approval first.

    A question that the agent itself can no longer use an answer to is ended, and
    so is every question of a run that the user stopped, or that failed after an
    approved action.
    """
    from app.features.workflow import stop

    async def end() -> None:
        await stop.end_if_stopped(thread_id, run_id, held.answers)
        await stop.end_cut_off_action(thread_id)
        await delete_documents(thread_id)

    run_id = run_id or uuid.uuid4().hex  # so that a stop of the thread finds every run
    async with thread_lock.hold(
        thread_id, settle=lambda: _ensure_reviewer_asked(thread_id), run_id=run_id,
    ) as held:
        held.at_end = end
        try:
            yield held
        except ApprovedToolGoneError:
            await pause_gate.end_questions(thread_id)
            raise


@asynccontextmanager
async def _typed_turn(thread_id: str, run_id: str | None = None) -> AsyncIterator[thread_lock.Hold]:
    """One message from a person: allowed on this thread, and the only one at work there.

    Raises a ``ConversationRefusedError`` before anything has changed. An answer
    whose question was stopped while it was queued is refused, not taken for a new request.
    An approved action that was cut off has no question any more: ``Hold.note`` says so to the sender.
    """
    from app.features.workflow import stop

    await pause_gate.ensure_typed_allowed(thread_id)
    async with _hold(thread_id, run_id) as held:
        _, asker = await queued_on(run_id) if run_id else (None, None)
        if asker and await is_cancellation_requested(asker):
            raise QuestionStoppedError()
        held.note = await stop.end_cut_off_action(thread_id)
        try:
            yield held
        except NoQuestionError:
            if held.note:
                raise NoQuestionError(held.note) from None
            raise


async def _refusals_as_events(events: AsyncIterator[str]) -> AsyncIterator[str]:
    """A stream has no status code to refuse with, so the reason is its last event."""
    try:
        async with aclosing(events):
            async for event in events:
                yield event
    except (ConversationRefusedError, ApprovalOutOfDateError) as exc:
        yield _sse_event({"type": "error", "message": exc.message, **code_of(exc)})


def _with_note(response: str, note: str) -> str:
    return "\n\n".join(text for text in (response, note) if text)


async def execute_workflow(
    workflow_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    run_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> dict[str, Any]:
    """Execute a compiled workflow and return the full response.

    If the given ``thread_id`` waits for an answer from the chat, the message
    is that answer, as far as ``app`` allows (see ``pause_gate.app_answer``).
    A run that stopped without a question is not continued: the message starts
    a new request, with the conversation so far as its context.

    A job gives its ``run_id``. On it is stored that the graph began, and how the
    run ended or that it asked: all that a retry of the job needs to know.
    """
    thread_id = thread_id or new_thread_id()
    async with _typed_turn(thread_id, run_id):
        return await _execute_workflow(
            workflow_id, message, thread_id, attachments, requester_user_id, run_id, app,
        )


async def _execute_workflow(
    workflow_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    run_id: str | None,
    app: pause_gate.AppAnswer,
) -> dict[str, Any]:
    from app.features.workflow.run_event_stream import mark_begun, publish_event

    attachments = await _ensure_attachments_processed(attachments, workflow_id)
    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    batch_size = resolve_batch_size_from_manifest(manifest)
    batches = batch_attachments(attachments, batch_size)

    answer = await pause_gate.app_answer(
        compiled, config, _build_resume_value(message, attachments), app, requester_user_id,
    )
    if answer is not None:
        logger.info("Auto-resuming interrupted thread %s", thread_id)
        await run_origin.hand_over_to_app(thread_id)
        query, batches = answer.query, []  # the answer holds every file
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="chat",
            event_type="workflow_resumed",
            started_at=started_at,
        )
    else:
        await run_origin.begin_app_request(thread_id)
        soul_context = await retrieve_soul_context(manifest)
        tool_map = _extract_tool_map_from_manifest(manifest)
        memory_context = await _retrieve_memories_safe(
            workflow_id, message, tool_ids=list(tool_map.keys()),
        )
        first_batch = batches[0] if batches else attachments
        batch_hint = (
            f"\n\n[Processing batch 1 of {len(batches)}]"
            if len(batches) > 1 else ""
        )
        query = _build_initial_query(
            message + batch_hint,
            manifest,
            first_batch,
            soul_context=soul_context,
            thread_id=thread_id,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            requester_user_id=requester_user_id,
            memory_context=memory_context,
        )
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="chat",
            event_type="workflow_started",
            started_at=started_at,
        )

    tool_map = _extract_tool_map_from_manifest(manifest)
    all_node_outputs: list[dict[str, Any]] = []
    total_steps = 0
    interrupt = None
    held = thread_lock.current(thread_id)

    async def record_end(asked: bool) -> None:
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="workflow",
            **({"event_type": "workflow_interrupted"} if asked else _end_of(all_node_outputs)),
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        if run_id:
            await publish_event(run_id, {"type": "interrupt" if asked else "done", "thread_id": thread_id})

    async def end() -> None:
        if interrupt:
            await _dispatch_approval(
                interrupt,
                thread_id,
                workflow_id,
                requested_by=requester_user_id,
                workflow_name=manifest.get("name", ""),
                user_message=message,
                user_attachments=attachments,
            )
        await record_end(bool(interrupt))

    async def end_cut_off() -> None:
        if await _question_left(compiled, config, thread_id):
            await record_end(True)

    try:
        if run_id:
            await mark_begun(run_id, thread_id, started_at)
        await _keep_documents(attachments, thread_id)
        node_outputs, steps, interrupt = await _run_graph(compiled, query, config)
        all_node_outputs.extend(node_outputs)
        total_steps += steps

        for batch_idx in range(1, len(batches)):
            if interrupt:
                break
            batch = batches[batch_idx]
            continuation_msg = (
                f"Continue processing the remaining attachments. "
                f"This is batch {batch_idx + 1} of {len(batches)}."
            )
            continuation_query = _build_initial_query(
                continuation_msg,
                manifest,
                batch,
                soul_context=None,
                thread_id=thread_id,
                workflow_id=workflow_id,
                workflow_name=manifest.get("name", ""),
                requester_user_id=requester_user_id,
                request=message,
            )
            node_outputs, steps, interrupt = await _run_graph(
                compiled, continuation_query, config,
            )
            all_node_outputs.extend(node_outputs)
            total_steps += steps
    except (RunStoppedError, QuestionStoppedError):
        raise  # recorded as the thread is released
    except Exception:
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="workflow",
            event_type="workflow_error",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        raise
    except asyncio.CancelledError:
        if run_id:
            await held.finish(end_cut_off)
        raise
    else:
        await held.finish(end)
    finally:
        await _cleanup_ephemeral_stores(compiled, config)

    node_outputs = all_node_outputs
    response_text = _extract_final_response(node_outputs)
    result: dict[str, Any] = {
        "thread_id": thread_id,
        "workflow_id": workflow_id,
        "response": _with_note(response_text, answer.note if answer else held.note),
        "node_outputs": node_outputs,
        "steps_executed": total_steps,
    }
    if interrupt:
        result.update(interrupt)
    else:
        await _dispatch_memory_extraction(
            workflow_id, thread_id, node_outputs,
            user_message=message, tool_map=tool_map,
        )
    return result


async def execute_workflow_stream(
    workflow_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> AsyncIterator[str]:
    """Execute a workflow with SSE streaming. The message counts as in ``execute_workflow``."""
    thread_id = thread_id or new_thread_id()

    async def events() -> AsyncIterator[str]:
        async with _typed_turn(thread_id):
            async with aclosing(_execute_workflow_stream(
                workflow_id, message, thread_id, attachments, requester_user_id, app,
            )) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _execute_workflow_stream(
    workflow_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    app: pause_gate.AppAnswer,
) -> AsyncIterator[str]:
    held = thread_lock.current(thread_id)
    attachments = await _ensure_attachments_processed(attachments, workflow_id)
    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    batch_size = resolve_batch_size_from_manifest(manifest)
    batches = batch_attachments(attachments, batch_size)

    answer = await pause_gate.app_answer(
        compiled, config, _build_resume_value(message, attachments), app, requester_user_id,
    )
    if answer is not None:
        logger.info("Auto-resuming interrupted thread %s (stream)", thread_id)
        await run_origin.hand_over_to_app(thread_id)
        query, batches = answer.query, []  # the answer holds every file
        start_event = "workflow_resumed"
    else:
        await run_origin.begin_app_request(thread_id)
        soul_context = await retrieve_soul_context(manifest)
        tool_map = _extract_tool_map_from_manifest(manifest)
        memory_context = await _retrieve_memories_safe(
            workflow_id, message, tool_ids=list(tool_map.keys()),
        )
        first_batch = batches[0] if batches else attachments
        batch_hint = (
            f"\n\n[Processing batch 1 of {len(batches)}]"
            if len(batches) > 1 else ""
        )
        query = _build_initial_query(
            message + batch_hint,
            manifest,
            first_batch,
            soul_context=soul_context,
            thread_id=thread_id,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            requester_user_id=requester_user_id,
            memory_context=memory_context,
        )
        start_event = "workflow_started"

    await activity_manager.log_event(
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        thread_id=thread_id,
        source="chat",
        event_type=start_event,
        started_at=started_at,
    )

    await _keep_documents(attachments, thread_id)
    async with aclosing(_stream_graph(
        compiled,
        query,
        config,
        thread_id,
        workflow_id,
        started_at=started_at,
        requester_user_id=requester_user_id,
        user_message=message,
        tool_map=_extract_tool_map_from_manifest(manifest),
        note=answer.note if answer else held.note,
        last=len(batches) <= 1,
    )) as events:
        async for event in events:
            yield event

    for batch_idx in range(1, len(batches)):
        if held.released:
            break  # the run waits for an answer; another batch would replace the question
        batch = batches[batch_idx]
        continuation_msg = (
            f"Continue processing the remaining attachments. "
            f"This is batch {batch_idx + 1} of {len(batches)}."
        )
        continuation_query = _build_initial_query(
            continuation_msg,
            manifest,
            batch,
            soul_context=None,
            thread_id=thread_id,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            requester_user_id=requester_user_id,
            request=message,
        )
        async with aclosing(_stream_graph(
            compiled,
            continuation_query,
            config,
            thread_id,
            workflow_id,
            started_at=started_at,
            requester_user_id=requester_user_id,
            user_message=continuation_msg,
            tool_map=_extract_tool_map_from_manifest(manifest),
            last=batch_idx == len(batches) - 1,
        )) as events:
            async for event in events:
                yield event


async def stop_thread(thread_id: str) -> Any:
    """``stop.stop_thread``, also ending the run at once when it streams from this process. Returns the ``Outcome``."""
    from app.features.workflow import stop

    outcome = await stop.stop_thread(thread_id)  # first, so a run that is cancelled ends its question
    task = _active_run_tasks.pop(thread_id, None)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        if outcome is not stop.Outcome.FAILED:
            await stop.record_stop(thread_id)
            outcome = stop.Outcome.ENDED
    logger.info("Thread stopped: thread_id=%s outcome=%s", thread_id, outcome.name)
    return outcome


async def terminate_workflow(thread_id: str) -> dict[str, Any]:
    """Stop the run on the given thread, at work or waiting for an answer, which then counts no more."""
    outcome = await stop_thread(thread_id)
    return {
        "terminated": outcome.stopped, "thread_id": thread_id, "message": outcome.message, "outcome": outcome.code,
    }


async def _retrieve_memories_safe(
    workflow_id: str,
    message: str,
    tool_ids: list[str] | None = None,
) -> str:
    """Retrieve cross-run memories, swallowing errors to avoid blocking execution."""
    try:
        return await retrieve_relevant_memories(
            workflow_id=workflow_id,
            org_id="default",
            user_message=message,
            tool_ids=tool_ids or [],
        )
    except Exception as exc:
        logger.warning("Memory retrieval failed (non-fatal): %s", exc)
        return ""


def _extract_tool_map_from_manifest(manifest: dict[str, Any]) -> dict[str, str]:
    """Build a ``{tool_id: tool_name}`` map from all agent node configs in the manifest.

    Skills may be stored as dicts (``{"id": "...", "name": "..."}``) or as
    plain string IDs.  Both forms are accepted.
    """
    tool_map: dict[str, str] = {}
    for node in manifest.get("nodes", []):
        config = node.get("config") or {}
        for skill in config.get("skills", []):
            if isinstance(skill, dict):
                tid = str(skill.get("id", "")).strip()
                name = str(skill.get("name", "")).strip()
            else:
                tid = str(skill).strip()
                name = ""
            if tid:
                tool_map[tid] = name or tid
    return tool_map


async def _get_or_compile(workflow_id: str) -> tuple[Any, dict[str, Any]]:
    from app.features.workflow.workflow_manager import get_manifest

    manifest = await get_manifest(workflow_id)
    manifest_hash = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]

    cached = _compiled_cache.get(workflow_id)
    if cached and cached[2] == manifest_hash:
        return cached[0], cached[1]

    compiled, manifest = await compile_workflow(workflow_id, manifest=manifest)
    _compiled_cache[workflow_id] = (compiled, manifest, manifest_hash)
    return compiled, manifest


def invalidate_compiled_cache(workflow_id: str) -> None:
    _compiled_cache.pop(workflow_id, None)


def _extract_document_ids_from_attachments(
    attachments: list[dict[str, Any]] | None,
) -> list[str]:
    """Collect document_id values from attachment dicts (PDF / DOCX uploads)."""
    if not attachments:
        return []
    ids: list[str] = []
    for att in attachments:
        doc_id = att.get("document_id")
        if doc_id:
            ids.append(str(doc_id))
    return ids


async def _keep_documents(attachments: list[dict[str, Any]] | None, thread_id: str) -> None:
    """Remember the uploaded documents that the graph is about to read, for ``delete_documents``.

    A failure is only logged: the documents-reader forgets them by itself after a while.
    """
    doc_ids = _extract_document_ids_from_attachments(attachments)
    if not doc_ids:
        return
    try:
        kept = await pause_gate.documents_of(thread_id)
        await pause_gate.set_documents(thread_id, list(dict.fromkeys([*kept, *doc_ids])))
    except Exception as exc:
        logger.warning("Documents not remembered: thread=%s error=%s", thread_id, type(exc).__name__)


async def delete_documents(thread_id: str) -> None:
    """Delete the uploaded documents of a run that has ended, however it did. Only for the holder of the thread.

    Nothing happens while the run can go on, for example after an approval: it may read them then.
    """
    doc_ids = await pause_gate.documents_of(thread_id)
    if doc_ids and not await pause_gate.can_go_on(thread_id):
        await cleanup_document_resources(doc_ids, thread_id)
        await pause_gate.set_documents(thread_id, [])


async def _cleanup_ephemeral_stores(
    compiled: Any,
    config: dict[str, Any],
) -> None:
    """Clean up document ingestion stores after a workflow run.

    Thread-scoped stores (those with a ``thread_id``) are kept alive so
    subsequent messages in the same conversation can still query previously
    ingested documents.  Only truly ephemeral stores (no ``thread_id``) are
    deleted along with their embeddings.
    """
    try:
        state = await compiled.aget_state(config)
        if not state or not state.values:
            return
        agent_data = state.values.get("agent_data", {})
        ingestion_data = agent_data.get("__doc_ingestion__")
        if not ingestion_data or not isinstance(ingestion_data, dict):
            return
        store_id = ingestion_data.get("store_id")
        if not store_id:
            return

        thread_id = ingestion_data.get("thread_id")
        if thread_id:
            from app.dal import rag_dal
            await rag_dal.update_store(store_id, {"status": "ready"})
            logger.info(
                "Thread-scoped store %s kept alive for thread %s",
                store_id, thread_id,
            )
            return

        from app.dal import rag_dal, vector_dal

        deleted_embeds = await vector_dal.delete_embeddings_for_store(store_id)
        await rag_dal.delete_store(store_id)
        logger.info(
            "Cleaned up ephemeral store %s: %d embeddings deleted",
            store_id, deleted_embeds,
        )
    except Exception as exc:
        logger.warning("Ephemeral store cleanup failed: %s", exc)


def _build_run_config(
    thread_id: str,
    manifest: dict[str, Any],
    workflow_id: str,
) -> dict[str, Any]:
    """Build the LangGraph run config with per-workflow Phoenix project metadata."""
    state_config = manifest.get("state_config", {})
    project_name = get_workflow_project_name(
        manifest.get("name", ""), workflow_id,
    )

    return {
        "configurable": {"thread_id": thread_id, **pause_gate.STRICT_RESUME},
        "recursion_limit": state_config.get("max_iterations", 25) * 4,
        "metadata": {
            "workflow_id": workflow_id,
            "workflow_name": manifest.get("name", ""),
            "phoenix_project": project_name,
        },
    }


def _build_initial_query(
    message: str,
    manifest: dict[str, Any],
    attachments: list[dict[str, Any]] | None = None,
    soul_context: dict[str, str] | None = None,
    *,
    thread_id: str,
    workflow_id: str,
    workflow_name: str,
    requester_user_id: str | None = None,
    memory_context: str = "",
    request: str | None = None,
) -> dict[str, Any]:
    """The state a run begins with. ``request`` is what the person asked when this goes on with more of the files."""
    state_config = manifest.get("state_config", {})
    human_msg = _build_human_message(message, attachments)
    human_msg.additional_kwargs.update({REQUEST: True} if request is None else written(request, attachments))
    soul_context = soul_context or {}
    query = {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": state_config.get("max_iterations", 20),
        "invocations": Overwrite({}),  # each request counts for itself
        "actions": [],
        "current_turn": 0,
        "thread_id": thread_id,
        "run_id": new_graph_run_id(),
        "workflow_id": workflow_id,
        "agent_id": "",  # an agent's chat may have used this thread before
        "waits_for": None,
        "workflow_name": workflow_name,
        "channel_type": "chat",
        "soul_summary": soul_context.get("soul_summary", ""),
        "memory_context": memory_context,
        "next_nodes": [],
        "requester_user_id": requester_user_id or "",
        "plan": [],
        "step_index": 0,
        "evaluation_status": "",
        "replan_context": "",
        "not_carried_out": [],
        "agent_feedback": Overwrite({}),
    }
    if request is not None:
        del query["agent_feedback"]  # what the agents have found in the first files belongs to this request
    return query


def _build_human_message(
    message: str,
    attachments: list[dict[str, Any]] | None = None,
) -> HumanMessage:
    """Construct a plain or multimodal HumanMessage.

    When attachments are present the ``content`` field becomes a list of
    content blocks (text + image_url) following the OpenAI multimodal format
    that LangChain and LiteLLM both support.

    PDFs with a ``document_id`` are not inlined; instead the agent receives
    instructions to read them iteratively via the ``read_document_pages`` tool.
    """
    if not attachments:
        return HumanMessage(content=message)

    text_parts: list[str] = [message]
    image_blocks: list[dict[str, Any]] = []

    if len(attachments) > 1:
        manifest_lines = [
            f"\n## Attached Files ({len(attachments)} total — you MUST process ALL of them)",
        ]
        for i, att in enumerate(attachments, 1):
            name = att.get("original_name", "file")
            ftype = att.get("file_type", "unknown")
            manifest_lines.append(f"{i}. **{name}** ({ftype})")
        manifest_lines.append(
            "\nIMPORTANT: You MUST extract or analyze information from EVERY "
            "file listed above. Do NOT skip any attachment. Present results "
            "for each file separately in your response."
        )
        text_parts.append("\n".join(manifest_lines))

    for att in attachments:
        file_type = att.get("file_type", "")
        name = att.get("original_name", "file")

        if file_type == "image":
            url = att.get("image_url") or att.get("file_url", "")
            if url:
                image_blocks.append({
                    "type": "image_url",
                    "image_url": {"url": url, "detail": "high"},
                })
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


def _build_resume_value(
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
) -> str | dict[str, Any]:
    """Build the value that answers a pause.

    When attachments are present the resume value becomes a dict so the
    human node can construct a proper multimodal ``HumanMessage``.
    """
    if not attachments:
        return human_input

    msg = _build_human_message(human_input, attachments)
    return {"input": human_input, "content": msg.content, **written(human_input, attachments)}


# ---------------------------------------------------------------------------
# Trigger-based execution
# ---------------------------------------------------------------------------

_TRIGGER_MESSAGE_TEMPLATES: dict[str, str] = {
    "telegram": (
        "New Telegram message received in chat {chat_id} from {from_user}. "
        "Message: {text}"
    ),
    "slack": (
        "New Slack message received in {slack_channel} from user {slack_user_id}. "
        "Message: {text}"
    ),
}


def _build_trigger_message(service: str, payload: dict[str, Any]) -> str:
    """Construct a human-readable initial message from the trigger event payload."""
    template = _TRIGGER_MESSAGE_TEMPLATES.get(service)
    if template is None:
        return f"New {service} event received: {json.dumps(payload)}"
    try:
        return template.format_map({**payload, "from_user": payload.get("from", "unknown")})
    except KeyError:
        return f"New {service} event received: {json.dumps(payload)}"


def _build_trigger_query(
    message: str,
    event_payload: dict[str, Any],
    manifest: dict[str, Any],
    attachments: list[dict[str, Any]] | None = None,
    channel_meta: dict[str, str] | None = None,
    soul_context: dict[str, str] | None = None,
    *,
    thread_id: str,
    workflow_id: str,
    workflow_name: str,
    requester_user_id: str | None = None,
    memory_context: str = "",
    run_id: str | None = None,
) -> dict[str, Any]:
    state_config = manifest.get("state_config", {})
    human_msg = _build_human_message(message, attachments)
    human_msg.additional_kwargs[REQUEST] = True
    if "text" in event_payload:  # what the person wrote: ``message`` has a line of the app around it
        text = event_payload["text"] or ""
        human_msg.additional_kwargs.update({WRITTEN: text} | written(text, attachments))
    soul_context = soul_context or {}

    trigger_context: dict[str, Any] = {**event_payload}
    if channel_meta:
        trigger_context.update(channel_meta)

    return {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": state_config.get("max_iterations", 20),
        "invocations": Overwrite({}),  # each request counts for itself
        "actions": [],
        "current_turn": 0,
        "thread_id": thread_id,
        "run_id": run_id or new_graph_run_id(),
        "workflow_id": workflow_id,
        "agent_id": "",
        "waits_for": None,
        "workflow_name": workflow_name,
        "channel_id": (channel_meta or {}).get("_channel_id", ""),
        "channel_type": (channel_meta or {}).get("_channel_type", "trigger"),
        "soul_summary": soul_context.get("soul_summary", ""),
        "memory_context": memory_context,
        "next_nodes": [],
        "trigger_context": trigger_context,
        "requester_user_id": requester_user_id or "",
        "plan": [],
        "step_index": 0,
        "evaluation_status": "",
        "replan_context": "",
        "not_carried_out": [],
        "agent_feedback": Overwrite({}),
    }


async def execute_from_trigger(
    workflow_id: str,
    trigger_service: str,
    event_payload: dict[str, Any],
    *,
    channel_meta: dict[str, str] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    thread_id: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Execute a workflow triggered by an external event.

    ``channel_meta`` supplies trigger channel metadata (``_channel_id``,
    ``_channel_type``) so that human nodes with
    ``notification_channel="trigger"`` can route interrupts back to the
    originating channel.

    ``requester_user_id`` optionally identifies the user the run acts for
    (approvals and memory). ``run_id`` is a ``new_graph_run_id``, for a caller
    that must recognise the run later. ``agent_response`` in the result is for
    the channel: ``response`` can be a note of the app.
    """
    compiled, manifest = await _get_or_compile(workflow_id)
    thread_id = thread_id or new_trigger_thread_id()
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    message = _build_trigger_message(trigger_service, event_payload)
    soul_context = await retrieve_soul_context(manifest)
    tool_map = _extract_tool_map_from_manifest(manifest)
    memory_context = await _retrieve_memories_safe(
        workflow_id, message, tool_ids=list(tool_map.keys()),
    )
    query = _build_trigger_query(
        message,
        event_payload,
        manifest,
        attachments,
        channel_meta=channel_meta,
        soul_context=soul_context,
        thread_id=thread_id,
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        requester_user_id=requester_user_id,
        memory_context=memory_context,
        run_id=run_id,
    )
    async with _hold(thread_id):
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="trigger",
            event_type="trigger_started",
            started_at=started_at,
        )
        await _keep_documents(attachments, thread_id)
        try:
            node_outputs, steps, interrupt = await _run_graph(compiled, query, config)
        except RunStoppedError:
            raise  # recorded as the thread is released
        except (Exception, asyncio.CancelledError):  # a cancelled run must not stay "running"
            await activity_manager.log_event(
                workflow_id=workflow_id,
                workflow_name=manifest.get("name", ""),
                thread_id=thread_id,
                source="trigger",
                event_type="workflow_error",
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            raise
        finally:
            await _cleanup_ephemeral_stores(compiled, config)

        response_text = _extract_final_response(node_outputs)
        logger.info(
            "Trigger execution complete: service=%s, workflow=%s, thread=%s, steps=%d",
            trigger_service, workflow_id, thread_id, steps,
        )
        result: dict[str, Any] = {
            "thread_id": thread_id,
            "workflow_id": workflow_id,
            "response": response_text,
            "agent_response": extract_agent_response(node_outputs),
            "node_outputs": node_outputs,
            "steps_executed": steps,
        }
        if interrupt:
            result.update(interrupt)
            result["workflow_name"] = manifest.get("name", "")
            await thread_lock.current(thread_id).finish(lambda: _dispatch_approval(
                interrupt,
                thread_id,
                workflow_id,
                requested_by=requester_user_id,
                workflow_name=manifest.get("name", ""),
                user_message=message,
                user_attachments=attachments,
            ))
            await activity_manager.log_event(
                workflow_id=workflow_id,
                workflow_name=manifest.get("name", ""),
                thread_id=thread_id,
                source="trigger",
                event_type="workflow_interrupted",
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
        else:
            await activity_manager.log_event(
                workflow_id=workflow_id,
                workflow_name=manifest.get("name", ""),
                thread_id=thread_id,
                source="trigger",
                **_end_of(node_outputs),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            await _dispatch_memory_extraction(
                workflow_id, thread_id, node_outputs,
                user_message=message, tool_map=tool_map,
            )
        return result


async def resume_workflow(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    *,
    channel_question: dict[str, Any] | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> dict[str, Any]:
    """Answer the question a workflow waits with. ``NoQuestionError`` when it asked nothing.

    ``app`` says which question was shown (see ``pause_gate.app_answer``).
    ``channel_question`` is the record of the question that the sender answers in a channel (see
    ``interrupt_notify.answer_to``). ``agent_response`` is as in ``execute_from_trigger``.
    """
    async with _typed_turn(thread_id):
        return await _resume_workflow(
            workflow_id, thread_id, human_input, attachments, requester_user_id, channel_question, app,
        )


async def _resume_workflow(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    channel_question: dict[str, Any] | None,
    app: pause_gate.AppAnswer,
) -> dict[str, Any]:
    from app.features.workflow.interrupt_notify import answer_to

    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    resume_value = _build_resume_value(human_input, attachments)
    if channel_question:
        choose = answer_to(channel_question, human_input)
        answer = await pause_gate.typed_resume(compiled, config, resume_value, choose)
    else:
        answer = await pause_gate.app_resume(compiled, config, resume_value, app, requester_user_id)
        await run_origin.hand_over_to_app(thread_id)
    await activity_manager.log_event(
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        thread_id=thread_id,
        source="chat",
        event_type="workflow_resumed",
        started_at=started_at,
    )
    await _keep_documents(attachments, thread_id)
    try:
        node_outputs, steps, interrupt = await _run_graph(compiled, answer.query, config)
    except (RunStoppedError, QuestionStoppedError):
        raise  # recorded as the thread is released
    except (Exception, asyncio.CancelledError):  # a cancelled run must not stay "running"
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="chat",
            event_type="workflow_error",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        raise
    finally:
        await _cleanup_ephemeral_stores(compiled, config)

    response_text = _extract_final_response(node_outputs)
    result: dict[str, Any] = {
        "thread_id": thread_id,
        "workflow_id": workflow_id,
        "response": _with_note(response_text, answer.note),
        "agent_response": _with_note(extract_agent_response(node_outputs) or NOTHING_TO_SHOW, answer.note),
        "node_outputs": node_outputs,
        "steps_executed": steps,
    }
    if interrupt:
        result.update(interrupt)
        result["workflow_name"] = manifest.get("name", "")
        await thread_lock.current(thread_id).finish(lambda: _dispatch_approval(
            interrupt,
            thread_id,
            workflow_id,
            requested_by=requester_user_id,
            workflow_name=manifest.get("name", ""),
            user_message=human_input,
            user_attachments=attachments,
        ))
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="chat",
            event_type="workflow_interrupted",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
    else:
        await activity_manager.log_event(
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            thread_id=thread_id,
            source="chat",
            **_end_of(node_outputs),
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        await _dispatch_memory_extraction(
            workflow_id, thread_id, node_outputs,
            user_message=human_input, tool_map=_extract_tool_map_from_manifest(manifest),
        )
    return result


async def resume_workflow_stream(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> AsyncIterator[str]:
    """``resume_workflow`` with SSE streaming."""

    async def events() -> AsyncIterator[str]:
        async with _typed_turn(thread_id):
            async with aclosing(_resume_workflow_stream(
                workflow_id, thread_id, human_input, attachments, requester_user_id, app,
            )) as run:
                async for event in run:
                    yield event

    async with aclosing(_refusals_as_events(events())) as stream:
        async for event in stream:
            yield event


async def _resume_workflow_stream(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    app: pause_gate.AppAnswer,
) -> AsyncIterator[str]:
    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    resume_value = _build_resume_value(human_input, attachments)
    answer = await pause_gate.app_resume(compiled, config, resume_value, app, requester_user_id)
    await run_origin.hand_over_to_app(thread_id)
    await activity_manager.log_event(
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        thread_id=thread_id,
        source="chat",
        event_type="workflow_resumed",
        started_at=started_at,
    )
    await _keep_documents(attachments, thread_id)
    async with aclosing(_stream_graph(
        compiled,
        answer.query,
        config,
        thread_id,
        workflow_id,
        started_at=started_at,
        requester_user_id=requester_user_id,
        user_message=human_input,
        tool_map=_extract_tool_map_from_manifest(manifest),
        note=answer.note,
    )) as events:
        async for event in events:
            yield event


# ---------------------------------------------------------------------------
# Internal graph helpers
# ---------------------------------------------------------------------------


_KEEPALIVE_SENTINEL = object()
_HEARTBEAT_INTERVAL_S = 15


async def _iter_with_heartbeat(
    aiterable: Any, interval: float = _HEARTBEAT_INTERVAL_S,
) -> AsyncIterator[Any]:
    """Wrap an async iterable, yielding ``_KEEPALIVE_SENTINEL`` during idle gaps.

    Prevents SSE connections from timing out when a graph node (e.g. deep-agent
    ``ainvoke``) blocks for minutes without producing ``astream`` updates.
    """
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
                yield _KEEPALIVE_SENTINEL
    finally:
        # Without this the graph would go on with its step after the reader left.
        if fut and not fut.done():
            fut.cancel()
            await asyncio.wait({fut})
        await aiter.aclose()


async def _stream_graph(
    compiled: Any,
    query: Any,
    config: dict[str, Any],
    thread_id: str,
    workflow_id: str,
    *,
    started_at: datetime,
    requester_user_id: str | None = None,
    user_message: str = "",
    tool_map: dict[str, str] | None = None,
    note: str = "",
    last: bool = True,
) -> AsyncIterator[str]:
    """Shared SSE streaming loop used by both execute and resume paths.

    ``note`` is told to the sender first and again with the response. The thread
    is released before the event that ends the run; ``last`` is False while
    another batch of files follows. A step is tried again as in ``_run_graph``.
    """
    from app.features.workflow import stop

    phoenix_project = config.get("metadata", {}).get("phoenix_project", "")
    yield _sse_event({"type": "thread_id", "thread_id": thread_id})
    if note:
        yield _sse_event({"type": "chunk", "node": "__system__", "content": note})

    held = thread_lock.current(thread_id)
    _active_run_tasks[thread_id] = task = asyncio.current_task()
    node_outputs: list[dict[str, Any]] = []
    all_generated_files: list[dict[str, Any]] = []
    trace_id: str | None = None
    eval_dispatched = False
    wf_meta_id = str(config.get("metadata", {}).get("workflow_id", workflow_id))
    wf_meta_name = str(config.get("metadata", {}).get("workflow_name", ""))

    def cut_off() -> str:
        logger.warning("Graph hit its step limit: thread=%s", thread_id)
        node_outputs.append(_CUT_OFF)
        return _sse_event({"type": "chunk", "node": _CUT_OFF["node"], "content": _CUT_OFF["response"]})

    async def finish() -> AsyncIterator[str]:
        """Ask, or give the response: the end of a run that did not fail."""
        nonlocal eval_dispatched
        interrupt = await held.finish(lambda: _ask(
            compiled, config, thread_id, workflow_id,
            requested_by=requester_user_id, workflow_name=wf_meta_name, user_message=user_message,
        ))
        if interrupt:
            await activity_manager.log_event(
                workflow_id=wf_meta_id,
                workflow_name=wf_meta_name,
                thread_id=thread_id,
                source="workflow",
                event_type="workflow_interrupted",
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            await held.release()
            yield _sse_event({
                "type": "interrupt",
                "thread_id": thread_id,
                "workflow_id": workflow_id,
                **interrupt,
            })
        else:
            node_outputs.extend(await _left_open(compiled, config, node_outputs))
            final_response = _extract_final_response(node_outputs)
            path_taken = [n["node"] for n in node_outputs if n.get("node")]
            await activity_manager.log_event(
                workflow_id=wf_meta_id,
                workflow_name=wf_meta_name,
                thread_id=thread_id,
                source="workflow",
                **_end_of(node_outputs),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            done_event: dict[str, Any] = {
                "type": "done",
                "response": _with_note(final_response, note),
                "trace_id": trace_id,
                "path_taken": path_taken,
            }
            if all_generated_files:
                done_event["attachments"] = all_generated_files
            if last:
                await held.release()
            yield _sse_event(done_event)
            flush_traces()
            await _dispatch_evaluation(
                thread_id, workflow_id, trace_id, node_outputs,
                user_message=user_message,
                final_response=final_response,
                workflow_name=wf_meta_name,
                phoenix_project=phoenix_project,
            )
            await _dispatch_memory_extraction(
                workflow_id, thread_id, node_outputs,
                user_message=user_message, tool_map=tool_map,
            )
            eval_dispatched = True

    try:
        with project_scope(phoenix_project):
            trace_id = _get_current_trace_id()
            try:
                async for chunk in _iter_with_heartbeat(
                    held.steps(compiled.astream(query, config=config, stream_mode="updates")),
                ):
                    if chunk is _KEEPALIVE_SENTINEL:
                        yield ": keepalive\n\n"
                        continue
                    for node_name, node_data in chunk.items():
                        ai_content = None
                        if isinstance(node_data, dict) and "messages" in node_data:
                            msgs = node_data["messages"]

                            final_ai_idx = None
                            for i in range(len(msgs) - 1, -1, -1):
                                if isinstance(msgs[i], AIMessage) and getattr(msgs[i], "content", None):
                                    if not bool(getattr(msgs[i], "tool_calls", None)):
                                        final_ai_idx = i
                                        raw_content = extract_text_content(msgs[i].content)
                                        raw_content = raw_content.strip().strip("\u200b").strip() or None
                                        ai_content = raw_content
                                    break

                            for i, msg in enumerate(msgs):
                                if not isinstance(msg, AIMessage):
                                    continue
                                if i == final_ai_idx:
                                    continue
                                msg_content = getattr(msg, "content", None)
                                has_tools = bool(getattr(msg, "tool_calls", None))
                                if msg_content:
                                    thinking_text = extract_text_content(msg_content)
                                    if thinking_text:
                                        yield _sse_event({"type": "thinking", "node": node_name, "content": thinking_text})
                                if has_tools:
                                    for tc in msg.tool_calls:
                                        tc_name = tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")
                                        if tc_name:
                                            yield _sse_event({"type": "tool_call", "node": node_name, "name": tc_name})

                        node_files = (
                            node_data.get("generated_files", [])
                            if isinstance(node_data, dict) else []
                        )
                        all_generated_files.extend(node_files)
                        node_outputs.append({"node": node_name, **({"response": ai_content} if ai_content else {})})
                        await activity_manager.log_event(
                            workflow_id=wf_meta_id,
                            workflow_name=wf_meta_name,
                            thread_id=thread_id,
                            source="workflow",
                            event_type="stream_chunk",
                            node_name=node_name,
                            node_type="stream",
                        )
                        yield _sse_event({
                            "type": "chunk",
                            "node": node_name,
                            **({"content": ai_content} if ai_content else {}),
                        })
            except GraphRecursionError:
                yield cut_off()
            except Exception as exc:
                if not _is_expected_interrupt_error(exc):
                    raise
                logger.info("Graph emitted interrupt during streaming for thread %s", thread_id)

        async for event in finish():
            yield event
    except asyncio.CancelledError:
        await activity_manager.log_event(
            workflow_id=wf_meta_id,
            workflow_name=wf_meta_name,
            thread_id=thread_id,
            source="workflow",
            event_type="workflow_terminated",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        yield _sse_event({"type": "terminated", "thread_id": thread_id})
        raise
    except RunStoppedError:
        await held.release()  # which records it
        yield _sse_event({"type": "terminated", "thread_id": thread_id})
    except UnknownInterruptError:
        raise ApprovalOutOfDateError() from None
    except (ApprovalOutOfDateError, ConversationRefusedError):
        raise
    except Exception as exc:
        action_note, may_repeat = await stop.end_failed_step(thread_id)
        if may_repeat and _has_checkpointer(compiled):
            logger.warning(
                "Stream error for thread %s, attempting auto-resume from checkpoint: %s",
                thread_id, exc,
            )
            try:
                async for chunk in _iter_with_heartbeat(
                    held.steps(compiled.astream(None, config=config, stream_mode="updates")),
                ):
                    if chunk is _KEEPALIVE_SENTINEL:
                        yield ": keepalive\n\n"
                        continue
                    for rn, rd in chunk.items():
                        ai_content = None
                        if isinstance(rd, dict) and "messages" in rd:
                            for m in reversed(rd["messages"]):
                                if isinstance(m, AIMessage) and getattr(m, "content", None):
                                    raw = extract_text_content(m.content)
                                    raw = raw.strip().strip("\u200b").strip() or None
                                    ai_content = raw
                                    break
                        node_outputs.append({"node": rn, **({"response": ai_content} if ai_content else {})})
                        yield _sse_event({
                            "type": "chunk",
                            "node": rn,
                            **({"content": ai_content} if ai_content else {}),
                        })
                logger.info("Auto-resume streaming succeeded for thread %s", thread_id)
                async for event in finish():
                    yield event
            except GraphRecursionError:
                yield cut_off()
                async for event in finish():
                    yield event
            except RunStoppedError:
                await held.release()
                yield _sse_event({"type": "terminated", "thread_id": thread_id})
            except Exception as resume_exc:
                logger.error(
                    "Auto-resume streaming also failed for thread %s: %s (original: %s)",
                    thread_id, type(resume_exc).__name__, type(exc).__name__,
                )
                await activity_manager.log_event(
                    workflow_id=wf_meta_id,
                    workflow_name=wf_meta_name,
                    thread_id=thread_id,
                    source="workflow",
                    event_type="workflow_error",
                    started_at=started_at,
                    finished_at=datetime.now(UTC),
                )
                if last:
                    await held.release()
                yield _sse_event({"type": "done", "response": f"Workflow error: {text_for_people(exc)}"})
        else:
            logger.error("Unhandled error in _stream_graph: %s", type(exc).__name__)
            await activity_manager.log_event(
                workflow_id=wf_meta_id,
                workflow_name=wf_meta_name,
                thread_id=thread_id,
                source="workflow",
                event_type="workflow_error",
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            if last or not may_repeat:
                await held.release()
            said = _with_note(f"Workflow error: {text_for_people(exc)}", action_note)
            yield _sse_event({"type": "done", "response": said})
    finally:
        if _active_run_tasks.get(thread_id) is task:  # or the next run has begun
            del _active_run_tasks[thread_id]
        try:
            await _cleanup_ephemeral_stores(compiled, config)
        except Exception as cleanup_exc:
            logger.warning(
                "Ephemeral store cleanup failed for thread %s: %s",
                thread_id, cleanup_exc,
            )
        if node_outputs and not eval_dispatched:
            try:
                final = _extract_final_response(node_outputs)
                flush_traces()
                await asyncio.shield(_dispatch_evaluation(
                    thread_id, workflow_id, trace_id, node_outputs,
                    user_message=user_message,
                    final_response=final,
                    workflow_name=wf_meta_name,
                    phoenix_project=phoenix_project,
                ))
            except (asyncio.CancelledError, Exception) as exc:
                logger.warning(
                    "Post-cancellation evaluation dispatch failed for thread %s: %s",
                    thread_id, exc,
                )


def _for_channel(messages: list[Any], response: Any) -> dict[str, str]:
    """The "agent_response" of a node whose last message is not an agent's, as ``extract_agent_response`` reads it."""
    said = reply_in(messages)
    return {} if said == plain(response) else {"agent_response": said}


def _node_output(node_name: str, node_data: Any) -> dict[str, Any]:
    output: dict[str, Any] = {"node": node_name}
    if isinstance(node_data, dict):
        for msg in reversed(node_data.get("messages") or []):
            if isinstance(msg, AIMessage) and getattr(msg, "content", None):
                output["response"] = msg.content
                output.update(_for_channel(node_data["messages"], msg.content))
                break
        if node_files := node_data.get("generated_files"):
            output["generated_files"] = node_files
    return output


# The last output of a run that the graph has cut off at its step limit.
_CUT_OFF = {
    "node": "__system__",
    "response": (
        "The workflow reached its maximum complexity limit. "
        "Partial results from completed agents are included above."
    ),
    "agent_response": AT_LIMIT,
}


async def _left_open(compiled: Any, config: dict[str, Any], node_outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last output of a run that is over with open steps in its plan: which. Nothing when there are none."""
    if not _has_checkpointer(compiled):
        return []
    try:
        state = await compiled.aget_state(config)
    except Exception as exc:
        logger.error("Open steps not read: error=%s", type(exc).__name__)
        return []
    tasks = list(state.values.get("not_carried_out") or [])
    if _CUT_OFF in node_outputs:
        tasks += open_tasks(state.values, state.next)
    return [{"not_carried_out": tasks}] if tasks else []


def _end_of(node_outputs: list[dict[str, Any]]) -> dict[str, str]:
    """What to record for a run that ended and asks nothing: one that was cut off has not finished."""
    if _CUT_OFF in node_outputs:
        return {"event_type": "workflow_error", "reason": STEP_LIMIT}
    return {"event_type": "workflow_completed"}


async def _run_graph(
    compiled: Any,
    query: Any,
    config: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, dict[str, Any] | None]:
    """Run the graph to completion and return (node_outputs, steps, interrupt_data).

    When the graph has an active checkpointer and a transient error occurs,
    one auto-resume attempt is made from the last checkpoint before giving up,
    but not when the failed step may have done an approved action.
    """
    from app.features.workflow import stop

    phoenix_project = config.get("metadata", {}).get("phoenix_project", "")
    held = thread_lock.current(config["configurable"]["thread_id"])
    node_outputs: list[dict[str, Any]] = []
    steps = 0
    try:
        with project_scope(phoenix_project):
            async with aclosing(held.steps(
                compiled.astream(query, config=config, stream_mode="updates"),
            )) as chunks:
                async for chunk in chunks:
                    for node_name, node_data in chunk.items():
                        steps += 1
                        node_outputs.append(_node_output(node_name, node_data))
    except GraphRecursionError:
        logger.warning(
            "Graph hit recursion limit after %d steps – returning partial outputs",
            steps,
        )
        node_outputs.append(_CUT_OFF)
    except UnknownInterruptError:
        raise ApprovalOutOfDateError() from None
    except (ApprovalOutOfDateError, ConversationRefusedError, RunStoppedError):
        raise
    except Exception as e:
        if _is_expected_interrupt_error(e):
            logger.info("Graph emitted interrupt while executing")
            interrupt = await _check_interrupt(compiled, config)
            return node_outputs, steps, interrupt

        note, may_repeat = await stop.end_failed_step(held.thread_id)
        if may_repeat and _has_checkpointer(compiled):
            logger.warning(
                "Graph execution error after %d steps, attempting auto-resume from checkpoint: %s",
                steps, type(e).__name__,
            )
            try:
                resumed_outputs, resumed_steps = await _auto_resume_from_checkpoint(
                    compiled, config, phoenix_project,
                )
                node_outputs.extend(resumed_outputs)
                steps += resumed_steps
            except RunStoppedError:
                raise
            except GraphRecursionError:
                node_outputs.append(_CUT_OFF)
            except Exception as resume_exc:
                logger.error(
                    "Auto-resume also failed: %s (original error: %s)",
                    type(resume_exc).__name__, type(e).__name__,
                )
                raise WorkflowExecutionError(text_for_people(e)) from resume_exc
        else:
            logger.error("Graph execution error: %s", type(e).__name__)
            raise WorkflowExecutionError(_with_note(text_for_people(e), note))

    interrupt = await _check_interrupt(compiled, config)
    if not interrupt:
        node_outputs.extend(await _left_open(compiled, config, node_outputs))
    return node_outputs, steps, interrupt


def _has_checkpointer(compiled: Any) -> bool:
    """Return True if the compiled graph has an active checkpointer."""
    return getattr(compiled, "checkpointer", None) is not None


async def _auto_resume_from_checkpoint(
    compiled: Any,
    config: dict[str, Any],
    phoenix_project: str,
) -> tuple[list[dict[str, Any]], int]:
    """Resume a graph from the last checkpoint after a transient failure.

    Returns (node_outputs, steps) from the resumed execution.
    """
    held = thread_lock.current(config["configurable"]["thread_id"])
    node_outputs: list[dict[str, Any]] = []
    steps = 0
    with project_scope(phoenix_project):
        async with aclosing(held.steps(
            compiled.astream(None, config=config, stream_mode="updates"),
        )) as chunks:
            async for chunk in chunks:
                for node_name, node_data in chunk.items():
                    steps += 1
                    node_outputs.append(_node_output(node_name, node_data))
    logger.info("Auto-resume completed successfully after %d additional steps", steps)
    return node_outputs, steps


PARTLY_DONE_WARNING = (
    "This action was interrupted and may already be partly done. Please check before approving."
)


def note_of(question: dict[str, Any]) -> str:
    """What must be read before an answer to a question that is asked again. Empty for most."""
    if question.get("may_be_partly_done"):
        return PARTLY_DONE_WARNING
    return AgentNotLoadedError().message if question.get("agent_not_loaded") else ""


_PAUSE_KEYS = (
    "slack_channel_id", "slack_bot_id", "operational_role_id",
    "tool_name", "tool_args", "slack_tool_args", "hidden_args", "tool_call_id", "args_digest", "error_category",
    "agent_name", "tool_display_name", "approval_metadata",
)


def describe_pause(pause_id: str, value: Any) -> dict[str, Any]:
    """A pause as the app, the approval and the caller of the run read it."""
    if not isinstance(value, dict):
        return {
            "interrupted": True,
            "interrupt_id": pause_id,
            "interrupt_prompt": str(value),
            "interrupt_node": "",
        }
    result = {
        "interrupted": True,
        "interrupt_id": pause_id,
        "interrupt_prompt": value.get("prompt", ""),
        "interrupt_node": value.get("node", ""),
        "interrupt_type": value.get("type", "input"),
    }
    if "content" in value:
        result["interrupt_content"] = value["content"]
    result["notification_channel"] = pause_gate.channel_of(value)
    result.update({key: value[key] for key in _PAUSE_KEYS if value.get(key)})
    return result


async def _check_interrupt(compiled: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    """The question the graph waits with after streaming. None when it certainly asks nothing.

    Raises ``QuestionUnknownError`` when its state cannot be read: a run that may
    wait for an answer must not be taken for finished.
    """
    if not _has_checkpointer(compiled):
        logger.error(
            "Interrupt check failed: no checkpointer. Human nodes (Approver, Clarifier) "
            "require CHECKPOINT_DB_URI to be set so the workflow can pause and resume. "
            "Set CHECKPOINT_DB_URI to a Postgres connection string in your environment."
        )
        return None
    try:
        state = await compiled.aget_state(config)
    except Exception as exc:
        logger.error("Failed to check interrupt state: error=%s", type(exc).__name__)
        raise QuestionUnknownError() from exc
    for task in state.tasks:
        if task.interrupts:
            return describe_pause(task.interrupts[0].id, task.interrupts[0].value)
    return None  # finished, or stopped, for example at its step limit, and asks nothing


async def _ask(
    compiled: Any, config: dict[str, Any], thread_id: str, workflow_id: str,
    *, requested_by: str | None, workflow_name: str, user_message: str, target_type: str = "workflow",
) -> dict[str, Any] | None:
    """The question a run ended with, with its approval stored. None when it asks nothing.

    ``resume_run_id`` is the run on whose stream it goes on after the answer.
    """
    interrupt = await _check_interrupt(compiled, config)
    if not interrupt:
        return None
    approval = await _dispatch_approval(
        interrupt, thread_id, workflow_id,
        requested_by=requested_by, workflow_name=workflow_name, user_message=user_message,
        target_type=target_type,
    )
    return _as_asked(interrupt, approval)


def _as_asked(interrupt: dict[str, Any], approval: dict[str, Any] | None) -> dict[str, Any]:
    """The question as the app gets it in an event, with what only its ``approval`` knows."""
    from app.features.approvals import approval_resume

    if not approval:
        return interrupt
    event = {**interrupt, "resume_run_id": approval_resume.run_id_of(approval)}
    if note := (approval.get("metadata") or {}).get("note"):
        event["approval_metadata"] = {**(interrupt.get("approval_metadata") or {}), "note": note}
    return event


async def _question_left(
    compiled: Any, config: dict[str, Any], thread_id: str,
) -> dict[str, Any] | None:
    """The question a run that was cut off had already asked, with its approval stored.

    Never raises: the run must still end as cancelled. ``_ensure_reviewer_asked``
    is tried again when the thread is next used.
    """
    try:
        await _ensure_reviewer_asked(thread_id)
        interrupt = await _check_interrupt(compiled, config)
        pause = await pause_gate.find_waiting_pause(thread_id, interrupt) if interrupt else None
        if not pause or pause.answered:
            return None
        rows = await approval_dal.list_on_thread(thread_id) if pause_gate.needs_reviewer(pause) else []
    except Exception as exc:
        logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        return None
    approval = next(
        (r for r in rows if r["status"] == "pending" and pause_gate.shows(r.get("interrupt_data") or {}, pause)), None,
    )
    return _as_asked(interrupt, approval)


async def _dispatch_approval(
    interrupt: dict[str, Any],
    thread_id: str,
    workflow_id: str,
    *,
    requested_by: str | None,
    workflow_name: str,
    user_message: str,
    user_attachments: list[dict[str, Any]] | None = None,
    target_type: str = "workflow",
) -> dict[str, Any] | None:
    """Record a pause that needs an approval, then ask in Slack if the node says so.

    ``workflow_id`` is the id of the ``target_type``, "workflow" or "agent".

    The approval always waits in the app, so a Slack message that cannot be
    sent loses nothing. Questions for the sender ("chat") are not approvals.
    With ``may_be_partly_done`` or ``agent_not_loaded`` in ``interrupt`` both
    begin with a text that says so, which is ``note`` in the metadata too.
    ``RunStoppedError`` when the user stopped the run.
    """
    from app.features.agents import waiting_steps
    from app.features.approvals import approval_manager
    from app.features.approvals.approval_formatter import (
        TOOL_FAILURE,
        format_failure_metadata,
        format_guard_description,
        slack_content,
    )
    from app.features.channels.slack_approval import (
        fits_in_section,
        send_approval_message,
        slack_prompt,
        why_not_approved,
    )

    channel = pause_gate.channel_of(interrupt)
    if channel not in pause_gate.REVIEWER_CHANNELS:
        return None
    if not interrupt.get("interrupt_id"):
        # The run stopped early without asking anything: there is nothing to approve.
        logger.warning("No approval for a run that asks nothing: thread=%s", thread_id)
        return None
    if await was_thread_stopped(thread_id):
        raise RunStoppedError()  # nobody is asked; the question ends as the thread is released

    node_name = interrupt.get("interrupt_node", "")
    if not requested_by:
        logger.warning(
            "Creating approval without requester: workflow=%s thread=%s node=%s",
            workflow_id, thread_id, node_name,
        )

    metadata = {**(interrupt.get("approval_metadata") or {}), "target_type": target_type}
    if interrupt.get("interrupt_type") == TOOL_FAILURE:
        metadata |= format_failure_metadata(interrupt)
    if note := note_of(interrupt):
        metadata["note"] = note

    # What the reviewer decides on. Whatever Slack has no room for must be in the app.
    prompt = interrupt.get("interrupt_prompt", "")
    content = interrupt.get("interrupt_content")
    description = content or prompt
    if content and not fits_in_section(slack_prompt(interrupt, metadata)):
        description = f"{prompt}\n\n{content}"
    if interrupt.get("interrupt_type") == "guard" and interrupt.get("tool_name"):
        description = format_guard_description(interrupt["tool_name"], interrupt.get("tool_args") or {})
    if note:
        description = f"{note}\n\n{description}"

    if user_message or user_attachments:
        metadata["original_input"] = {
            "query": user_message,
            "attachments": user_attachments or [],
        }

    try:
        if target_type == "agent":
            metadata |= await waiting_steps.marks(thread_id)
        approval = await approval_manager.create_approval(
            workflow_id=workflow_id,
            workflow_name=workflow_name or node_name,
            thread_id=thread_id,
            node_name=node_name,
            title=f"{workflow_name} requires approval" if workflow_name else "Approval Required",
            description=description,
            operational_role_id=interrupt.get("operational_role_id"),
            requested_by=requested_by,
            interrupt_data=interrupt,
            metadata=metadata,
        )
    except Exception as exc:
        logger.error(
            "Approval not created: workflow=%s thread=%s error=%s",
            workflow_id, thread_id, type(exc).__name__,
        )
        return None

    if channel != "slack" or approval.get("reused"):
        return approval
    try:
        refusal = why_not_approved(interrupt, metadata)
        await send_approval_message(
            approval_id=approval["id"],
            slack_bot_id=interrupt.get("slack_bot_id") or "",
            slack_channel_id=interrupt.get("slack_channel_id") or "",
            prompt=slack_prompt(interrupt, metadata),
            content=slack_content(interrupt).text,
            no_approval=refusal.message if refusal else "",
        )
    except Exception as exc:
        logger.error(
            "Slack approval not sent: approval=%s error=%s", approval["id"], type(exc).__name__,
        )
    return approval


async def _is_wanted(target_type: str, target_id: str, thread_id: str) -> bool:
    """Whether an answer could still be used. Nobody is asked when it could not.

    Not when the workflow or agent was deleted or has nothing to run, or the plan
    that waits for the agent has ended.
    """
    from app.features.agents import waiting_steps
    from app.features.approvals import approval_resume

    row = await (agent_dal.get_agent(target_id) if target_type == "agent" else workflow_dal.get_workflow(target_id))
    if not row:
        return False
    if target_type == "agent":
        step = await waiting_steps.step_of(thread_id)
        return step is None or await waiting_steps.is_wanted(step)
    try:
        await _get_or_compile(target_id)
    except Exception as exc:
        return not approval_resume.is_gone(exc)
    return True


# ---------------------------------------------------------------------------
# Queue-based execution (worker publishes events to Redis Streams)
# ---------------------------------------------------------------------------


async def execute_workflow_to_stream(
    run_id: str,
    workflow_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    app: pause_gate.AppAnswer = pause_gate.AppAnswer(),
) -> dict[str, Any]:
    """Execute a workflow and publish events to a Redis Stream.

    Called by the arq worker so the graph runs independently of any HTTP
    connection.  The frontend subscribes to the stream for real-time updates.
    The message counts as in ``execute_workflow``. Stop ends it at any moment.
    """
    thread_id = thread_id or new_thread_id()

    async def run() -> dict[str, Any]:
        async with _typed_turn(thread_id, run_id) as held:
            held.watched = True
            return await _execute_workflow_to_stream(
                run_id, workflow_id, message, thread_id, attachments, requester_user_id, app,
            )

    return await _until_stopped(run_id, thread_id, run())


async def _until_stopped(
    run_id: str, thread_id: str, run: Coroutine[Any, Any, dict[str, Any]],
) -> dict[str, Any]:
    """The result of ``run``, which the user can stop. What it waits for is ended then."""
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import (
        publish_event,
        run_until_stopped,
        set_run_ttl,
        terminal_status,
    )

    try:
        return await run_until_stopped(run_id, run)
    except RunStoppedError:
        await stop.stop_run(run_id)
        status = await terminal_status(run_id)
        if status is None:
            status = "terminated"
            await publish_event(run_id, {"type": "terminated", "thread_id": thread_id})
            await set_run_ttl(run_id)
        return {"status": status, "thread_id": thread_id}


async def _execute_workflow_to_stream(
    run_id: str,
    workflow_id: str,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    app: pause_gate.AppAnswer,
) -> dict[str, Any]:
    from app.features.workflow.run_event_stream import mark_begun, publish_event

    attachments = await _ensure_attachments_processed(
        attachments, workflow_id,
        publish_fn=publish_event, run_id=run_id,
    )

    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})

    answer = await pause_gate.app_answer(
        compiled, config, _build_resume_value(message, attachments), app, requester_user_id,
    )
    if answer is not None:
        logger.info("Auto-resuming interrupted thread %s (stream-to-redis)", thread_id)
        await run_origin.hand_over_to_app(thread_id)
        query = answer.query
        start_event = "workflow_resumed"
    else:
        await run_origin.begin_app_request(thread_id)
        soul_context = await retrieve_soul_context(manifest)
        tool_map = _extract_tool_map_from_manifest(manifest)
        memory_context = await _retrieve_memories_safe(
            workflow_id, message, tool_ids=list(tool_map.keys()),
        )
        query = _build_initial_query(
            message, manifest, attachments,
            soul_context=soul_context,
            thread_id=thread_id,
            workflow_id=workflow_id,
            workflow_name=manifest.get("name", ""),
            requester_user_id=requester_user_id,
            memory_context=memory_context,
        )
        start_event = "workflow_started"

    await activity_manager.log_event(
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        thread_id=thread_id,
        source="chat",
        event_type=start_event,
        started_at=started_at,
    )

    await mark_begun(run_id, thread_id, started_at)
    await _keep_documents(attachments, thread_id)
    return await _run_graph_to_stream(
        run_id, compiled, query, config, thread_id, workflow_id,
        started_at=started_at,
        requester_user_id=requester_user_id,
        user_message=message,
        tool_map=_extract_tool_map_from_manifest(manifest),
        note=answer.note if answer else thread_lock.current(thread_id).note,
    )


async def resume_workflow_to_stream(
    run_id: str,
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    approval_id: str | None = None,
    interrupt_id: str | None = None,
    is_admin: bool = False,
) -> dict[str, Any]:
    """Resume an interrupted workflow and publish events to a Redis Stream.

    With ``approval_id`` the answer is for the pause ``interrupt_id`` only;
    ``ApprovalOutOfDateError`` is raised, and nothing runs, when that has ended.
    Without it the answer was typed, and counts as in ``resume_workflow``;
    ``interrupt_id`` and ``is_admin`` are as in ``pause_gate.AppAnswer`` then.
    """
    turn = _hold(thread_id, run_id) if approval_id else _typed_turn(thread_id, run_id)

    async def run() -> dict[str, Any]:
        async with turn as held:
            held.watched = held.answers = True
            return await _resume_workflow_to_stream(
                run_id, workflow_id, thread_id, human_input, attachments, requester_user_id,
                approval_id, interrupt_id, is_admin,
            )

    return await _until_stopped(run_id, thread_id, run())


async def _resume_workflow_to_stream(
    run_id: str,
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    approval_id: str | None,
    interrupt_id: str | None,
    is_admin: bool,
) -> dict[str, Any]:
    from app.features.approvals import approval_resume
    from app.features.workflow.run_event_stream import mark_begun, publish_event

    try:
        compiled, manifest = await _get_or_compile(workflow_id)
    except Exception as exc:
        if not approval_id or not approval_resume.is_gone(exc):
            raise
        logger.error("Workflow of an approval not loaded: workflow=%s error=%s", workflow_id, type(exc).__name__)
        raise ApprovalOutOfDateError() from None
    config = _build_run_config(thread_id, manifest, workflow_id)
    started_at = datetime.now(UTC)

    resume_value = _build_resume_value(human_input, attachments)
    if approval_id:
        answer = await pause_gate.approval_answer(compiled, config, interrupt_id, resume_value)
    else:
        app = pause_gate.AppAnswer(interrupt_id, is_admin)
        answer = await pause_gate.app_resume(compiled, config, resume_value, app, requester_user_id)
        await run_origin.hand_over_to_app(thread_id)
    await mark_begun(run_id, thread_id, started_at)  # only for its time: an approval knows if it was used
    if approval_id:
        await approval_resume.begin(approval_id, thread_id)

    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})

    await activity_manager.log_event(
        workflow_id=workflow_id,
        workflow_name=manifest.get("name", ""),
        thread_id=thread_id,
        source="chat",
        event_type="workflow_resumed",
        started_at=started_at,
    )

    await _keep_documents(attachments, thread_id)
    try:
        return await _run_graph_to_stream(
            run_id, compiled, answer.query, config, thread_id, workflow_id,
            started_at=started_at,
            requester_user_id=requester_user_id,
            user_message=human_input,
            tool_map=_extract_tool_map_from_manifest(manifest),
            note=answer.note,
        )
    except ApprovalOutOfDateError:
        if approval_id:
            await approval_resume.unmark_started(approval_id)
        raise


async def ask_reviewer_again(approval_id: str, *, agent_not_loaded: bool = False) -> None:
    """Make a new approval when an answered one stopped without reaching the run.

    With ``agent_not_loaded`` the new one says that this was the reason.
    Only a reviewer can continue such a run. Not when the graph has kept the
    first answer: a second could not change it, and anyone may repeat the step.
    """
    try:
        approval = await approval_dal.get_approval(approval_id)
        if approval:
            async with thread_lock.hold(approval["thread_id"]):
                await _ask_again(approval, agent_not_loaded)
    except ThreadBusyError:
        logger.info("Reviewer not asked again, the thread has a new run: approval=%s", approval_id)
    except Exception as exc:
        logger.error("Reviewer not asked again: approval=%s error=%s", approval_id, type(exc).__name__)


async def _ask_again(approval: dict[str, Any], agent_not_loaded: bool = False) -> None:
    from app.features.approvals import approval_resume
    from app.features.workflow import stop

    pause = await pause_gate.find_waiting_pause(approval["thread_id"], approval["interrupt_data"])
    if pause is None or await stop.end_if_stopped(
        approval["thread_id"], approval_resume.run_id_of(approval), answers=True,
    ) or await stop.end_cut_off_action(approval["thread_id"]) or pause.answered:
        return
    target_type = approval_resume.target_of(approval)
    if not await _is_wanted(target_type, approval["workflow_id"], approval["thread_id"]):
        logger.warning("Reviewer not asked, no answer could be used: thread=%s", approval["thread_id"])
        return
    # The new answer counts, so the old one must not be queued again some day.
    await approval_resume.give_up(approval)
    metadata = approval.get("metadata") or {}
    original = metadata.get("original_input") or {}
    asked = {
        **approval["interrupt_data"], "interrupt_id": pause.id,  # old ones have no id
        "agent_not_loaded": agent_not_loaded,
    }
    if approval["status"] == "approved" and "resume_started_at" in metadata:
        asked["may_be_partly_done"] = True
    await _dispatch_approval(
        asked,
        approval["thread_id"], approval["workflow_id"],
        requested_by=approval.get("requested_by"),
        workflow_name=approval.get("workflow_name") or "",
        user_message=original.get("query") or "",
        user_attachments=original.get("attachments"),
        target_type=target_type,
    )


async def repair_question(thread_id: str) -> bool:
    """``_ensure_reviewer_asked`` for a thread without a run, to its end when cancelled. No other errors."""
    try:
        async with thread_lock.hold(thread_id) as held:
            return await held.finish(lambda: _ensure_reviewer_asked(thread_id))
    except (ThreadBusyError, RunLockUnavailableError):
        logger.info("Question not checked, the thread is not free: thread=%s", thread_id)
    except Exception as exc:
        logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)
    return False


def _who_asks(state: dict[str, Any]) -> tuple[str, str | None]:
    """The type and the id of what runs on a thread with this state."""
    if agent_id := state.get("agent_id"):
        return "agent", agent_id
    return "workflow", state.get("workflow_id")


async def _approvals_of(
    paused: pause_gate.ReviewerQuestion, target_id: str, thread_id: str,
) -> list[dict[str, Any]]:
    """Every approval that was made for this question, oldest first."""
    return [
        row for row in await approval_dal.list_for_thread(target_id, thread_id)
        if any(pause_gate.shows(row.get("interrupt_data") or {}, pause) for pause in paused.pauses)
    ]


async def is_nobody_asked(thread_id: str, paused: pause_gate.ReviewerQuestion) -> bool:
    """Whether this question of the thread has no open approval, and an answer could be used.

    Only looks, without taking the thread: a run at work may be about to ask.
    ``repair_question`` finds that out.
    """
    from app.features.approvals import approval_resume

    target_type, target_id = _who_asks(paused.state)
    if not target_id:
        return False
    if any(approval_resume.is_open(row) for row in await _approvals_of(paused, target_id, thread_id)):
        return False
    return await _is_wanted(target_type, target_id, thread_id)


async def _ensure_reviewer_asked(thread_id: str) -> bool:
    """Give a question for a reviewer its approval when a run was cut off before it could.

    Only for the holder of the thread: a run at work may be about to store the
    approval, or to use the answer. Nothing happens while an approval is open.
    Returns True when nobody can be asked, so the question was ended. That of a
    run that the user stopped, or that failed after an approved action, is ended too.
    """
    from app.features.approvals import approval_resume
    from app.features.workflow import stop

    paused = await pause_gate.reviewer_question(thread_id)
    if paused is None or await stop.end_if_stopped(thread_id) or await stop.end_cut_off_action(thread_id):
        return False
    state = paused.state
    target_type, target_id = _who_asks(state)
    if not target_id:
        # An agent's chat from before these had approvals: nobody can be asked any more.
        logger.warning("A question belongs to no known agent, ended: thread=%s", thread_id)
        await pause_gate.end_questions(thread_id)
        return True
    shown = await _approvals_of(paused, target_id, thread_id)
    if any(approval_resume.is_open(row) for row in shown):
        return False
    logger.warning("A question had no open approval, asking the reviewer: thread=%s", thread_id)
    if shown:
        await _ask_again(shown[-1])
        return False
    if not await _is_wanted(target_type, target_id, thread_id):
        logger.warning("Reviewer not asked, no answer could be used: thread=%s", thread_id)
        return False
    question = describe_pause(paused.pauses[0].id, paused.pauses[0].value)
    await _dispatch_approval(
        question, thread_id, target_id,
        requested_by=state.get("requester_user_id") or None,
        workflow_name=state.get("workflow_name") or question.get("agent_name") or "",
        user_message=last_request(state.get("messages") or []),
        target_type=target_type,
    )
    return False


_STARTS = {"workflow_started", "workflow_resumed"}
_ENDS = {"workflow_completed", "workflow_terminated"}
_OPEN_ENDS = {"workflow_error", "workflow_interrupted"}


class RecordsUnreadableError(Exception):
    """The activity log cannot say what happened on a thread. Nothing was changed: try again."""


async def _recorded_since(thread_id: str, since: datetime) -> set[str]:
    """What the thread has on record since the run that began then: other runs, and ends, also its own.

    Compared by ``started_at``, which the app writes: the records of one run share it.
    ``RecordsUnreadableError`` when they cannot be read, which says nothing about what happened.
    """
    try:
        events = await logger_activity_dal.list_activities(
            thread_id=thread_id, event_types=[*_STARTS, *_ENDS, *_OPEN_ENDS], limit=50,
        )
    except Exception as exc:
        logger.error("Records of a thread not read: thread=%s error=%s", thread_id, type(exc).__name__)
        raise RecordsUnreadableError() from exc
    found = set()
    for event in events:
        at = datetime.fromisoformat(event.get("started_at") or event["created_at"])
        if at > since or (at == since and event["event_type"] not in _STARTS):
            found.add(event["event_type"])
    return found


async def went_on(thread_id: str, since: datetime) -> bool:
    """Whether the thread has another run, or is completed or stopped, since the run that began then."""
    return not (_STARTS | _ENDS).isdisjoint(await _recorded_since(thread_id, since))


async def end_of_cut_off_run(thread_id: str, since: datetime | None, stopped: bool = False) -> str | None:
    """What to record now for a run that was cut off, maybe hours ago, and that the user may have ``stopped``.

    None: nothing, because its thread went on or the run has an end on record.
    """
    recorded = await _recorded_since(thread_id, since) if since else set()
    if recorded & (_STARTS | _ENDS):
        return None
    if stopped:
        return "workflow_terminated"
    if recorded:
        return None
    try:
        if await pause_gate.reviewer_question(thread_id):
            return "workflow_interrupted"
    except Exception as exc:
        logger.error("Thread of a cut off run not checked: thread=%s error=%s", thread_id, type(exc).__name__)
    return "workflow_error"


async def record_interrupted_resume(
    run_id: str, workflow_id: str, thread_id: str, message: str, target_type: str = "workflow",
    event_type: str | None = "workflow_error", stopped: bool = False,
) -> None:
    """Record a run or resume that was cut off, as a failed one is recorded.

    ``event_type`` is what the activity log gets; with None only the run's stream is told.
    With ``stopped`` the stream says that the user stopped it, not ``message``.
    """
    from app.features.workflow.run_event_stream import publish_event

    is_agent = target_type == "agent"
    workflow_name = ""
    if event_type and not is_agent:
        try:
            workflow_name = (await workflow_dal.get_workflow(workflow_id) or {}).get("name", "")
        except Exception as exc:
            logger.warning("Workflow name not read: workflow=%s error=%s", workflow_id, type(exc).__name__)
    if event_type:
        await activity_manager.log_event(
            workflow_id=None if is_agent else workflow_id,
            workflow_name=workflow_name,
            thread_id=thread_id,
            source="agent_testing" if is_agent else "workflow",
            event_type=event_type,
            finished_at=datetime.now(UTC),
        )
    if stopped:
        await publish_event(run_id, {"type": "terminated", "thread_id": thread_id})
    else:
        await publish_event(run_id, {"type": "error", "message": message})


async def _run_graph_to_stream(
    run_id: str,
    compiled: Any,
    query: Any,
    config: dict[str, Any],
    thread_id: str,
    workflow_id: str,
    *,
    started_at: datetime,
    requester_user_id: str | None = None,
    user_message: str = "",
    tool_map: dict[str, str] | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Graph loop that publishes events to a Redis Stream instead of yielding SSE.

    ``note`` and the release of the thread are as in ``_stream_graph``. A
    cancelled run tells the app only about a question it had already asked: the
    caller knows whether the user stopped it or the worker will try it again.
    """
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import publish_event, set_run_ttl

    phoenix_project = config.get("metadata", {}).get("phoenix_project", "")
    node_outputs: list[dict[str, Any]] = []
    all_generated_files: list[dict[str, Any]] = []
    trace_id: str | None = None
    held = thread_lock.current(thread_id)
    wf_meta_id = str(config.get("metadata", {}).get("workflow_id", workflow_id))
    wf_meta_name = str(config.get("metadata", {}).get("workflow_name", ""))

    async def tell_question(interrupt: dict[str, Any]) -> dict[str, Any]:
        if await was_stopped(run_id):
            raise RunStoppedError()
        await activity_manager.log_event(
            workflow_id=wf_meta_id,
            workflow_name=wf_meta_name,
            thread_id=thread_id,
            source="workflow",
            event_type="workflow_interrupted",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        await held.release()
        if await was_stopped(run_id):  # then the question has been ended with the release
            raise RunStoppedError()
        await publish_event(run_id, {
            "type": "interrupt",
            "thread_id": thread_id,
            "workflow_id": workflow_id,
            **interrupt,
        })
        return {"status": "interrupted", "thread_id": thread_id, **interrupt}

    if note:
        await publish_event(run_id, {"type": "chunk", "node": "__system__", "content": note})
    try:
        with project_scope(phoenix_project):
            trace_id = _get_current_trace_id()
            try:
                async with aclosing(held.steps(
                    compiled.astream(query, config=config, stream_mode="updates"),
                )) as chunks:
                    async for chunk in chunks:
                        for node_name, node_data in chunk.items():
                            ai_content, for_channel = None, {}
                            if isinstance(node_data, dict) and "messages" in node_data:
                                msgs = node_data["messages"]

                                final_ai_idx = None
                                for i in range(len(msgs) - 1, -1, -1):
                                    if isinstance(msgs[i], AIMessage) and getattr(msgs[i], "content", None):
                                        if not bool(getattr(msgs[i], "tool_calls", None)):
                                            final_ai_idx = i
                                            raw_content = extract_text_content(msgs[i].content)
                                            raw_content = raw_content.strip().strip("\u200b").strip() or None
                                            ai_content = raw_content
                                            for_channel = _for_channel(msgs, raw_content or "")
                                        break

                                for i, msg in enumerate(msgs):
                                    if not isinstance(msg, AIMessage):
                                        continue
                                    if i == final_ai_idx:
                                        continue
                                    msg_content = getattr(msg, "content", None)
                                    has_tools = bool(getattr(msg, "tool_calls", None))
                                    if msg_content:
                                        thinking_text = extract_text_content(msg_content)
                                        if thinking_text:
                                            await publish_event(run_id, {"type": "thinking", "node": node_name, "content": thinking_text})
                                    if has_tools:
                                        for tc in msg.tool_calls:
                                            tc_name = tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")
                                            if tc_name:
                                                await publish_event(run_id, {"type": "tool_call", "node": node_name, "name": tc_name})

                            node_files = (
                                node_data.get("generated_files", [])
                                if isinstance(node_data, dict) else []
                            )
                            all_generated_files.extend(node_files)
                            node_outputs.append({
                                "node": node_name, **({"response": ai_content} if ai_content else {}), **for_channel,
                            })
                            await activity_manager.log_event(
                                workflow_id=wf_meta_id,
                                workflow_name=wf_meta_name,
                                thread_id=thread_id,
                                source="workflow",
                                event_type="stream_chunk",
                                node_name=node_name,
                                node_type="stream",
                            )
                            await publish_event(run_id, {
                                "type": "chunk",
                                "node": node_name,
                                **({"content": ai_content} if ai_content else {}),
                            })
            except GraphRecursionError:
                logger.warning("Graph hit its step limit: thread=%s", thread_id)
                node_outputs.append(_CUT_OFF)
                await publish_event(run_id, {"type": "chunk", "node": _CUT_OFF["node"], "content": _CUT_OFF["response"]})
            except Exception as exc:
                if not _is_expected_interrupt_error(exc):
                    raise
                logger.info("Graph emitted interrupt during queue streaming for thread %s", thread_id)

        interrupt = await held.finish(lambda: _ask(
            compiled, config, thread_id, workflow_id,
            requested_by=requester_user_id, workflow_name=wf_meta_name, user_message=user_message,
        ))
        if interrupt:
            return await tell_question(interrupt)
        else:
            node_outputs.extend(await _left_open(compiled, config, node_outputs))
            final_response = _extract_final_response(node_outputs)
            path_taken = [n["node"] for n in node_outputs if n.get("node")]
            await activity_manager.log_event(
                workflow_id=wf_meta_id,
                workflow_name=wf_meta_name,
                thread_id=thread_id,
                source="workflow",
                **_end_of(node_outputs),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
            done_event: dict[str, Any] = {
                "type": "done",
                "response": _with_note(final_response, note),
                "trace_id": trace_id,
                "path_taken": path_taken,
            }
            if all_generated_files:
                done_event["attachments"] = all_generated_files
            await held.release()
            await publish_event(run_id, done_event)
            flush_traces()
            await _dispatch_evaluation(
                thread_id, workflow_id, trace_id, node_outputs,
                user_message=user_message,
                final_response=final_response,
                workflow_name=wf_meta_name,
                phoenix_project=phoenix_project,
            )
            await _dispatch_memory_extraction(
                workflow_id, thread_id, node_outputs,
                user_message=user_message, tool_map=tool_map,
            )
            return {
                "status": "completed", "thread_id": thread_id, "response": final_response,
                "agent_response": extract_agent_response(node_outputs),
            }

    except asyncio.CancelledError:
        question = await held.finish(lambda: _question_left(compiled, config, thread_id))
        stopped = await was_stopped(run_id)
        if question and not stopped:
            await tell_question(question)
        elif stopped:
            await stop.record_stop(
                thread_id, workflow_id=wf_meta_id, workflow_name=wf_meta_name, started_at=started_at,
            )
        else:
            await activity_manager.log_event(
                workflow_id=wf_meta_id,
                workflow_name=wf_meta_name,
                thread_id=thread_id,
                source="workflow",
                event_type="workflow_error",
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
        raise

    except RunStoppedError:  # it had asked: the release ends the question and records the stop
        raise

    except UnknownInterruptError:
        raise ApprovalOutOfDateError() from None

    except (ApprovalOutOfDateError, QuestionStoppedError):
        raise

    except Exception as exc:
        logger.error("Unhandled error in _run_graph_to_stream: %s", type(exc).__name__)
        action_note, _ = await stop.end_failed_step(thread_id)
        said = _with_note(text_for_people(exc), action_note)
        await activity_manager.log_event(
            workflow_id=wf_meta_id,
            workflow_name=wf_meta_name,
            thread_id=thread_id,
            source="workflow",
            event_type="workflow_error",
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        await held.release()
        await publish_event(run_id, {"type": "error", "message": said})
        await set_run_ttl(run_id)
        return {"status": "error", "thread_id": thread_id, "error": said, "cut_off": action_note}


_EVALUATOR_NODES = ("_seq_eval_", "_eval_")  # their notes are no answers


def extract_agent_response(node_outputs: list[dict[str, Any]]) -> str:
    """The last response of an agent, without the app's notes: what a channel may get. Empty when there is none.

    Like ``_extract_final_response`` it ends with the open steps of the plan.
    """
    for output in reversed(node_outputs):
        if output.get("node", "").startswith(_EVALUATOR_NODES):
            continue
        if response := plain(output.get("agent_response", output.get("response", ""))):
            return _with_note(response, _open_steps_in(node_outputs))
    return _open_steps_in(node_outputs)


def _extract_final_response(node_outputs: list[dict[str, Any]]) -> str:
    for output in reversed(node_outputs):
        if "response" in output and not output.get("node", "").startswith(_EVALUATOR_NODES):
            text = extract_text_content(output["response"])
            text = text.strip().strip("\u200b").strip()
            if text:
                return _with_note(text, _open_steps_in(node_outputs))
    return _with_note(NO_RESPONSE, _open_steps_in(node_outputs))


def _open_steps_in(node_outputs: list[dict[str, Any]]) -> str:
    return not_carried_out([task for output in node_outputs for task in output.get("not_carried_out", ())])


def _sse_event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data)}\n\n"
