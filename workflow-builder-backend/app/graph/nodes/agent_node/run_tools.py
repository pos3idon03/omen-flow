"""The tools that an agent has in one run: its own, and those for the files and the knowledge of this run."""

from dataclasses import dataclass, field
from typing import Any, Callable


from app.features.observability import activity_manager
from app.features.rag.conversation_stores import may_be_read_here
from app.features.skills.for_agents import READ_SKILL, catalogue, inline, make_read_skill_tool
from app.features.workflow.pause_gate import can_pause
from app.graph.state import WorkflowState
from app.utils.logger import get_logger
from app.utils.tool_outcome import names_of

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
from .run_input import can_go_on
from .settings import AgentSettings
from .tool_execution import execute_tool_calls

logger = get_logger(__name__)


_MISSING = (
    "## Toolkits that are not available now\n"
    "These toolkits could not be loaded: {names}. You have none of their tools, whatever is said about them above. "
    "What you found or did with them before stays valid, and you may report it. Do what you can without them now, say "
    "in your answer what you could not do, and never claim that you use them now."
)
# Their calls and results are not given to every model: Gemini takes none of a tool that it does not have.
_USED_BEFORE = (
    "You have already used these tools for this task: {names}. You do not have them any more, but what was done with them "
    "is done: do not deny it, and do not do it again in another way."
)
_MAYBE_USED_BEFORE = (
    "It is not known whether these tools did their work before they broke off or reported an error: {names}. You do not "
    "have them any more. Say in your answer that it is not known, and do not do it again in another way before you have "
    "checked what was done."
)


@dataclass
class RunTools:
    """Grows in ``tools_for_run``, and is not changed after it."""

    own: AgentTools
    model: AgentModel
    bound: BoundModel
    tool_map: dict[str, Any]
    max_tool_rounds: int
    prompt: str = field(repr=False)  # says how the tools are used
    finish_after: int | None = None  # rounds of tools, then the agent is told to finish
    knowledge: dict[str, Any] | None = None
    document_ids: list[str] | None = None
    sources: set[str] = field(default_factory=set)  # toolkits that were loaded for this run

    def add(self, tools: list[Any], source: str = "", *, only_reads_the_agent: bool = False) -> None:
        """Give these to the model too, in a run of the simulator their mocks.

        ``only_reads_the_agent``: tools that read only what the agent itself is made of, its skills, are no mocks there:
        reading them changes nothing, and what they say changes what the agent does.
        """
        self.sources |= {source} if source else set()
        self.tool_map |= {t.name: t for t in (tools if only_reads_the_agent else self.own.usable(tools, source))}
        self.bound = self.model.bind(list(self.tool_map.values()))


async def tools_for_run(
    state: WorkflowState,
    messages: list[Any],
    prompt: str,
    *,
    transcript: list[Any],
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
        finish_after=settings.finish_after_rounds if can_go_on(state, settings) else None,
    )
    if settings.only_draws:
        return run
    node_name = settings.node_name
    _add_knowledge_store(run, rag_runtime, node_name)
    if not _add_ingested_documents(run, state, node_name):
        _add_document_reader(run, state, messages, node_name)
        await _add_markitdown(run, messages, node_name)
    if settings.execution_mode not in WITHOUT_TOOLS:
        _add_long_documents(run, state, node_name)
    _add_skills(run, settings, node_name)
    if missing := [name for source, name in own.missing if source not in run.sources]:
        run.prompt = with_section(run.prompt, _MISSING.format(names=", ".join(missing)))
    for text, used in zip((_USED_BEFORE, _MAYBE_USED_BEFORE), tools_that_ran(transcript)):
        if gone := [name for name in used if name not in run.tool_map]:
            run.prompt = with_section(run.prompt, text.format(names=", ".join(gone)))
    return run


def tools_that_ran(transcript: list[Any]) -> tuple[list[str], list[str]]:
    """The names of those that did their work, and of those that may have: they broke off or reported an error."""
    return names_of("done", transcript), names_of("unknown", transcript)


def _add_skills(run: RunTools, settings: AgentSettings, node_name: str) -> None:
    """The list of the agent's skills and ``read_skill``, or the whole skills for an agent of a mode without tools."""
    skills = run.own.library
    if not skills:
        return
    if settings.execution_mode in WITHOUT_TOOLS:
        run.prompt = with_section(run.prompt, inline(skills))
        return
    if READ_SKILL in run.tool_map:
        logger.warning("Agent '%s': a toolkit has a tool named %s, so its skills are left out", node_name, READ_SKILL)
        return
    run.add([make_read_skill_tool(skills)], only_reads_the_agent=True)
    run.prompt = with_section(run.prompt, catalogue(skills))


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
        if run.finish_after:
            run.finish_after = max(run.finish_after, needed)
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
    run.finish_after = None  # how many rounds their pages take is not known here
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
