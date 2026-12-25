"""WorkflowExecutor: runs compiled graphs with streaming and thread management."""

import asyncio
import hashlib
import json
import uuid
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, AsyncIterator, Awaitable, Callable, Coroutine

from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError, UnknownInterruptError
from langgraph.types import Overwrite

from app.dal import connected_apps_dal, llm_dal, settings_dal, tool_dal
from app.features.observability import activity_manager
from app.features.observability.activity_manager import STEP_LIMIT
from app.features.shared_files import names
from app.features.guardrails.pii_guardrails import text_to_search_with
from app.features.templates.template_manager import begin_with_templates
from app.features.tools.connected_apps.catalogue import is_connected_app
from app.features.tools.connection import signs_in_per_person
from app.features.tracing.tracing_integration import flush_traces
from app.features.tracing.tracing_projects import get_workflow_project_name, private_scope, project_scope
from app.features.workflow import pause_gate, reviewer_questions, run_origin, thread_lock
from app.features.workflow.agent_text import (
    AT_LIMIT,
    NO_RESPONSE,
    NOTHING_TO_SHOW,
    REQUEST,
    WRITTEN,
    is_part,
    not_carried_out,
    plain,
    reply_in,
    written,
)
from app.features.workflow.checkpoint_pool import are_checkpoints_kept
from app.features.workflow.human_message import build_human_message
from app.features.workflow.live_status import Live, with_live
from app.features.workflow.memory_retriever import retrieve_relevant_memories
from app.features.workflow.run_event_stream import (
    is_cancellation_requested,
    queued_on,
    was_stopped,
)
from app.features.workflow.soul_rag import retrieve_soul_context
from app.features.workflow.turn_results import PARTIAL_RESULTS
from app.features.workflow.workflow_compiler import compile_workflow
from app.graph.nodes.agent_node.documents import cleanup_document_resources
from app.graph.nodes.node_utils import open_tasks
from app.graph.state import IN_APP
from app.utils.actions_begun import CHECK_FIRST, cut_off, cut_off_in_run
from app.utils.errors import (
    ApprovalOutOfDateError,
    ApprovedToolGoneError,
    ConversationRefusedError,
    NoQuestionError,
    QuestionStoppedError,
    RunStoppedError,
    WorkflowExecutionError,
    code_of,
    text_for_people,
)
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.run_thread import as_run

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
        logger.warning("Evaluation dispatch failed (non-fatal): %s", type(exc).__name__)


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
        logger.warning("Memory extraction dispatch failed (non-fatal): %s", type(exc).__name__)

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
    requester_user_id: str | None,
    *,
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

    from app.features.channels.file_processor import needs_processing, read_new_files
    from app.features.workflow.pdf_policy import resolve_guard_from_manifest, resolve_pdf_ocr_mode_from_manifest

    if not any(map(needs_processing, attachments)):
        return attachments

    pdf_ocr_mode = None
    guard = {"enabled": True, "hold_back_images": True}  # while it is not known
    try:
        from app.features.workflow.workflow_manager import get_manifest
        manifest = await get_manifest(workflow_id)
        pdf_ocr_mode = resolve_pdf_ocr_mode_from_manifest(manifest)
        guard = resolve_guard_from_manifest(manifest)
    except Exception:
        pass

    processed = attachments
    reading = read_new_files(attachments, requester_user_id, pdf_ocr_mode, guard, keep_unreadable=True)
    async with aclosing(reading) as events:
        async for event in events:
            if event["type"] == "read":
                processed = event["attachments"]
            elif publish_fn and run_id:
                await publish_fn(run_id, event)
    return processed


def new_thread_id() -> str:
    return f"thread_{uuid.uuid4().hex[:12]}"


def new_trigger_thread_id() -> str:
    return f"{run_origin.THREAD_PREFIX}{uuid.uuid4().hex[:12]}"


def new_graph_run_id() -> str:
    """The "run_id" in the state of one request, which stays the same when the run goes on after a question."""
    return f"run_{uuid.uuid4().hex[:12]}"


@dataclass
class _Run:
    """One run of a workflow on its thread: what it works and begins with, and what has come of it."""

    compiled: Any
    manifest: dict[str, Any]
    config: dict[str, Any]
    thread_id: str
    workflow_id: str
    message: str  # from a person, or what the event of a trigger says
    attachments: list[dict[str, Any]] | None
    requester_user_id: str | None
    run_id: str | None = None  # of its job
    source: str = "workflow"  # of its end in the activity log
    channel_type: str = ""  # as in the state. Empty for a schedule
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    query: Any = None
    note: str = ""  # what the sender must know before the response
    outputs: list[dict[str, Any]] = field(default_factory=list)  # of each step
    steps: int = 0
    acted: bool = False  # a step that failed, or was cancelled with it, may have done an action
    files: list[dict[str, Any]] = field(default_factory=list)
    trace_id: str | None = None
    interrupt: dict[str, Any] | None = None  # the question that it ended with
    question: dict[str, Any] | None = None  # the same as an event has it, with what its approval adds
    end: asyncio.Task | None = None  # writes the record of its end

    @property
    def name(self) -> str:
        return self.manifest.get("name", "")

    @property
    def project(self) -> str:
        """In Phoenix."""
        return self.config.get("metadata", {}).get("phoenix_project", "")

    @property
    def tool_map(self) -> dict[str, str]:
        return _extract_tool_map_from_manifest(self.manifest)

    @property
    def reads_accounts(self) -> bool:
        """Whether a step has a connected app, such as the mail of whom the run acts for."""
        return any(map(is_connected_app, self.tool_map))

    async def record(self, event_type: str, **more: Any) -> None:
        """Add to the activity log. All records of one run share their ``started_at``."""
        await activity_manager.log_event(**{
            "workflow_id": self.workflow_id,
            "workflow_name": self.name,
            "thread_id": self.thread_id,
            "source": self.source,
            "event_type": event_type,
            "started_at": self.started_at,
            **more,
        })

    async def record_end(self, event_type: str, **more: Any) -> None:
        """How the run ended, or that it asks. Only the first call counts, and it is written also when cancelled."""
        if self.end is None:
            self.end = asyncio.create_task(self.record(event_type, finished_at=datetime.now(UTC), **more))
            await asyncio.shield(self.end)


async def _load(
    workflow_id: str,
    thread_id: str,
    message: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    **more: Any,
) -> _Run:
    compiled, manifest = await _get_or_compile(workflow_id)
    config = _build_run_config(thread_id, manifest, workflow_id)
    await as_run(config, asyncio.to_thread(names.give, attachments))
    return _Run(compiled, manifest, config, thread_id, workflow_id, message, attachments, requester_user_id, **more)


async def _context_of(run: _Run) -> dict[str, Any]:
    """What a new request gets besides its message."""
    from app.features.workflow.pdf_policy import guard_of_whole_run

    return {
        "soul_context": await retrieve_soul_context(run.manifest),
        "memory_context": await _retrieve_memories_safe(
            run.workflow_id, text_to_search_with(run.message, guard_of_whole_run(run.manifest)), tool_ids=list(run.tool_map),
        ),
    }


async def _take_message(run: _Run, app: pause_gate.AppAnswer) -> str:
    """Begin with a message: the answer that the thread waits for, as far as ``app`` allows, or a new request.

    Returns the event type with which the run begins in the activity log.
    """
    answer = await pause_gate.app_answer(
        run.compiled, run.config, _build_resume_value(run.message, run.attachments), app, run.requester_user_id,
    )
    if answer is not None:
        logger.info("Auto-resuming interrupted thread %s", run.thread_id)
        await run_origin.hand_over_to_app(run.thread_id)
        run.query, run.note = answer.query, answer.note
    else:
        await run_origin.begin_app_request(run.thread_id)
        await as_run(run.config, begin_with_templates())
        run.query = _build_initial_query(
            run.message,
            run.manifest,
            run.attachments,
            thread_id=run.thread_id,
            workflow_id=run.workflow_id,
            workflow_name=run.name,
            requester_user_id=run.requester_user_id,
            channel_type=run.channel_type,
            **await _context_of(run),
        )
        run.note = thread_lock.current(run.thread_id).note
    return "workflow_started" if answer is None else "workflow_resumed"


async def _take_answer(run: _Run, app: pause_gate.AppAnswer) -> None:
    """Begin with the answer to the question of the thread. ``NoQuestionError`` when there is none."""
    answer = await pause_gate.app_resume(
        run.compiled, run.config, _build_resume_value(run.message, run.attachments), app, run.requester_user_id,
    )
    await run_origin.hand_over_to_app(run.thread_id)
    run.query, run.note = answer.query, answer.note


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
        await delete_leftovers(thread_id)

    run_id = run_id or uuid.uuid4().hex  # so that a stop of the thread finds every run
    async with thread_lock.hold(
        thread_id, settle=lambda: reviewer_questions.ensure_reviewer_asked(thread_id), run_id=run_id,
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


def _with_note(response: str, note: str) -> str:
    return "\n\n".join(text for text in (response, note) if text)


def told_of_failure(exc: BaseException, note: str) -> str:
    """What the person reads about a run that failed. ``note``, of ``stop.end_failed_step``, says more than ``CHECK_FIRST``."""
    text = text_for_people(exc)
    return _with_note(text.replace(CHECK_FIRST, "").strip() if note else text, note)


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
    attachments = await _ensure_attachments_processed(attachments, workflow_id, requester_user_id)
    run = await _load(workflow_id, thread_id, message, attachments, requester_user_id, run_id=run_id)
    await _run_to_end(run, _DIRECT_MARKED, await _take_message(run, app))
    return _result(run)


def _result(run: _Run, **more: Any) -> dict[str, Any]:
    """What the caller gets who waits for the end of a run."""
    return {
        "thread_id": run.thread_id,
        "workflow_id": run.workflow_id,
        "response": _with_note(_extract_final_response(run.outputs), run.note),
        **more,
        "node_outputs": run.outputs,
        "steps_executed": run.steps,
        **(run.interrupt or {}),
    }


def _result_for_channel(run: _Run, agent_response: str) -> dict[str, Any]:
    name = {"workflow_name": run.name} if run.interrupt else {}
    return _result(run, agent_response=agent_response) | name


async def terminate_workflow(thread_id: str) -> dict[str, Any]:
    """Stop the run on the given thread, at work or waiting for an answer, which then counts no more."""
    from app.features.workflow import stop

    outcome = await stop.stop_thread(thread_id)
    logger.info("Thread stopped: thread_id=%s outcome=%s", thread_id, outcome.name)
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
        logger.warning("Memory retrieval failed (non-fatal): %s", type(exc).__name__)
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


def _digest(parts: list[Any]) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


async def _manifest_and_tools(workflow_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from app.features.workflow.workflow_manager import get_manifest

    manifest = await get_manifest(workflow_id)
    tools = await tool_dal.get_tools_by_ids(sorted(_extract_tool_map_from_manifest(manifest)))
    # Its row of tools does not show it when the actions of an added app were read again.
    saved = await connected_apps_dal.added_apps_saved_at([tool["id"] for tool in tools if is_connected_app(tool["id"])])
    return manifest, [{**tool, "saved_at": saved.get(tool["id"])} if tool["id"] in saved else tool for tool in tools]


async def workflow_fingerprint(workflow_id: str) -> tuple[str, bool]:
    """A hash of the workflow and its tools, and whether one of the tools signs in per person.

    The part of the hash of ``_get_or_compile`` that the workflow itself holds: a change of the models or the
    settings of the app is no change of the instructions that a scheduled run gives with somebody's account.
    """
    manifest, tools = await _manifest_and_tools(workflow_id)
    # Where a step stands on the canvas changes nothing that runs.
    nodes = [{**n, "config": {k: v for k, v in (n.get("config") or {}).items() if k != "position"}} for n in manifest["nodes"]]
    return _digest([{**manifest, "nodes": nodes}, tools]), any(map(signs_in_per_person, tools))


async def _get_or_compile(workflow_id: str) -> tuple[Any, dict[str, Any]]:
    manifest, tools = await _manifest_and_tools(workflow_id)
    # With the saved models and which is the primary one: a compiled workflow keeps them, with their addresses and keys.
    # And its tools: each process compiles anew once a tool was saved, such as one that now signs in per person.
    manifest_hash = _digest([manifest, await llm_dal.list_llm_configs(), await settings_dal.get_settings(), tools])

    cached = _compiled_cache.get(workflow_id)
    if cached and cached[2] == manifest_hash:
        return cached[0], cached[1]

    compiled, manifest = await compile_workflow(workflow_id, manifest=manifest)
    if reviewer_questions.has_checkpointer(compiled) or not are_checkpoints_kept():  # else the store was down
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
    """Remember the uploaded documents that the graph is about to read, for ``delete_leftovers``.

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


async def delete_leftovers(thread_id: str) -> None:
    """Delete the uploaded documents and the temporary store of a run that has ended, however it did.

    Nothing happens while the run can go on, for example after an approval: it may
    read them then. Only for the holder of the thread.
    """
    doc_ids = await pause_gate.documents_of(thread_id)
    store = ((await pause_gate.state_of(thread_id)).get("agent_data") or {}).get("__doc_ingestion__")
    if not (doc_ids or store) or await pause_gate.can_go_on(thread_id):
        return
    if doc_ids:
        await cleanup_document_resources(doc_ids, thread_id)
        await pause_gate.set_documents(thread_id, [])
    if isinstance(store, dict) and store.get("store_id"):
        await _delete_store(store["store_id"], store.get("thread_id"))


async def _delete_store(store_id: str, thread_id: str | None) -> None:
    """Delete a document ingestion store with its embeddings. One with a ``thread_id`` is kept for its conversation.

    A failure is only logged.
    """
    from app.dal import rag_dal, vector_dal

    try:
        if thread_id:
            await rag_dal.update_store(store_id, {"status": "ready"})
            logger.info("Thread-scoped store %s kept alive for thread %s", store_id, thread_id)
            return
        deleted_embeds = await vector_dal.delete_embeddings_for_store(store_id)
        await rag_dal.delete_store(store_id)
        logger.info("Cleaned up ephemeral store %s: %d embeddings deleted", store_id, deleted_embeds)
    except Exception as exc:
        logger.warning("Ephemeral store cleanup failed: %s", type(exc).__name__)


def max_iterations(manifest: dict[str, Any]) -> int:
    """How many rounds a run of this workflow may take. Four steps of the graph count as one."""
    return (manifest.get("state_config") or {}).get("max_iterations", 25)


def _build_run_config(
    thread_id: str,
    manifest: dict[str, Any],
    workflow_id: str,
) -> dict[str, Any]:
    """Build the LangGraph run config with per-workflow Phoenix project metadata."""
    project_name = get_workflow_project_name(
        manifest.get("name", ""), workflow_id,
    )

    return {
        "configurable": {"thread_id": thread_id, **pause_gate.STRICT_RESUME},
        "recursion_limit": max_iterations(manifest) * 4,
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
    channel_type: str = "",
) -> dict[str, Any]:
    """The state a run begins with."""
    human_msg = build_human_message(message, attachments)
    human_msg.additional_kwargs[REQUEST] = True
    soul_context = soul_context or {}
    return {
        "messages": [human_msg],
        "query_parts": {},
        "max_iterations": max_iterations(manifest),
        "invocations": Overwrite({}),  # each request counts for itself
        "actions": [],
        "current_turn": 0,
        "thread_id": thread_id,
        "run_id": new_graph_run_id(),
        "workflow_id": workflow_id,
        "agent_id": "",  # an agent's chat may have used this thread before
        "waits_for": None,
        "workflow_name": workflow_name,
        "channel_type": channel_type,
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

    msg = build_human_message(human_input, attachments)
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
    *,
    run_id: str | None = None,
    **about: Any,
) -> dict[str, Any]:
    """``_build_initial_query`` for an event of a channel. ``about`` is what that one takes by name."""
    query = _build_initial_query(message, manifest, attachments, **about)
    if "text" in event_payload:  # what the person wrote: ``message`` has a line of the app around it
        text = event_payload["text"] or ""
        query["messages"][0].additional_kwargs.update({WRITTEN: text} | written(text, attachments))
    channel_meta = channel_meta or {}
    return query | {
        "run_id": run_id or query["run_id"],
        "channel_id": channel_meta.get("_channel_id", ""),
        "channel_type": channel_meta.get("_channel_type", "trigger"),
        "trigger_context": {**event_payload, **channel_meta},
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
    from app.features.channels.file_processor import read_images_left
    from app.features.workflow.pdf_policy import resolve_guard_from_manifest

    message = _build_trigger_message(trigger_service, event_payload)
    thread_id = thread_id or new_trigger_thread_id()
    run = await _load(workflow_id, thread_id, message, attachments, requester_user_id, source="trigger")
    run.attachments = await read_images_left(attachments, resolve_guard_from_manifest(run.manifest))
    run.query = _build_trigger_query(
        message,
        event_payload,
        run.manifest,
        run.attachments,
        channel_meta=channel_meta,
        thread_id=thread_id,
        workflow_id=workflow_id,
        workflow_name=run.name,
        requester_user_id=requester_user_id,
        run_id=run_id,
        **await _context_of(run),
    )
    async with _hold(thread_id):
        await _run_to_end(run, _DIRECT, "trigger_started", source="trigger")
        logger.info(
            "Trigger execution complete: service=%s, workflow=%s, thread=%s, steps=%d",
            trigger_service, workflow_id, thread_id, run.steps,
        )
        return _result_for_channel(run, extract_agent_response(run.outputs))


async def resume_workflow(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    requester_user_id: str | None = None,
    *,
    channel_question: dict[str, Any],
) -> dict[str, Any]:
    """Answer in a channel the question a workflow waits with. ``NoQuestionError`` when it asked nothing.

    ``channel_question`` is the record of the question that the sender answers in a channel (see
    ``interrupt_notify.answer_to``). ``agent_response`` is as in ``execute_from_trigger``.
    """
    async with _typed_turn(thread_id):
        return await _resume_workflow(
            workflow_id, thread_id, human_input, attachments, requester_user_id, channel_question,
        )


async def _resume_workflow(
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    requester_user_id: str | None,
    channel_question: dict[str, Any],
) -> dict[str, Any]:
    from app.features.workflow.interrupt_notify import answer_to

    run = await _load(workflow_id, thread_id, human_input, attachments, requester_user_id, source="chat")
    answer = await pause_gate.typed_resume(
        run.compiled, run.config, _build_resume_value(human_input, attachments),
        answer_to(channel_question, human_input),
    )
    run.query, run.note = answer.query, answer.note
    await _run_to_end(run, _DIRECT, "workflow_resumed")
    return _result_for_channel(
        run, _with_note(extract_agent_response(run.outputs) or NOTHING_TO_SHOW, run.note),
    )


# ---------------------------------------------------------------------------
# Internal graph helpers
# ---------------------------------------------------------------------------


async def _read_aloud(run: _Run, node: str, data: Any) -> list[dict[str, Any]]:
    """What the app sees of a step: its thoughts, its calls and what it said."""
    output: dict[str, Any] = {"node": node}
    events: list[dict[str, Any]] = []
    data = data if isinstance(data, dict) else {}
    messages = data.get("messages") or []
    said = _last_said(messages)
    if said and said.tool_calls:  # then it was only a thought
        said = None
    if said:
        text = _text_of(said)
        output |= {**({"response": text} if text else {}), **_for_channel(messages, text)}
    for message in messages:
        if not isinstance(message, AIMessage) or message is said or is_part(message):
            continue
        if thought := extract_text_content(message.content) if message.content else "":
            events.append({"type": "thinking", "node": node, "content": thought})
        events += [{"type": "tool_call", "node": node, "name": c["name"]} for c in message.tool_calls if c.get("name")]
    run.files.extend(data.get("generated_files") or [])
    run.outputs.append(output)
    await run.record("stream_chunk", started_at=None, node_name=node, node_type="stream")
    return [*events, _chunk(output)]


async def _read_quietly(run: _Run, node: str, data: Any) -> list[dict[str, Any]]:
    """Nothing is told. The caller gets what the step said last, as it is, and its files with it."""
    output: dict[str, Any] = {"node": node}
    if isinstance(data, dict):
        messages = data.get("messages") or []
        if said := _last_said(messages):
            output |= {"response": said.content, **_for_channel(messages, said.content)}
        if files := data.get("generated_files"):
            output["generated_files"] = files
    run.outputs.append(output)
    run.steps += 1
    return []


def _last_said(messages: list[Any]) -> AIMessage | None:
    return next((m for m in reversed(messages) if isinstance(m, AIMessage) and m.content), None)


def _text_of(message: AIMessage) -> str:
    return extract_text_content(message.content).strip().strip("\u200b").strip()


def _chunk(output: dict[str, Any]) -> dict[str, Any]:
    said = {"content": output["response"]} if "response" in output else {}
    return {"type": "chunk", "node": output["node"], **said}


_Read = Callable[[_Run, str, Any], Awaitable[list[dict[str, Any]]]]


@dataclass(frozen=True)
class _Way:
    """In what the ways to run a graph differ. All else is the same for each of them."""

    read: _Read  # makes the events of a step from what it returned
    # Goes on once after an error in a step. When not, the caller ends the questions of a step that failed.
    tries_again: bool = False
    evaluates: bool = True
    shows_files: bool = False  # the approval has the files that came with the message
    tells_live: bool = False  # also what an agent does at this moment, see ``live_status``
    marks_end: bool = False  # the end is recorded in one go with the question, and on the run of the job too


_QUEUE = _Way(read=_read_aloud, tells_live=True)
_DIRECT = _Way(read=_read_quietly, tries_again=True, evaluates=False, shows_files=True)
_DIRECT_MARKED = replace(_DIRECT, marks_end=True)


class _FailedError(Exception):
    """A run failed for good. ``note`` says which approved action may be partly done."""

    def __init__(self, cause: Exception, note: str = "") -> None:
        super().__init__(type(cause).__name__)
        self.cause = cause
        self.note = note


async def _events(run: _Run, way: _Way) -> AsyncIterator[dict[str, Any]]:
    """Run the graph and tell what happens, up to its question or its response.

    Every way to run a workflow goes through here. ``run.note`` is told first and
    again with the response. An error in a step is tried again once from the last
    checkpoint, if this ``way`` does so, but never when a step may have done an
    action. Raises whatever else ends the run: ``RunStoppedError``, a
    refusal, or the error, as a ``_FailedError`` when the way would have tried again.
    ``run.acted`` says whether a step that failed or was cancelled may have done an action.
    """
    from app.features.workflow import stop

    thread_lock.current(run.thread_id)  # without a hold nothing may begin: this is no error of a step
    if run.note:
        yield {"type": "chunk", "node": "__system__", "content": run.note}
    error: Exception | None = None
    try:
        async with aclosing(_steps(run, way, run.query)) as events:
            async for event in events:
                yield event
    except UnknownInterruptError:
        raise ApprovalOutOfDateError() from None
    except (ApprovalOutOfDateError, ConversationRefusedError, RunStoppedError):
        raise
    except Exception as exc:
        failure = cut_off(exc) if run.acted else exc
        if not way.tries_again:
            raise failure
        note, may_repeat = await stop.end_failed_step(run.thread_id, run.acted)
        if not may_repeat or not reviewer_questions.has_checkpointer(run.compiled):
            raise _FailedError(failure, note) from failure
        error = exc

    if error:
        logger.warning(
            "Run failed, going on from its last checkpoint: thread=%s error=%s", run.thread_id, type(error).__name__,
        )
        outputs, steps = len(run.outputs), run.steps
        try:
            async with aclosing(_steps(run, way, None)) as events:
                async for event in events:
                    yield event
        except RunStoppedError:
            raise
        except Exception as exc:
            logger.error(
                "Run failed again: thread=%s error=%s first=%s",
                run.thread_id, type(exc).__name__, type(error).__name__,
            )
            if run.acted:
                note, _ = await stop.end_failed_step(run.thread_id, run.acted)
                failure = cut_off(exc)
                raise _FailedError(failure, note) from failure
            raise _FailedError(error) from exc
        if _CUT_OFF in run.outputs:  # then only that is told of the second time
            del run.outputs[outputs:-1]
            run.steps = steps

    async with aclosing(_end(run, way)) as events:
        async for event in events:
            yield event


async def _steps(run: _Run, way: _Way, query: Any) -> AsyncIterator[dict[str, Any]]:
    """The events of the graph until it is over, asks something or comes to its step limit."""
    held = thread_lock.current(run.thread_id)
    cut_off_actions: list[str] = []
    with project_scope(run.project), private_scope(run.reads_accounts):
        run.trace_id = run.trace_id or _get_current_trace_id()
        steps = held.steps(run.compiled.astream(query, config=run.config, stream_mode="updates"))
        if way.tells_live:
            steps = with_live(steps)
        token = cut_off_in_run.set(cut_off_actions)
        try:
            async with aclosing(steps) as chunks:
                async for chunk in chunks:
                    if isinstance(chunk, Live):
                        yield chunk
                        continue
                    for node, data in chunk.items():
                        for event in await way.read(run, node, data):
                            yield event
        except GraphRecursionError:
            logger.warning("Graph hit its step limit: thread=%s", run.thread_id)
            run.outputs.append(_CUT_OFF)
            yield _chunk(_CUT_OFF)
        except (ApprovalOutOfDateError, ConversationRefusedError, RunStoppedError):
            raise  # never taken for a question, whatever they came from
        except Exception as exc:
            if not _is_expected_interrupt_error(exc):
                raise
            logger.info("Graph emitted interrupt: thread=%s", run.thread_id)
        finally:
            cut_off_in_run.reset(token)
            run.acted = bool(cut_off_actions)


async def _end(run: _Run, way: _Way) -> AsyncIterator[dict[str, Any]]:
    """Ask, or give the response: the end of a run that did not fail.

    The thread is released before the event that says so, because people answer at once.
    """
    held = thread_lock.current(run.thread_id)
    run.interrupt = await reviewer_questions.check_interrupt(run.compiled, run.config)

    async def ask() -> dict[str, Any] | None:
        if run.interrupt:
            approval = await reviewer_questions.dispatch_approval(
                run.interrupt, run.thread_id, run.workflow_id,
                requested_by=run.requester_user_id, workflow_name=run.name, user_message=run.message,
                user_attachments=run.attachments if way.shows_files else None,
            )
            run.question = reviewer_questions.as_asked(run.interrupt, approval)
        else:
            run.outputs.extend(await _left_open(run.compiled, run.config, run.outputs))
        if way.marks_end:
            await _mark_end(run)
        return run.question

    if await held.finish(ask):
        yield await _question_event(run, held, way, run.question)
        return

    if not way.marks_end:
        await run.record_end(**_end_of(run.outputs))
    await held.release()
    yield {
        "type": "done",
        "response": _with_note(_extract_final_response(run.outputs), run.note),
        "trace_id": run.trace_id,
        "path_taken": [output["node"] for output in run.outputs if output.get("node")],
        **({"attachments": run.files} if run.files else {}),
        **_results_above(run.outputs),
    }
    if way.evaluates and not run.reads_accounts:  # the judge would keep a copy of what was read there
        await _evaluate(run)
    if not run.reads_accounts:  # the notes of a workflow are read in the runs of everybody
        await _dispatch_memory_extraction(
            run.workflow_id, run.thread_id, run.outputs, user_message=run.message, tool_map=run.tool_map,
        )


async def _mark_end(run: _Run) -> None:
    """Record the end of a run, or that it asks, for a retry of its job too."""
    from app.features.workflow.run_publisher import publish_event

    await run.record_end(**({"event_type": "workflow_interrupted"} if run.interrupt else _end_of(run.outputs)))
    if run.run_id:
        await publish_event(
            run.run_id, {"type": "interrupt" if run.interrupt else "done", "thread_id": run.thread_id},
        )


async def _question_event(
    run: _Run, held: thread_lock.Hold, way: _Way, question: dict[str, Any],
) -> dict[str, Any]:
    """Record that the run asks, release its thread, and return what the app is told."""

    async def ensure_not_stopped() -> None:
        if run.run_id and not way.marks_end and await was_stopped(run.run_id):
            raise RunStoppedError()

    await ensure_not_stopped()
    if not way.marks_end:
        await run.record_end("workflow_interrupted")
    await held.release()
    await ensure_not_stopped()  # then the question has been ended with the release
    return {"type": "interrupt", "thread_id": run.thread_id, "workflow_id": run.workflow_id, **question}


async def _evaluate(run: _Run) -> None:
    flush_traces()
    await _dispatch_evaluation(
        run.thread_id, run.workflow_id, run.trace_id, run.outputs,
        user_message=run.message,
        final_response=_extract_final_response(run.outputs),
        workflow_name=run.name,
        phoenix_project=run.project,
    )


_LAST_WRITE_SECONDS = 1  # a log that does not answer must not hold up a shutdown


async def _end_cancelled(run: _Run, way: _Way, held: thread_lock.Hold) -> dict[str, Any] | None:
    """Record how a run ended that was cancelled, if nothing says it yet: no run may stay "running".

    It asks, if it has a question, which is returned. Else it failed, unless the user stopped it.
    ``held`` can have been released since.
    """
    from app.features.workflow import stop

    async def look() -> dict[str, Any] | None:
        # An answer would run the step again that was at work. Only an approved action is asked again, with a warning.
        if run.acted and not await pause_gate.actions_at_work(run.thread_id):
            await stop.end_failed_step(run.thread_id, run.acted)
        question = await reviewer_questions.question_left(run.compiled, run.config, run.thread_id)
        if question and way.marks_end:
            run.interrupt = question
            await _mark_end(run)
        return question

    try:
        question = await held.finish(look)  # or what ``_end`` has found, which it does to its end
    except Exception:  # in ``_end``
        question = await look()
    if await was_stopped(held.run_id):
        await stop.record_stop(
            run.thread_id, workflow_id=run.workflow_id, workflow_name=run.name, started_at=run.started_at,
        )
        return None
    if run.end:
        await asyncio.wait({run.end}, timeout=_LAST_WRITE_SECONDS)
    else:
        await run.record_end("workflow_interrupted" if question else "workflow_error")
    return question


async def _end_refused(run: _Run, held: thread_lock.Hold, refusal: ApprovalOutOfDateError) -> None:
    """Record the end of a run whose answer the graph refused: another question can wait on the thread by then."""

    async def record() -> None:
        question = None
        if not isinstance(refusal, ApprovedToolGoneError):  # its question still waits, and is ended by ``_hold``
            question = await reviewer_questions.question_left(run.compiled, run.config, run.thread_id)
        await run.record_end("workflow_interrupted" if question else "workflow_error")

    await held.finish(record)


async def _run_to_end(run: _Run, way: _Way, start: str, source: str = "chat") -> None:
    """``_events`` for a caller who waits for the end: ``run`` has all that came of it then.

    ``start`` and its ``source`` are the first record of the run.
    """
    from app.features.workflow.run_event_stream import mark_begun

    held = thread_lock.current(run.thread_id)  # also for after its release

    try:
        await run.record(start, source=source)
        if run.run_id:
            await mark_begun(run.run_id, run.thread_id, run.started_at)
        await _keep_documents(run.attachments, run.thread_id)
        async with aclosing(_events(run, way)) as events:
            async for _ in events:
                pass
    except (RunStoppedError, QuestionStoppedError):
        raise  # recorded as the thread is released
    except asyncio.CancelledError:
        await _end_cancelled(run, way, held)
        raise
    except _FailedError as failed:
        logger.error("Run failed: thread=%s error=%s", run.thread_id, name_for_logs(failed.cause))
        await run.record_end("workflow_error")
        raise WorkflowExecutionError(
            told_of_failure(failed.cause, failed.note),
        ) from failed.__cause__
    except ApprovalOutOfDateError as refusal:
        await _end_refused(run, held, refusal)
        raise
    except Exception:
        await run.record_end("workflow_error")
        raise


def _for_channel(messages: list[Any], response: Any) -> dict[str, str]:
    """The "agent_response" of a node whose last message is not an agent's, as ``extract_agent_response`` reads it."""
    said = reply_in(messages)
    return {} if said == plain(response) else {"agent_response": said}


# The last output of a run that the graph has cut off at its step limit.
_CUT_OFF = {
    "node": "__system__",
    "response": f"The workflow reached its maximum complexity limit. {PARTIAL_RESULTS}",
    "agent_response": AT_LIMIT,
}


def _results_above(node_outputs: list[dict[str, Any]]) -> dict[str, bool]:
    """What the ``done`` event says when its answer speaks of results that only the events before it have."""
    return {"partial_results": True} if _CUT_OFF in node_outputs else {}


async def _left_open(compiled: Any, config: dict[str, Any], node_outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last output of a run that is over with open steps in its plan: which. Nothing when there are none."""
    if not reviewer_questions.has_checkpointer(compiled):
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
    from app.features.workflow.run_event_stream import run_until_stopped, terminal_status
    from app.features.workflow.run_publisher import publish_event

    try:
        return await run_until_stopped(run_id, run)
    except RunStoppedError:
        await stop.stop_run(run_id)
        status = await terminal_status(run_id)
        if status is None:
            status = "terminated"
            await publish_event(run_id, {"type": "terminated", "thread_id": thread_id})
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
    from app.features.workflow.run_event_stream import mark_begun
    from app.features.workflow.run_publisher import publish_event

    attachments = await _ensure_attachments_processed(
        attachments, workflow_id, requester_user_id,
        publish_fn=publish_event, run_id=run_id,
    )

    run = await _load(
        workflow_id, thread_id, message, attachments, requester_user_id, run_id=run_id, channel_type=IN_APP,
    )
    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
    await run.record(await _take_message(run, app), source="chat")
    await mark_begun(run_id, thread_id, run.started_at)
    return await _run_graph_to_stream(run)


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
    Without it the answer was typed, and answers the question of the thread;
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
    from app.features.workflow.run_event_stream import mark_begun
    from app.features.workflow.run_publisher import publish_event

    try:
        run = await _load(workflow_id, thread_id, human_input, attachments, requester_user_id, run_id=run_id)
    except Exception as exc:
        if not approval_id or not approval_resume.is_gone(exc):
            raise
        logger.error("Workflow of an approval not loaded: workflow=%s error=%s", workflow_id, type(exc).__name__)
        raise ApprovalOutOfDateError() from None

    if approval_id:
        answer = await pause_gate.approval_answer(
            run.compiled, run.config, interrupt_id, _build_resume_value(human_input, attachments),
        )
        run.query, run.note = answer.query, answer.note
    else:
        await _take_answer(run, pause_gate.AppAnswer(interrupt_id, is_admin))
    await mark_begun(run_id, thread_id, run.started_at)  # only for its time: an approval knows if it was used
    if approval_id:
        await approval_resume.begin(approval_id, thread_id)

    await publish_event(run_id, {"type": "thread_id", "thread_id": thread_id})
    await run.record("workflow_resumed", source="chat")  # cut off before this is done, its job is tried again
    try:
        return await _run_graph_to_stream(run)
    except ApprovalOutOfDateError:
        if approval_id:
            await approval_resume.unmark_started(approval_id)
        raise


async def _run_graph_to_stream(run: _Run) -> dict[str, Any]:
    """``_events`` on the Redis Stream of the run, which a job does not need a reader for.

    A cancelled run tells the app only about a question it had already asked: the
    caller knows whether the user stopped it or the worker will try it again.
    """
    from app.features.workflow import stop
    from app.features.workflow.run_publisher import publish_event

    run_id, thread_id = run.run_id, run.thread_id
    held = thread_lock.current(thread_id)
    try:
        await _keep_documents(run.attachments, thread_id)
        async with aclosing(_events(run, _QUEUE)) as events:
            async for event in events:
                await publish_event(run_id, event)
        if run.question:
            if await was_stopped(run_id):  # as it was told: the stop must be the last that the app hears
                raise RunStoppedError()
            return {"status": "interrupted", "thread_id": thread_id, **run.question}
        return {
            "status": "completed", "thread_id": thread_id, "response": _extract_final_response(run.outputs),
            "agent_response": extract_agent_response(run.outputs),
        }
    except asyncio.CancelledError:
        if question := await _end_cancelled(run, _QUEUE, held):
            await publish_event(run_id, await _question_event(run, held, _QUEUE, question))
        raise
    except ApprovalOutOfDateError as refusal:
        await _end_refused(run, held, refusal)
        raise  # told by the caller, as the next two
    except (RunStoppedError, QuestionStoppedError):
        raise  # a stop is recorded with the release
    except Exception as exc:
        logger.error("Run failed: thread=%s error=%s", thread_id, name_for_logs(exc))
        await run.record_end("workflow_error")
        action_note, _ = await stop.end_failed_step(thread_id, run.acted)
        said = told_of_failure(exc, action_note)
        await held.release()
        await publish_event(run_id, {"type": "error", "message": said, **code_of(exc)})
        return {"status": "error", "thread_id": thread_id, "error": said, "cut_off": action_note}


_EVALUATOR_NODES = ("_seq_eval_", "_evaluator")  # how the names of their nodes begin: their notes are no answers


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
