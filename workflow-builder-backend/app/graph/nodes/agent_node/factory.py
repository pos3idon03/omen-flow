"""AgentNode factory: executes specific tasks via LLM with optional tool use.

Implements a ReAct-style loop: after each LLM call the node inspects the
response for ``tool_calls``.  When present, it executes every requested tool,
feeds the results back as ``ToolMessage`` objects, and re-invokes the LLM.
The loop continues until the LLM produces a final text answer (no tool
calls) or the per-invocation safety cap is reached.

When a workflow is executed from a trigger (Telegram message, email, etc.)
the ``trigger_context`` field in the state carries sender information.  At
runtime the agent node inspects this context and dynamically injects
instructions telling the LLM to reply to the original sender via the
matching communication tool.
"""

import asyncio
import functools
from datetime import UTC, datetime
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.errors import GraphBubbleUp

from app.features.observability import activity_manager
from app.features.rag.conversation_stores import may_be_read_here
from app.features.simulator.mock_tool_provider import wrap_tools_for_dry_run
from app.features.tools.tool_manager import (
    get_library_tool_names,
    LIBRARY_TOOL_KEYS,
    partition_tools,
)
from app.features.workflow.agent_text import limit_note
from app.features.workflow.prompt_builder import (
    build_date_context,
    construct_prompt_with_strategy,
    build_config_directives,
    build_tool_registry,
    build_tool_instructions,
    build_tool_usage_protocol,
    AGENT_SECTION_LABELS,
)
from app.features.workflow.pause_gate import can_pause, questions_of_this_step
from app.features.workflow.tool_relevance import score_tool_relevance
from app.features.workflow.soul_context import append_memory_context, append_relevant_company_context
from app.graph.nodes.code_exec_agent import run_code_exec
from app.graph.nodes.crew_agent import run_crew
from app.graph.nodes.debate_agent import run_debate
from app.graph.nodes.plan_execute_agent import run_plan_execute
from app.features.workflow.deep_agent_runner import run_deep_agent
from app.graph.nodes.node_utils import normalize_node_name, steps_at_work
from app.graph.state import WorkflowState
from app.models.agent_feedback import AgentFeedback, _SUMMARY_MAX_LEN
from app.models.prompt import prompt_of
from app.utils.agent_status_bus import AgentStatusBus, AgentStatusEvent
from app.utils.config import get_env_bool, get_env_int
from app.utils.errors import ApprovedToolGoneError, WorkflowBuilderError
from app.utils.llm_compat import (
    detect_vendor,
    forced_tool_bind_choice,
    get_invoke_strategy,
    get_normalizer,
)
from app.utils.llm_compat.shared import has_tool_calls as _has_tool_calls
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

from .context import build_scoped_context, strip_orchestration_messages
from .documents import (
    append_document_reading_instructions,
    append_markitdown_instructions,
    cleanup_document_resources,
    clear_scratchpad_only,
    create_document_tools,
    estimate_tool_rounds_for_pages,
    extract_document_ids,
    extract_shared_filenames,
    extract_total_page_count,
    notes_owner,
)
from app.features.workflow.llm_provider import is_image_generation_model, resolve_llm_config
from .llm_setup import build_fallback_factories, build_llm, load_tools_and_instructions, resolve_fallback_rows
from .rag import load_rag_config, prepend_rag_context
from .schema_utils import (
    GuardApprovalRequired,
    extract_generated_files,
    format_generated_files_as_data,
    format_generated_files_block,
)
from .adaptive_planner import build_plan_context, maybe_plan
from .output_validator import MAX_VALIDATION_RETRIES, validate_output
from .reviewed_calls import AgentRun, is_rejected, once_for_its_approval, run_in_steps
from .reviewed_tool import Reviews, review_tool
from .solo_loop import MAX_TOOL_ROUNDS, _MAX_CONSECUTIVE_LLM_FAILURES, run_solo
from .templates import build_template_context
from .tool_execution import build_guard_lookup, execute_tool_calls
from .triggers import build_trigger_reply_instructions, has_explicit_recipients
from .validation import build_agent_feedback, retries_in, second_attempt, validate_and_retry

logger = get_logger(__name__)

# A pause ends the plan or the team that was at work. The agent itself finishes it.
_GO_ON = {
    "plan_execute": (
        "Go on from here: finish the current step, carry out the remaining steps of the plan above, "
        "then give the complete final answer to the original request."
    ),
    "crew": (
        "Go on from here: finish the current task, do what the team still has to do for the original "
        "request, then give the complete final answer to it."
    ),
}


async def create_agent_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that executes an agent within the graph."""
    llm_config = await resolve_llm_config(config.get("llm_config", {}))
    prompt_data = prompt_of(config)
    skills_config = config.get("skills", [])
    tool_configs = config.get("tool_configs", {})
    max_iterations = config.get("max_iterations", 10)
    max_tool_rounds = config.get("max_tool_rounds", MAX_TOOL_ROUNDS)
    tool_timeout = config.get("tool_timeout", 60)
    max_tool_result_chars = config.get("max_tool_result_chars", 50_000)
    max_llm_retries = config.get("max_llm_retries", _MAX_CONSECUTIVE_LLM_FAILURES)
    summary_max_len = config.get("summary_max_len", _SUMMARY_MAX_LEN)
    parallel_tool_calls = config.get("parallel_tool_calls", True)
    node_name = config.get("node_name", "agent")
    graph_name = config.get("graph_name", node_name)
    execution_mode = config.get("execution_mode", "solo")
    plan_config = config.get("plan_config") or {}
    max_plan_steps = plan_config.get("max_plan_steps", 10)
    crew_config = config.get("crew_config") or {}
    debate_config = config.get("debate_config") or {}
    dry_run = bool(config.get("_simulator_dry_run"))
    code_exec_config = (config.get("code_exec_config") or {}) | {"_simulator_dry_run": dry_run}
    skill_approval_configs: dict[str, dict[str, Any]] = config.get("skill_approval_configs", {})
    strategy: str | None = config.get("strategy")
    if not strategy and execution_mode == "solo":
        from app.features.workflow.strategy_manager import auto_select_strategy
        sop_for_strategy = (prompt_data.get("task") or "") if prompt_data else ""
        strategy = auto_select_strategy(
            sop_for_strategy, has_tools=bool(skills_config),
        )
        if strategy:
            logger.info("Auto-selected strategy '%s' for agent '%s'", strategy, config.get("node_name", "agent"))
    output_format: str = config.get("output_format", "markdown")
    capability: str = config.get("capability", "read_only")
    template_ids: list[str] = config.get("template_ids") or []
    max_context_messages: int = config.get("max_context_messages", 10)
    task_validation_enabled: bool = get_env_bool("TASK_VALIDATION_ENABLED", True)
    max_task_retries: int = get_env_int("TASK_VALIDATION_MAX_RETRIES", 1)
    agent_task_description: str = (
        (prompt_data.get("task") or prompt_data.get("role") or node_name)
        if prompt_data else node_name
    )

    rag_runtime = await load_rag_config(config.get("rag_config"))

    status_bus: AgentStatusBus | None = config.get("_status_bus")
    status_node_id: str = config.get("_node_id", "")
    status_workflow_id: str = config.get("_workflow_id", "")
    status_department_id: str = config.get("_department_id", "")
    workflow_name: str = config.get("_workflow_name", "")
    configured_vendor_name = (
        (((llm_config or {}).get("llm") or {}).get("vendor_name"))
        if isinstance(llm_config, dict)
        else ""
    ) or ""
    configured_model_name = (
        (((llm_config or {}).get("llm") or {}).get("name"))
        if isinstance(llm_config, dict)
        else ""
    ) or ""

    _is_image_model = is_image_generation_model(configured_model_name)

    vendor = detect_vendor(llm_config)
    normalizer = get_normalizer(vendor)
    invoker = get_invoke_strategy(vendor)

    async def _publish_status(status: str, detail: str = "") -> None:
        if status_bus:
            await status_bus.publish(AgentStatusEvent(
                node_id=status_node_id,
                node_name=node_name,
                workflow_id=status_workflow_id,
                department_id=status_department_id,
                status=status,
                detail=detail,
            ))

    async def _log_agent_event(
        state: WorkflowState,
        event_type: str,
        *,
        model_name: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        prompt_tokens_cost: float = 0.0,
        completion_tokens_cost: float = 0.0,
        total_cost: float = 0.0,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> None:
        context = activity_manager.build_state_context(state)
        await activity_manager.log_event(
            workflow_id=context["workflow_id"],
            workflow_name=context["workflow_name"] or workflow_name,
            thread_id=context["thread_id"],
            source="node",
            event_type=event_type,
            actor_name=node_name,
            node_name=node_name,
            node_type="agent",
            model_name=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            prompt_tokens_cost=prompt_tokens_cost,
            completion_tokens_cost=completion_tokens_cost,
            total_cost=total_cost,
            started_at=started_at,
            finished_at=finished_at,
        )

    all_tools, _tool_instructions, tool_metadata, tool_name_to_skill_id, failed_tool_sources = (
        await load_tools_and_instructions(
            skills_config,
            workflow_id=status_workflow_id, node_name=node_name,
        )
    )

    def usable(tools: list[Any], source: str = "") -> list[Any]:
        """These tools, or in a run of the simulator their mocks. No tool may reach the model another way."""
        if not dry_run:
            return tools
        sources = {name: m.get("source_tool", "") for m in tool_metadata for name in m.get("tool_names", [])}
        return wrap_tools_for_dry_run(tools, {getattr(t, "name", ""): source for t in tools} if source else sources)

    all_tools = usable(all_tools)
    if dry_run:
        failed_tool_sources = []

    # A mock does nothing, so nobody has to approve it.
    guard_configs = {} if dry_run else build_guard_lookup(
        skill_approval_configs, tool_name_to_skill_id, tool_metadata,
    )

    regular_tools, library_tools = partition_tools(all_tools)
    guarded_at_provider = [n for n in get_library_tool_names(library_tools) if n in guard_configs]
    if guarded_at_provider:
        # The model's provider runs these, so no call of them could wait. Saving such a guard is refused today.
        logger.warning(
            "Agent '%s': %s needs an approval but runs at the model's provider, not offered to the model",
            node_name, ", ".join(guarded_at_provider),
        )
        library_tools = [t for t in library_tools if not t.keys() & set(guarded_at_provider)]
        all_tools = [*regular_tools, *library_tools]
        tool_metadata = [m for m in tool_metadata if m.get("source_tool") not in guarded_at_provider]
    all_tool_names: set[str] = {
        getattr(t, "name", "") for t in all_tools if hasattr(t, "name")
    }

    pii_guard_config = config.get("pii_guard_config")
    llm = await build_llm(
        llm_config,
        use_library=bool(library_tools),
        pii_guard_config=pii_guard_config,
        is_image_model=_is_image_model,
    )

    _library_tools_will_bind = bool(library_tools) and not (
        vendor.lower() in ("gemini", "vertex_ai") and regular_tools and library_tools
    )
    disable_cross_model_fallback = _library_tools_will_bind
    _fallback_rows = await resolve_fallback_rows(
        disable_cross_model_fallback=disable_cross_model_fallback,
        node_name=node_name,
        exclude_vendor=configured_vendor_name,
        exclude_name=configured_model_name,
    )

    # Layer 1: Core identity prompt (role, SOP, constraints, output structure)
    system_prompt = (
        construct_prompt_with_strategy(
            prompt_data,
            section_labels=AGENT_SECTION_LABELS, strategy=strategy,
        )
        if prompt_data
        else construct_prompt_with_strategy(
            {},
            section_labels=AGENT_SECTION_LABELS, strategy=strategy,
        )
    )

    # Layer 2: Compact tool registry (name + one-line summary)
    tool_registry = build_tool_registry(tool_metadata)
    if tool_registry:
        system_prompt = f"{system_prompt.rstrip()}\n\n{tool_registry}" if system_prompt else tool_registry

    # Layer 3: Pre-flight focused tool instructions for predicted toolkits
    sop_text = prompt_data.get("task", "") if prompt_data else ""
    relevant_sources = score_tool_relevance(sop_text, tool_metadata)
    preflight_instructions = build_tool_instructions(tool_metadata, relevant_sources)
    if preflight_instructions:
        system_prompt = (
            f"{system_prompt.rstrip()}\n\n{preflight_instructions}"
            if system_prompt
            else preflight_instructions
        )

    if template_ids:
        template_section = await build_template_context(
            template_ids, node_name, available_tool_names=all_tool_names,
        )
        if template_section:
            system_prompt = f"{system_prompt.rstrip()}\n\n{template_section}" if system_prompt else template_section

    config_directives = build_config_directives(output_format=output_format, capability=capability)
    if config_directives:
        system_prompt = f"{system_prompt.rstrip()}\n\n{config_directives}" if system_prompt else config_directives

    # Layer 5: Tool usage protocol — teaches the LLM to act autonomously
    tool_protocol = build_tool_usage_protocol(has_tools=bool(tool_metadata))
    if tool_protocol:
        system_prompt = f"{system_prompt.rstrip()}\n\n{tool_protocol}" if system_prompt else tool_protocol

    force_tool_use = has_explicit_recipients(tool_configs)
    force_first_tool_call: bool = get_env_bool("FORCE_FIRST_TOOL_CALL", True)

    def _build_tool_bindings(
        regular: list[Any], library: list[Any],
    ) -> tuple[Any, Any, dict[str, Any], list[Any]]:
        """Build LLM bindings and tool map from the provided tool lists.

        The Gemini API forbids mixing built-in tools (``google_search``,
        ``google_maps``, etc.) with function-calling tools in the same
        request (returns 400 INVALID_ARGUMENT).  When both types are
        present on a Gemini vendor we bind **only** regular tools so
        that function-calling integrations always work.  Library tools
        are still forwarded to the deep-agent path where research
        subagents can use them in isolation.

        For Gemini models, AFC (Automatic Function Calling) is disabled.
        The google-genai SDK enables AFC by default, causing it to intercept
        tool call responses and attempt local execution before LangChain can
        process them.  Since LangChain tools aren't plain Python functions,
        AFC silently fails and the model returns text with no tool calls.
        """
        effective: list[Any] = regular
        is_gemini = vendor.lower() in ("gemini", "vertex_ai")

        _afc_disabled: Any = None
        if is_gemini:
            try:
                from google.genai.types import AutomaticFunctionCallingConfig
                _afc_disabled = AutomaticFunctionCallingConfig(disable=True)
            except ImportError:
                pass

        def _do_bind(tools: list[Any], choice: Any = None) -> Any:
            if choice is not None:
                bound = llm.bind_tools(tools, tool_choice=choice)
            else:
                bound = llm.bind_tools(tools)
            if _afc_disabled is not None:
                bound = bound.bind(automatic_function_calling=_afc_disabled)
            return bound

        if not (regular or library) or llm is None:
            return llm, llm, {}, effective

        if is_gemini and regular and library:
            logger.warning(
                "Agent '%s': Gemini API forbids mixing built-in tools with "
                "function calling — binding %d regular tools only (skipping "
                "%d library tools).  Library tools are forwarded to deep-agent "
                "research subagents where they can run in isolation.",
                node_name, len(regular), len(library),
            )
            bind_list = regular
        else:
            bind_list = regular + library

        if force_tool_use or (force_first_tool_call and not _is_image_model):
            with_tools = _do_bind(bind_list, forced_tool_bind_choice(vendor))
            followup = _do_bind(bind_list)
        else:
            with_tools = _do_bind(bind_list)
            followup = with_tools

        tmap: dict[str, Any] = {t.name: t for t in effective} if effective else {}
        return with_tools, followup, tmap, effective

    llm_with_tools, llm_followup, tool_map, effective_regular_tools = (
        _build_tool_bindings(regular_tools, library_tools)
    )

    is_gemini = vendor.lower() in ("gemini", "vertex_ai")
    if is_gemini and regular_tools and library_tools:
        skipped_sources = {
            k for lt in library_tools for k in lt if k in LIBRARY_TOOL_KEYS
        }
        filtered_metadata = [
            m for m in tool_metadata
            if m.get("source_tool") not in skipped_sources
        ]
        if len(filtered_metadata) != len(tool_metadata):
            logger.info(
                "Agent '%s': removing %d skipped library tool(s) from system prompt",
                node_name, len(tool_metadata) - len(filtered_metadata),
            )
            # Rebuild with filtered registry + instructions (no library tools)
            base_prompt = (
                construct_prompt_with_strategy(
                    prompt_data,
                    section_labels=AGENT_SECTION_LABELS, strategy=strategy,
                )
                if prompt_data
                else construct_prompt_with_strategy(
                    {},
                    section_labels=AGENT_SECTION_LABELS, strategy=strategy,
                )
            )
            filtered_registry = build_tool_registry(filtered_metadata)
            if filtered_registry:
                base_prompt = f"{base_prompt.rstrip()}\n\n{filtered_registry}"
            filtered_relevant = score_tool_relevance(sop_text, filtered_metadata)
            filtered_instr = build_tool_instructions(filtered_metadata, filtered_relevant)
            if filtered_instr:
                base_prompt = f"{base_prompt.rstrip()}\n\n{filtered_instr}"
            system_prompt = base_prompt
            if template_ids:
                template_section = await build_template_context(
                    template_ids, node_name, available_tool_names=all_tool_names,
                )
                if template_section:
                    system_prompt = f"{system_prompt.rstrip()}\n\n{template_section}" if system_prompt else template_section
            if config_directives:
                system_prompt = f"{system_prompt.rstrip()}\n\n{config_directives}" if system_prompt else config_directives

    library_tool_names = get_library_tool_names(library_tools)
    bound_tool_names = set(tool_map.keys()) | {
        getattr(t, "name", "")
        for t in effective_regular_tools
        if hasattr(t, "name")
    } | set(library_tool_names)

    # The deep agent's own list holds tool names or skill ids. A skill in it is guarded like any other.
    interrupt_tools = (not dry_run and (config.get("deep_agent_config") or {}).get("interrupt_tools")) or []
    deep_review = functools.partial(
        review_tool,
        guard_configs=build_guard_lookup(
            {skill_id: {"enabled": True} for skill_id in interrupt_tools}, tool_name_to_skill_id, tool_metadata,
        ) | guard_configs,
        always=interrupt_tools,
        node_name=node_name,
    )

    reviewed = {i for i, guard in ({} if dry_run else skill_approval_configs or {}).items() if guard and guard.get("enabled")}
    # A toolkit of these that was not loaded has no names, so nothing above guards its tools: it must not come back later.
    reviewed_sources = {m.get("source_tool") for m in tool_metadata if m.get("tool_id") in reviewed | set(interrupt_tools)}

    async def agent_node(state: WorkflowState) -> dict[str, Any]:
        async def run_call(call: dict[str, Any]) -> Any:
            [message] = await execute_tool_calls(
                [call], tool_map, node_name,
                activity_context=activity_manager.build_state_context(state) | {
                    "node_name": node_name,
                    "workflow_name": workflow_name,
                },
                tool_timeout=tool_timeout,
                max_tool_result_chars=max_tool_result_chars,
            )
            return message

        with once_for_its_approval():
            return await run_in_steps(functools.partial(work, state), run_call, node_name)

    async def work(
        state: WorkflowState, transcript: list[Any], queued: dict[str, Any] | None = None,
    ) -> AgentRun:
        """Let the agent go on after ``transcript``, until it is done or needs a reviewer.

        With ``queued`` it only makes this call, which had to wait for another one.
        """
        started_at = datetime.now(UTC)
        my_count = state.get("invocations", {}).get(graph_name, 0)

        if state.get("current_turn", 0) == 0 and my_count > 0:
            logger.info(
                "Agent '%s': new conversation turn detected — resetting "
                "invocation count from %d to 0",
                node_name, my_count,
            )
            my_count = 0

        messages = strip_orchestration_messages(list(state.get("messages", [])))
        normalizer.normalize_all_messages(messages)
        if tool_configs and hasattr(normalizer, "flatten_multimodal_for_tools"):
            normalizer.flatten_multimodal_for_tools(messages)

        instructions_map = state.get("agent_instructions", {})
        scoped_instruction = (
            instructions_map.get(graph_name)
            or instructions_map.get(node_name)
        )
        if not scoped_instruction:
            scoped_instruction = agent_task_description

        mode_map = state.get("agent_input_mode", {})
        effective_input_mode = (
            mode_map.get(graph_name)
            or mode_map.get(node_name)
        )
        if not effective_input_mode:
            src_ctx_map = state.get("include_source_context", {})
            legacy = src_ctx_map.get(
                graph_name, src_ctx_map.get(node_name, None),
            )
            if legacy is not None:
                effective_input_mode = "full" if legacy else "scoped"
            else:
                effective_input_mode = "full"

        if _is_image_model and effective_input_mode == "full":
            logger.info(
                "Agent '%s': image-generation model detected — overriding "
                "input_mode from 'full' to 'scoped' to prevent full "
                "conversation history from being used as the image prompt",
                node_name,
            )
            effective_input_mode = "scoped"
            last_user_query = next(
                (extract_text_content(m.content)
                 for m in reversed(messages) if isinstance(m, HumanMessage)),
                None,
            )
            # The request itself is the prompt, unless the plan has divided it into several steps of this agent.
            own_steps = [s for s in state.get("plan") or [] if normalize_node_name(s.get("agent_name", "")) == graph_name]
            if last_user_query and last_user_query != scoped_instruction and len(own_steps) < 2:
                scoped_instruction = last_user_query

        data_map = state.get("agent_data", {})
        agent_data_payload = data_map.get(graph_name) or data_map.get(node_name)

        accumulated_files = state.get("generated_files") or []
        if accumulated_files:
            already_has_files = agent_data_payload and any(
                k.startswith("attachment_") for k in agent_data_payload
            )
            if not already_has_files:
                file_data = format_generated_files_as_data(accumulated_files)
                if file_data:
                    agent_data_payload = {
                        **(agent_data_payload or {}),
                        **file_data,
                    }
                    logger.info(
                        "Agent '%s': injected %d generated-file reference(s) "
                        "from prior nodes into agent_data",
                        node_name,
                        len(accumulated_files),
                    )

        messages = build_scoped_context(
            messages,
            instruction=scoped_instruction,
            node_name=node_name,
            known_tool_names=bound_tool_names,
            normalizer=normalizer,
            agent_feedback=state.get("agent_feedback"),
            current_agent=node_name,
            invocation_count=my_count,
            agent_data=agent_data_payload,
            max_context_messages=max_context_messages,
            input_mode=effective_input_mode,
            available_tool_names=sorted(bound_tool_names) if bound_tool_names else None,
        )

        effective_prompt = append_relevant_company_context(
            system_prompt,
            state.get("soul_summary"),
        )
        effective_prompt = append_memory_context(
            effective_prompt,
            state.get("memory_context"),
        )

        if accumulated_files:
            files_block = format_generated_files_block(accumulated_files)
            if files_block:
                effective_prompt = (
                    f"{effective_prompt}\n\n{files_block}"
                    if effective_prompt
                    else files_block
                )

        trigger_ctx = state.get("trigger_context")
        if trigger_ctx:
            sender_instr = build_trigger_reply_instructions(trigger_ctx)
            if sender_instr:
                effective_prompt = (
                    f"{effective_prompt}\n\n{sender_instr}"
                    if effective_prompt
                    else sender_instr
                )

        date_ctx = build_date_context()
        effective_prompt = (
            f"{effective_prompt}\n\n{date_ctx}" if effective_prompt else date_ctx
        )

        # The steps of a plan are no loop of this agent: the supervisor and the graph limit them.
        if my_count >= max_iterations and graph_name not in steps_at_work(state):
            logger.warning("Agent '%s' reached max iterations (%d)", node_name, max_iterations)
            response = limit_note(
                f"Agent '{node_name}' reached its maximum iteration limit ({max_iterations}).", agent=node_name,
            )
            return {"result": {
                "messages": [response],
                "actions": [f"{node_name}:failure:max_iterations_reached"],
                "invocations": {graph_name: my_count + 1},
            }}

        run_tool_map = dict(tool_map)
        run_llm_with_tools = llm_with_tools
        run_llm_followup = llm_followup

        # Only a deep agent asks in the middle of its work. Others ask in ``run_in_steps`` and have a transcript.
        asked = [] if transcript else await questions_of_this_step()

        if failed_tool_sources and not run_tool_map and not library_tools and not asked:
            failed_labels = ", ".join(
                s.replace("_toolkit", "").replace("_", " ").title()
                for s in failed_tool_sources
            )
            logger.error(
                "Agent '%s': all configured tools failed to load (%s); "
                "aborting to avoid running without tools",
                node_name, failed_labels,
            )
            msg = (
                f"Agent '{node_name}' could not start because the required tools "
                f"failed to load: {failed_labels}. This is usually a temporary "
                "connection issue with the tool services. Please try again."
            )
            response = AIMessage(content=msg)
            response.additional_kwargs["agent"] = node_name
            return {"result": {
                "messages": [*transcript, response],
                "actions": [f"{node_name}:failure:tools_failed_to_load"],
                "invocations": {graph_name: my_count + 1},
                # Else the evaluator takes that of the agent's last step for this one.
                "agent_feedback": {graph_name: AgentFeedback(
                    status="failure", result_summary=msg, error_detail="tools_failed_to_load",
                ).model_dump()},
            }}

        run_guard_configs = dict(guard_configs)

        run_max_tool_rounds = max_tool_rounds

        knowledge = rag_runtime if rag_runtime and may_be_read_here(rag_runtime["thread_id"]) else None
        if knowledge:
            from app.features.tools.knowledge_store_tool import (
                create_knowledge_store_query_tool,
                KNOWLEDGE_STORE_QUERY_INSTRUCTIONS,
            )
            [ks_tool] = usable([create_knowledge_store_query_tool(knowledge)])
            run_tool_map[ks_tool.name] = ks_tool
            all_run_tools = list(run_tool_map.values())
            run_llm_with_tools, run_llm_followup, _, _ = _build_tool_bindings(
                all_run_tools, library_tools,
            )
            effective_prompt = (
                f"{effective_prompt}\n\n{KNOWLEDGE_STORE_QUERY_INSTRUCTIONS}"
                if effective_prompt
                else KNOWLEDGE_STORE_QUERY_INSTRUCTIONS
            )
            logger.info(
                "Agent '%s': injected knowledge store query tool (store='%s')",
                node_name, knowledge.get("store_name", "Unknown"),
            )

        doc_ingestion_data = data_map.get("__doc_ingestion__")
        _doc_ingestion_active = False
        if doc_ingestion_data and isinstance(doc_ingestion_data, dict):
            _di_store_id = doc_ingestion_data.get("store_id", "")
            _di_embed_model = doc_ingestion_data.get("embedding_model", "")
            if _di_store_id and _di_embed_model:
                from app.features.tools.workflow_document_tool import (
                    create_workflow_document_query_tool,
                    WORKFLOW_DOC_QUERY_INSTRUCTIONS,
                )
                _di_thread_id = doc_ingestion_data.get("thread_id")
                [wdq_tool] = usable([create_workflow_document_query_tool(
                    _di_store_id, _di_embed_model, thread_id=_di_thread_id,
                )])
                run_tool_map[wdq_tool.name] = wdq_tool
                all_run_tools = list(run_tool_map.values())
                run_llm_with_tools, run_llm_followup, _, _ = (
                    _build_tool_bindings(all_run_tools, library_tools)
                )
                effective_prompt = (
                    f"{effective_prompt}\n\n{WORKFLOW_DOC_QUERY_INSTRUCTIONS}"
                    if effective_prompt
                    else WORKFLOW_DOC_QUERY_INSTRUCTIONS
                )
                _doc_ingestion_active = True
                logger.info(
                    "Agent '%s': injected workflow document query tool "
                    "(store=%s, %d docs, %d chunks) — skipping markitdown/document-reader injection",
                    node_name,
                    _di_store_id,
                    doc_ingestion_data.get("document_count", 0),
                    doc_ingestion_data.get("chunk_count", 0),
                )

        document_ids: list[str] | None = None
        if not _doc_ingestion_active:
            document_ids = extract_document_ids(messages)
            if document_ids:
                doc_tools = usable(create_document_tools(notes_owner(state)))
                for dt in doc_tools:
                    run_tool_map[dt.name] = dt
                all_run_tools = list(run_tool_map.values())
                run_llm_with_tools, run_llm_followup, _, _ = _build_tool_bindings(
                    all_run_tools, library_tools,
                )
                effective_prompt = append_document_reading_instructions(effective_prompt)
                total_pages = extract_total_page_count(messages)
                if total_pages:
                    needed = estimate_tool_rounds_for_pages(total_pages)
                    if needed > run_max_tool_rounds:
                        logger.info(
                            "Agent '%s': boosting max_tool_rounds %d → %d for %d pages",
                            node_name, run_max_tool_rounds, needed, total_pages,
                        )
                        run_max_tool_rounds = needed
                logger.info(
                    "Agent '%s': injected document tools for %d document(s)",
                    node_name, len(document_ids),
                )

            shared_filenames = extract_shared_filenames(messages)
            if shared_filenames:
                has_markitdown = any(
                    n.startswith("markitdown_") for n in run_tool_map
                )
                if not has_markitdown and "markitdown_toolkit" not in reviewed_sources:
                    from app.features.tools.loaders.mcp import load_markitdown_toolkit
                    try:
                        md_tools = usable(await load_markitdown_toolkit({}) or [], "markitdown_toolkit")
                        if md_tools:
                            for mt in md_tools:
                                run_tool_map[mt.name] = mt
                            all_run_tools = list(run_tool_map.values())
                            run_llm_with_tools, run_llm_followup, _, _ = (
                                _build_tool_bindings(all_run_tools, library_tools)
                            )
                            has_markitdown = True
                            logger.info(
                                "Agent '%s': auto-injected markitdown toolkit for %d shared file(s)",
                                node_name, len(shared_filenames),
                            )
                    except Exception as exc:
                        logger.error(
                            "Agent '%s': failed to load markitdown toolkit: %s",
                            node_name, exc,
                        )
                if has_markitdown:
                    effective_prompt = append_markitdown_instructions(effective_prompt)
                else:
                    logger.warning(
                        "Agent '%s': shared files detected but markitdown tools unavailable; "
                        "skipping markitdown instructions",
                        node_name,
                    )

        if asked:
            missing = {ask.get("tool_name") for ask, _ in asked} - run_tool_map.keys()
            if missing and failed_tool_sources and execution_mode == "deep_agent":
                raise WorkflowBuilderError(
                    f"The tools of agent '{node_name}' could not be loaded. Please try again.", status_code=503,
                )
            if missing or execution_mode != "deep_agent":
                logger.warning("Agent '%s' cannot use the answer it waited for, nothing run", node_name)
                raise ApprovedToolGoneError()

        fallback_fns = (
            build_fallback_factories(
                _fallback_rows,
                run_tool_map=run_tool_map,
                library_tools=library_tools,
                use_library=bool(library_tools),
                pii_guard_config=pii_guard_config,
            )
            if _fallback_rows and not disable_cross_model_fallback
            else None
        )

        invoke_fn_with_fallback = functools.partial(
            invoker.invoke_with_retry,
            fallback_llm_factories=fallback_fns,
        ) if fallback_fns else invoker.invoke_with_retry

        paused = False
        try:
            async def _execute_tool_calls_with_context(
                tool_calls: list[dict[str, Any]],
                tool_map_arg: dict[str, Any],
                node_name_arg: str,
                *,
                guard_configs: dict[str, dict[str, Any]] | None = None,
            ) -> list:
                return await execute_tool_calls(
                    tool_calls,
                    tool_map_arg,
                    node_name_arg,
                    guard_configs=guard_configs,
                    can_wait=can_pause(),
                    activity_context=activity_manager.build_state_context(state) | {
                        "node_name": node_name,
                        "workflow_name": workflow_name,
                    },
                    tool_timeout=tool_timeout,
                    max_tool_result_chars=max_tool_result_chars,
                    parallel_tool_calls=parallel_tool_calls,
                )

            if queued:
                [said] = await _execute_tool_calls_with_context([queued], run_tool_map, node_name)
                paused = True
                return {"transcript": [*transcript, said]}

            if knowledge:
                messages = await prepend_rag_context(messages, knowledge, node_name)

            await _log_agent_event(state, "node_started")
            await _log_agent_event(
                state,
                "llm_request",
                model_name=configured_model_name,
            )
            await _publish_status("thinking")

            mode = execution_mode
            if transcript:
                mode = "solo"
                if execution_mode in _GO_ON:
                    transcript = [*transcript, HumanMessage(content=_GO_ON[execution_mode])]

            if mode == "plan_execute":
                new_messages, status, pending_guard = await run_plan_execute(
                    messages=messages,
                    system_prompt=effective_prompt or "",
                    llm=llm,
                    llm_with_tools=run_llm_with_tools,
                    llm_followup=run_llm_followup,
                    tool_map=run_tool_map,
                    node_name=node_name,
                    max_plan_steps=max_plan_steps,
                    guard_configs=run_guard_configs,
                    execute_tool_calls_fn=_execute_tool_calls_with_context,
                    normalize_content_fn=normalizer.normalize_ai_message,
                    has_tool_calls_fn=_has_tool_calls,
                    invoke_fn=invoke_fn_with_fallback,
                    GuardApprovalRequired=GuardApprovalRequired,
                    tool_name_to_skill_id=tool_name_to_skill_id,
                    tool_metadata=tool_metadata,
                )
            elif mode == "crew":
                new_messages, status, pending_guard = await run_crew(
                    messages=messages,
                    system_prompt=effective_prompt or "",
                    llm=llm,
                    llm_with_tools=run_llm_with_tools,
                    llm_followup=run_llm_followup,
                    tool_map=run_tool_map,
                    tool_name_to_skill_id=tool_name_to_skill_id,
                    node_name=node_name,
                    crew_config=crew_config,
                    guard_configs=run_guard_configs,
                    execute_tool_calls_fn=_execute_tool_calls_with_context,
                    normalize_content_fn=normalizer.normalize_ai_message,
                    has_tool_calls_fn=_has_tool_calls,
                    invoke_fn=invoke_fn_with_fallback,
                    GuardApprovalRequired=GuardApprovalRequired,
                )
            elif mode == "debate":
                new_messages, status, pending_guard = await run_debate(
                    messages=messages,
                    system_prompt=effective_prompt or "",
                    llm=llm,
                    node_name=node_name,
                    debate_config=debate_config,
                )
            elif mode == "code_exec":
                new_messages, status, pending_guard = await run_code_exec(
                    messages=messages,
                    system_prompt=effective_prompt or "",
                    llm=llm,
                    node_name=node_name,
                    code_exec_config=code_exec_config,
                )
            elif mode == "deep_agent":
                new_messages, status, pending_guard = await run_deep_agent(
                    messages=messages,
                    system_prompt=effective_prompt or "",
                    llm=llm,
                    tool_map=run_tool_map,
                    library_tools=library_tools,
                    node_name=node_name,
                    deep_config=config.get("deep_agent_config") or {},
                    llm_config=llm_config,
                    review_tool=functools.partial(
                        deep_review, can_wait=can_pause(), reviews=Reviews(asked),
                        max_rejections=run_max_tool_rounds,
                    ),
                    workflow_id=state.get("workflow_id", ""),
                    org_id="default",
                    user_message=extract_text_content(
                        messages[-1].content if messages else "",
                    ),
                    tool_instructions=_tool_instructions,
                )
            else:
                # Adaptive planning: generate a plan for complex tasks
                _user_msg_text = extract_text_content(
                    messages[-1].content if messages else "",
                )
                _plan_steps: list[str] | None = None
                if run_tool_map and not _is_image_model and not transcript:
                    try:
                        _plan_steps = await maybe_plan(
                            user_message=_user_msg_text,
                            system_prompt=effective_prompt or "",
                            llm=llm,
                            tool_map=run_tool_map,
                            tool_metadata=tool_metadata,
                        )
                    except Exception as _plan_exc:
                        logger.warning(
                            "Agent '%s' adaptive planner failed: %s",
                            node_name, _plan_exc,
                        )

                _solo_prompt = effective_prompt or ""
                if _plan_steps:
                    plan_section = build_plan_context(_plan_steps)
                    _solo_prompt = f"{_solo_prompt.rstrip()}\n\n{plan_section}" if _solo_prompt else plan_section

                if _solo_prompt:
                    messages = [SystemMessage(content=_solo_prompt)] + messages

                new_messages, status, pending_guard = await run_solo(
                    messages=messages,
                    llm_with_tools=run_llm_with_tools,
                    llm_followup=run_llm_followup,
                    tool_map=run_tool_map,
                    node_name=node_name,
                    guard_configs=run_guard_configs,
                    publish_status=_publish_status,
                    execute_tool_calls_fn=_execute_tool_calls_with_context,
                    invoker=invoker,
                    normalizer=normalizer,
                    max_tool_rounds=run_max_tool_rounds,
                    max_llm_retries=max_llm_retries,
                    fallback_llm_factories=fallback_fns,
                    is_image_model=_is_image_model,
                    tool_name_to_skill_id=tool_name_to_skill_id,
                    tool_metadata=tool_metadata,
                    injected_sources=set(relevant_sources),
                    transcript=transcript,
                )

                # Output validation: retry if the output is incomplete
                if (
                    status == "success"
                    and not pending_guard
                    and run_tool_map
                    and not _is_image_model
                    and not any(is_rejected(m) for m in new_messages)
                ):
                    _last_ai = next(
                        (m for m in reversed(new_messages) if isinstance(m, AIMessage)),
                        None,
                    )
                    _agent_output = extract_text_content(
                        _last_ai.content if _last_ai else "",
                    )
                    for _val_attempt in range(retries_in(transcript, "output"), MAX_VALIDATION_RETRIES):
                        validation = await validate_output(
                            original_request=_user_msg_text,
                            agent_output=_agent_output,
                            new_messages=new_messages,
                            tool_map=run_tool_map,
                            llm=llm if _val_attempt == 0 else None,
                        )
                        if validation.is_complete:
                            break

                        logger.info(
                            "Agent '%s' output validation failed (attempt %d/%d): %s",
                            node_name, _val_attempt + 1,
                            MAX_VALIDATION_RETRIES,
                            validation.missing_actions,
                        )
                        retry_msg = second_attempt("output", validation.retry_prompt)
                        full_retry = messages + new_messages + [retry_msg]
                        try:
                            retry_resp = await invoker.invoke_with_retry(
                                run_llm_with_tools, full_retry,
                                node_name=node_name,
                                fallback_llm_factories=fallback_fns,
                                available_tool_names=list(run_tool_map.keys()),
                            )
                            retry_resp = normalizer.normalize_ai_message(retry_resp)
                            new_messages.append(retry_msg)
                            new_messages.append(retry_resp)

                            from app.utils.llm_compat.shared import has_tool_calls as _htc
                            if _htc(retry_resp):
                                tool_results = await _execute_tool_calls_with_context(
                                    retry_resp.tool_calls,
                                    run_tool_map,
                                    node_name,
                                    guard_configs=run_guard_configs,
                                )
                                new_messages.extend(tool_results)
                                post_tool = await invoker.invoke_with_retry(
                                    run_llm_followup,
                                    messages + new_messages,
                                    node_name=node_name,
                                    fallback_llm_factories=fallback_fns,
                                    available_tool_names=list(run_tool_map.keys()),
                                )
                                post_tool = normalizer.normalize_ai_message(post_tool)
                                new_messages.append(post_tool)
                                _agent_output = extract_text_content(post_tool.content)
                            else:
                                _agent_output = extract_text_content(retry_resp.content)
                        except GuardApprovalRequired as ga:
                            new_messages.extend(ga.results)
                            pending_guard = ga.waiting
                            break
                        except Exception as _val_exc:
                            logger.warning(
                                "Agent '%s' validation retry failed: %s",
                                node_name, _val_exc,
                            )
                            break

            if pending_guard:
                paused = True
                await _publish_status("idle", "waiting for a reviewer")
                return {"transcript": new_messages, "waiting": pending_guard}

            final_msg = new_messages[-1]
            if isinstance(final_msg, AIMessage):
                final_msg.additional_kwargs["agent"] = node_name

            usage = await activity_manager.extract_usage_details(
                final_msg if isinstance(final_msg, AIMessage) else None,
                configured_vendor_name,
                configured_model_name,
                fallback_vendor_name=vendor,
            )
            await _log_agent_event(
                state,
                "llm_response",
                model_name=usage["model_name"],
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                total_tokens=usage["total_tokens"],
                prompt_tokens_cost=usage["prompt_tokens_cost"],
                completion_tokens_cost=usage["completion_tokens_cost"],
                total_cost=usage["total_cost"],
            )

            await _publish_status("idle")

            task_satisfied = True
            task_judge_reason = ""
            _judge_status = "evaluated"

            validation_task = scoped_instruction or agent_task_description
            if (
                task_validation_enabled
                and status == "success"
                and validation_task
                and not any(is_rejected(m) for m in new_messages)
            ):
                task_satisfied, task_judge_reason, new_messages, status, _judge_status, pending_guard = (
                    await validate_and_retry(
                        scoped_instruction=validation_task,
                        new_messages=new_messages,
                        status=status,
                        original_messages=messages,
                        effective_prompt=effective_prompt or "",
                        execution_mode=execution_mode,
                        node_name=node_name,
                        tool_map=run_tool_map,
                        llm=llm,
                        llm_with_tools=run_llm_with_tools,
                        llm_followup=run_llm_followup,
                        guard_configs=run_guard_configs,
                        max_retries=max_task_retries - retries_in(transcript, "task"),
                        max_tool_rounds=run_max_tool_rounds,
                        max_llm_retries=max_llm_retries,
                        publish_status=_publish_status,
                        execute_tool_calls_fn=_execute_tool_calls_with_context,
                        invoker=invoker,
                        normalizer=normalizer,
                        state=state,
                        log_event=_log_agent_event,
                        fallback_llm_factories=fallback_fns,
                        plan_config={
                            "max_plan_steps": max_plan_steps,
                            "crew_config": crew_config,
                            "debate_config": debate_config,
                            "code_exec_config": code_exec_config,
                            "tool_name_to_skill_id": tool_name_to_skill_id,
                            "deep_agent_config": config.get("deep_agent_config") or {},
                            "llm_config": llm_config,
                            "review_tool": functools.partial(
                                deep_review, can_wait=False, reviews=Reviews([]), max_rejections=0,
                            ),
                        },
                        library_tool_names=library_tool_names,
                    )
                )
                if pending_guard:
                    paused = True
                    return {"transcript": new_messages, "waiting": pending_guard}

            for msg in new_messages:
                if isinstance(msg, AIMessage) and not (msg.additional_kwargs or {}).get("agent"):
                    msg.additional_kwargs["agent"] = node_name

            available_tool_names = sorted(
                set(run_tool_map.keys()) | set(library_tool_names)
            )
            try:
                feedback = await build_agent_feedback(
                    new_messages, status,
                    summary_max_len=summary_max_len,
                    task_satisfied=task_satisfied,
                    task_judge_reason=task_judge_reason,
                    tools_available=available_tool_names,
                    judge_status=_judge_status,
                )
            except asyncio.CancelledError:
                logger.info("Agent '%s': feedback build cancelled, using minimal fallback", node_name)
                feedback = AgentFeedback(
                    status="success" if status.startswith("success") else "failure",
                    result_summary="",
                    data_collected=[],
                    clarification_needed="",
                    error_detail="",
                    tools_available=available_tool_names,
                    tools_used=[],
                    continuation_needed=False,
                    next_step_hint="",
                    task_satisfied=task_satisfied,
                    task_judge_reason=task_judge_reason,
                    judge_status=_judge_status,
                )
            generated_files = extract_generated_files(new_messages)
            result: dict[str, Any] = {
                "messages": new_messages,
                "actions": [f"{node_name}:{status}"],
                "invocations": {graph_name: my_count + 1},
                "agent_feedback": {graph_name: feedback.model_dump()},
                "generated_files": generated_files,
            }

            finished_at = datetime.now(UTC)
            elapsed = (finished_at - started_at).total_seconds()
            logger.info("Agent '%s' node completed in %.1fs", node_name, elapsed)

            await _log_agent_event(
                state,
                "node_completed",
                model_name=usage["model_name"],
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                total_tokens=usage["total_tokens"],
                prompt_tokens_cost=usage["prompt_tokens_cost"],
                completion_tokens_cost=usage["completion_tokens_cost"],
                total_cost=usage["total_cost"],
                started_at=started_at,
                finished_at=finished_at,
            )

            return {"result": result}
        except GraphBubbleUp:  # a deep agent's tool asks a reviewer
            paused = True
            await _publish_status("idle", "waiting for a reviewer")
            raise
        finally:
            # While paused, the rest of the run still reads them. A suite of the simulator runs again with them.
            if document_ids and not paused and not dry_run:
                if state.get("workflow_id") and not state.get("agent_id"):
                    clear_scratchpad_only(notes_owner(state))  # the run deletes them at its end
                else:
                    await cleanup_document_resources(document_ids, notes_owner(state))

    return agent_node
