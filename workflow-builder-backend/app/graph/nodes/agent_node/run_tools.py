"""The tools that an agent has in one run: its own, and those for the files and the knowledge of this run."""

from dataclasses import dataclass, field
from typing import Any, Callable

from app.features.observability import activity_manager
from app.features.rag.conversation_stores import may_be_read_here
from app.features.workflow.pause_gate import can_pause
from app.graph.state import WorkflowState
from app.utils.logger import get_logger

from .agent_tools import AgentModel, AgentTools, BoundModel
from .base_prompt import with_section
from .documents import (
    append_attached_documents,
    append_document_reading_instructions,
    append_markitdown_instructions,
    attached_documents,
    create_document_tools,
    estimate_tool_rounds_for_pages,
    extract_document_ids,
    extract_shared_filenames,
    extract_total_page_count,
    notes_owner,
    tools_for_attached_documents,
)
from .modes import WITHOUT_TOOLS
from .settings import AgentSettings
from .tool_execution import execute_tool_calls

logger = get_logger(__name__)


@dataclass
class RunTools:
    """Grows in ``tools_for_run``, and is not changed after it."""

    own: AgentTools
    model: AgentModel
    bound: BoundModel
    tool_map: dict[str, Any]
    max_tool_rounds: int
    prompt: str = field(repr=False)  # says how the tools are used
    knowledge: dict[str, Any] | None = None
    document_ids: list[str] | None = None

    def add(self, tools: list[Any], source: str = "") -> None:
        """Give these to the model too, in a run of the simulator their mocks."""
        self.tool_map |= {t.name: t for t in self.own.usable(tools, source)}
        self.bound = self.model.bind(list(self.tool_map.values()))


async def tools_for_run(
    state: WorkflowState,
    messages: list[Any],
    prompt: str,
    *,
    settings: AgentSettings,
    own: AgentTools,
    model: AgentModel,
    bound: BoundModel,
    rag_runtime: dict[str, Any] | None,
) -> RunTools:
    """The tools of this run. ``bound`` is the model with the agent's own."""
    run = RunTools(
        own=own, model=model, bound=bound, tool_map=dict(bound.tool_map),
        max_tool_rounds=settings.max_tool_rounds, prompt=prompt,
    )
    node_name = settings.node_name
    _add_knowledge_store(run, rag_runtime, node_name)
    if not _add_ingested_documents(run, state, node_name):
        _add_document_reader(run, state, messages, node_name)
        await _add_markitdown(run, messages, node_name)
    if settings.execution_mode not in WITHOUT_TOOLS:
        _add_long_documents(run, state, node_name)
    return run


def _add_knowledge_store(run: RunTools, rag_runtime: dict[str, Any] | None, node_name: str) -> None:
    if not rag_runtime or not may_be_read_here(rag_runtime["thread_id"]):
        return
    from app.features.tools.knowledge_store_tool import (
        create_knowledge_store_query_tool,
        KNOWLEDGE_STORE_QUERY_INSTRUCTIONS,
    )
    run.knowledge = rag_runtime
    run.add([create_knowledge_store_query_tool(rag_runtime)])
    run.prompt = with_section(run.prompt, KNOWLEDGE_STORE_QUERY_INSTRUCTIONS)
    logger.info(
        "Agent '%s': injected knowledge store query tool (store='%s')",
        node_name, rag_runtime.get("store_name", "Unknown"),
    )


def _add_ingested_documents(run: RunTools, state: WorkflowState, node_name: str) -> bool:
    """Whether the files of this run were ingested. Then the agent searches them, and needs no other tool to read them."""
    ingested = state.get("agent_data", {}).get("__doc_ingestion__")
    if not ingested or not isinstance(ingested, dict):
        return False
    store_id = ingested.get("store_id", "")
    embedding_model = ingested.get("embedding_model", "")
    if not store_id or not embedding_model:
        return False
    from app.features.tools.workflow_document_tool import (
        create_workflow_document_query_tool,
        WORKFLOW_DOC_QUERY_INSTRUCTIONS,
    )
    run.add([create_workflow_document_query_tool(
        store_id, embedding_model, thread_id=ingested.get("thread_id"),
    )])
    run.prompt = with_section(run.prompt, WORKFLOW_DOC_QUERY_INSTRUCTIONS)
    logger.info(
        "Agent '%s': injected workflow document query tool "
        "(store=%s, %d docs, %d chunks) — skipping markitdown/document-reader injection",
        node_name,
        store_id,
        ingested.get("document_count", 0),
        ingested.get("chunk_count", 0),
    )
    return True


def _add_document_reader(
    run: RunTools, state: WorkflowState, messages: list[Any], node_name: str,
) -> None:
    run.document_ids = extract_document_ids(messages)
    if not run.document_ids:
        return
    run.add(create_document_tools(notes_owner(state)))
    run.prompt = append_document_reading_instructions(run.prompt)
    total_pages = extract_total_page_count(messages)
    if total_pages:
        needed = estimate_tool_rounds_for_pages(total_pages)
        if needed > run.max_tool_rounds:
            logger.info(
                "Agent '%s': boosting max_tool_rounds %d → %d for %d pages",
                node_name, run.max_tool_rounds, needed, total_pages,
            )
            run.max_tool_rounds = needed
    logger.info(
        "Agent '%s': injected document tools for %d document(s)",
        node_name, len(run.document_ids),
    )


async def _add_markitdown(run: RunTools, messages: list[Any], node_name: str) -> None:
    """For files that were shared, unless the agent has it or a reviewer must see its calls."""
    shared_filenames = extract_shared_filenames(messages)
    if not shared_filenames:
        return
    has_markitdown = any(n.startswith("markitdown_") for n in run.tool_map)
    if not has_markitdown and "markitdown_toolkit" not in run.own.reviewed_sources:
        from app.features.tools.loaders.mcp import load_markitdown_toolkit
        try:
            tools = await load_markitdown_toolkit({})
            if tools:
                run.add(tools, "markitdown_toolkit")
                has_markitdown = True
                logger.info(
                    "Agent '%s': auto-injected markitdown toolkit for %d shared file(s)",
                    node_name, len(shared_filenames),
                )
        except Exception as exc:
            logger.error(
                "Agent '%s': failed to load markitdown toolkit: %s",
                node_name, type(exc).__name__,
            )
    if has_markitdown:
        run.prompt = append_markitdown_instructions(run.prompt)
    else:
        logger.warning(
            "Agent '%s': shared files detected but markitdown tools unavailable; "
            "skipping markitdown instructions",
            node_name,
        )


def _add_long_documents(run: RunTools, state: WorkflowState, node_name: str) -> None:
    documents = attached_documents(state)
    if not documents:
        return
    run.add(tools_for_attached_documents(documents, state))
    run.prompt = append_attached_documents(run.prompt, documents)
    logger.info("Agent '%s': can open %d long document(s)", node_name, len(documents))


def _activity_context(state: WorkflowState, settings: AgentSettings) -> dict[str, Any]:
    return activity_manager.build_state_context(state) | {
        "node_name": settings.node_name,
        "workflow_name": settings.workflow_name,
    }


def approved_call(state: WorkflowState, settings: AgentSettings, tool_map: dict[str, Any]) -> Callable:
    """Carries out one call that a reviewer has approved. So it asks about nothing."""
    async def run_call(call: dict[str, Any]) -> Any:
        [message] = await execute_tool_calls(
            [call], tool_map, settings.node_name,
            activity_context=_activity_context(state, settings),
            tool_timeout=settings.tool_timeout,
            max_tool_result_chars=settings.max_tool_result_chars,
        )
        return message

    return run_call


def tool_caller(state: WorkflowState, settings: AgentSettings) -> Callable:
    """``execute_tool_calls`` with the limits of this agent. It waits for a reviewer only where the run can pause."""
    async def call_tools(
        tool_calls: list[dict[str, Any]],
        tool_map: dict[str, Any],
        node_name: str,
        *,
        guard_configs: dict[str, dict[str, Any]] | None = None,
    ) -> list:
        return await execute_tool_calls(
            tool_calls,
            tool_map,
            node_name,
            guard_configs=guard_configs,
            can_wait=can_pause(),
            activity_context=_activity_context(state, settings),
            tool_timeout=settings.tool_timeout,
            max_tool_result_chars=settings.max_tool_result_chars,
            parallel_tool_calls=settings.parallel_tool_calls,
        )

    return call_tools
