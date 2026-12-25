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

This module builds an agent once and leads it through each run. What a run
starts from is in ``run_input`` and ``run_tools``, its modes in ``modes``, the
checks of its answer in ``output_validator`` and ``validation``, and what
others see of it in ``reporting``.
"""

import functools
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Callable

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphBubbleUp

from app.features.claims.check import add_to_material, material_of_run
from app.features.guardrails.pii_guardrails import holds_back_images
from app.features.skills.for_agents import READ_SKILL
from app.features.templates import for_media
from app.features.tracing.tracing_projects import private_scope
from app.features.workflow import video_jobs
from app.features.workflow.agent_text import is_failed_text, is_incomplete, links_left_out, not_made, said_by_agent
from app.features.workflow.live_status import agent_at_work, tell
from app.features.workflow.llm_provider import fallback_models, makes_videos, model_in_use
from app.features.workflow.memory_retriever import memories_for
from app.features.workflow.pause_gate import questions_of_this_step
from app.features.workflow.tool_relevance import score_tool_relevance
from app.graph.nodes.node_utils import resolve_fallback_llm_rows, steps_at_work
from app.graph.state import IN_APP, WorkflowState
from app.utils.actions_begun import CHECK_FIRST
from app.utils.config import get_env_bool
from app.utils.errors import ApprovedToolGoneError, WorkflowBuilderError
from app.utils.image_upload import is_paid_already
from app.utils.llm_compat import adapter_for
from app.utils.llm_compat.shared import joined_content
from app.utils.logger import get_logger
from app.utils.run_thread import thread_of_files
from app.utils.tool_outcome import missing_notices, with_notices, without_try_again, writes_by_outcome

from . import begun_actions
from .agent_tools import AgentModel, AgentTools, BoundModel, load_agent_tools
from .attempts import retries_in
from .base_prompt import build_base_prompt
from .cut_off import goes_on, is_unfinished, mark_unfinished, perhaps_done, steps_before
from .documents import cleanup_document_resources, clear_scratchpad_only, notes_owner
from .llm_setup import build_llm, with_images
from .manuals import Manuals, manuals_of
from .modes import (
    WITHOUT_TOOLS,
    AgentWork,
    FirstAttempt,
    Outcome,
    mode_after_a_pause,
    run_mode,
    with_solo_prompt,
    works_in_parts,
)
from .output_validator import complete_the_answer
from .rag import load_rag_config, prepend_rag_context
from .reporting import (
    OUTCOME_UNKNOWN,
    Reporter,
    Verdict,
    feedback_of,
    limit_result,
    log_the_end,
    no_tools_result,
    reporter_of,
    result_of,
)
from .reviewed_calls import AgentRun, is_rejected, not_run, once_it_has_acted, run_in_steps
from .run_input import RunInput, can_go_on, read_input, request_of, with_whole_documents
from .run_tools import approved_call, tool_caller, tools_for_run
from .schema_utils import GuardApprovalRequired
from .settings import AgentSettings, read_settings
from .templates import build_template_context
from .triggers import has_explicit_recipients
from .validation import validate_and_retry

logger = get_logger(__name__)


@dataclass(frozen=True)
class _Agent:
    """What is built once and used in each run. Only this module knows all of it."""

    settings: AgentSettings
    reporter: Reporter
    tools: AgentTools
    model: AgentModel
    bound: BoundModel  # the model with the agent's own tools
    fallback_rows: list[dict[str, Any]] = field(repr=False)  # hold the keys of other models
    prompt: str = field(repr=False)
    manuals: Manuals
    rag_runtime: dict[str, Any] | None


async def create_agent_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that executes an agent within the graph."""
    built = await _build(config)
    equipped: dict[tuple[str, str, bool], _Agent] = {}  # by person, conversation and whether they are there: a loop visits the agent again

    async def agent_node(state: WorkflowState) -> dict[str, Any]:
        agent = await _for_run(built, state, equipped) if built.tools.per_user else built
        settings = agent.settings
        tool_names = {getattr(t, "name", "") for t in agent.tools.tools if hasattr(t, "name")}
        # For each run: an agent can live for days, and the shared folder does not keep the files of its templates so long.
        artifacts = await for_media.load(config) if settings.makes_media and settings.template_ids else None
        if artifacts and holds_back_images(settings.pii_guard_config):  # they go beside the messages, where the guard does not look
            artifacts.hold_back_images()
        documents = settings.template_ids if not artifacts else [] if settings.only_draws else artifacts.documents
        templates = documents and await build_template_context(documents, settings.node_name, available_tool_names=tool_names)
        if artifacts and not makes_videos(settings.llm_config):  # ``video_jobs`` puts them into the order
            templates = "\n\n".join(filter(None, [templates, artifacts.colours]))

        conversation = state.get("messages", [])
        begun: list[dict[str, Any]] = []
        written_down: AbstractContextManager[None] = nullcontext()
        if can_go_on(state, settings) and goes_on(conversation, state["agent_id"]):
            thread_id = notes_owner(state)
            begun = await begun_actions.of(thread_id)
            written_down = begun_actions.written_down(thread_id, len(conversation))

        async def run_call(call: dict[str, Any], transcript: list[Any]) -> Any:
            given = read_input(state, settings, agent.prompt, templates or "", list(agent.bound.tool_map))
            with _material(agent, state, templates or "", given, transcript):
                return await approved_call(state, settings, agent.bound.tool_map)(call)

        with (
            once_it_has_acted(), memories_for(state.get("agent_id"), config.get("extra_skills") or ()),
            agent_at_work(settings.node_name, settings.pii_guard_config), written_down, video_jobs.works_for(state),
            for_media.at_work(artifacts), private_scope(agent.tools.reads_accounts),
        ):
            try:
                return await run_in_steps(
                    functools.partial(_work, agent, state, templates or "", begun), run_call, settings.node_name,
                )
            except GraphBubbleUp:  # it waits for a reviewer, and has said so
                raise
            except BaseException:  # also when the run is stopped
                await agent.reporter.status("idle")
                raise

    return agent_node


async def _for_run(built: _Agent, state: WorkflowState, equipped: dict[tuple[str, str, bool], _Agent]) -> _Agent:
    """``built`` with the tools of whom this run acts for. A compiled workflow serves everybody, and a tool that signs in
    per person must use the account of this run. The model and the other tools stay those of ``built``."""
    key = (state.get("requester_user_id") or "", state.get("thread_id") or "", bool(state.get("channel_type")))
    if key not in equipped:
        tools = await load_agent_tools(
            built.settings, user_id=key[0], somebody_there=key[2], reuse=built.tools.reuse,
        )
        agent = replace(built, **_made_of(built.settings, built.model, tools))
        if any(m.get("not_configured") for m in tools.metadata):  # they may connect it and go on in this conversation
            return agent
        if len(equipped) >= _EQUIPPED_KEPT:
            equipped.pop(next(iter(equipped)))
        equipped[key] = agent
    return equipped[key]


_EQUIPPED_KEPT = 64  # shortcut: the oldest goes first, whatever its age; a run longer than 64 others loads its tools again


def _made_of(settings: AgentSettings, model: AgentModel, tools: AgentTools) -> dict[str, Any]:
    """What an agent makes of its tools: the bound model, the prompt and the manuals."""
    sop = settings.prompt_data.get("task", "") if settings.prompt_data else ""
    relevant_sources = score_tool_relevance(sop, tools.metadata)
    return {
        "tools": tools, "bound": model.bind(tools.tools), "prompt": build_base_prompt(settings, tools.metadata, relevant_sources),
        "manuals": manuals_of(tools.metadata, tools.skill_ids, relevant_sources),
    }


async def _build(config: dict[str, Any]) -> _Agent:
    llm_config = await model_in_use(config.get("llm_config"), may_make_media=True)
    settings = read_settings(config, llm_config)
    llm = await build_llm(
        llm_config,
        pii_guard_config=settings.pii_guard_config,
        makes_media=settings.makes_media,
    )
    only_draws = getattr(llm, "only_draws", False) is True
    if only_draws:  # it reads no answers of tools or colleagues, and each time that it is asked is one more image to pay
        settings = replace(
            settings, only_draws=True, execution_mode="solo", skills=[], library_skills=[], tools_optional=True,
            task_validation_enabled=False,
        )
    rag_runtime = None if only_draws else await load_rag_config(config.get("rag_config"))
    adapter = adapter_for(llm_config)
    tools = await load_agent_tools(settings, user_id="")  # nobody yet: each run equips its own per-user tools
    # A chat model could only say that it cannot draw, in the place of why no image was made.
    fallback_rows = [] if only_draws else await resolve_fallback_llm_rows(
        node_name=settings.node_name,
        exclude_vendor=settings.vendor_name,
        exclude_name=settings.model_name,
    )
    force_first_tool_call = get_env_bool("FORCE_FIRST_TOOL_CALL", True) and not settings.tools_optional
    model = AgentModel(
        llm=llm,
        adapter=adapter,
        must_call=has_explicit_recipients(settings.tool_configs)
        or (force_first_tool_call and not settings.makes_media),
    )
    return _Agent(
        settings=settings,
        reporter=reporter_of(config, settings),
        model=model,
        fallback_rows=fallback_rows or [],
        rag_runtime=rag_runtime,
        **_made_of(settings, model, tools),
    )


async def _work(
    agent: _Agent, state: WorkflowState, templates: str, begun: list[dict[str, Any]], transcript: list[Any],
    queued: dict[str, Any] | None = None,
) -> AgentRun:
    """Let the agent go on after ``transcript``, until it is done or needs a reviewer. Then it says so.

    With ``queued`` it only makes this call, which had to wait for another one. Meanwhile its tool may have got
    a guard, and the agent other tools than whoever made the call: then it is asked about, or not made.
    """
    settings = agent.settings
    given = read_input(state, settings, agent.prompt, templates, list(agent.bound.tool_map), begun)

    # The steps of a plan are no loop of this agent: the supervisor and the graph limit them.
    if given.count >= settings.max_iterations and settings.graph_name not in steps_at_work(state):
        return {"result": limit_result(given.count, settings)}

    try:
        with _material(agent, state, templates, given, transcript):
            done = await _work_on(agent, state, given, transcript, queued)
    except GraphBubbleUp:  # a deep agent's tool asks a reviewer
        await agent.reporter.waits()
        raise
    if done.get("waiting"):
        await agent.reporter.waits()
    elif "result" in done:
        await agent.reporter.status("idle")
    return done


def _material(
    agent: _Agent, state: WorkflowState, templates: str, given: RunInput, transcript: list[Any],
) -> AbstractContextManager[None]:
    """What the documents that the agent writes are compared with. Its own words are no support for them."""
    settings = agent.settings
    prompt = settings.prompt_data or {}
    return material_of_run(
        None if settings.makes_media else agent.model.llm,
        [*given.messages, *(m for m in transcript if isinstance(m, ToolMessage))],
        given.instruction, prompt.get("role"), prompt.get("task"), prompt.get("constraints"),
        templates, state.get("soul_summary"), state.get("memory_context"),
    )


async def _work_on(
    agent: _Agent, state: WorkflowState, given: RunInput, transcript: list[Any], queued: dict[str, Any] | None,
) -> AgentRun:
    """What ``_work`` does when the agent may still work."""
    settings = agent.settings
    started_at = datetime.now(UTC)
    # Only a deep agent asks in the middle of its work. Others ask in ``run_in_steps`` and have a transcript.
    asked = [] if transcript else await questions_of_this_step()
    tools = await tools_for_run(
        state, given.messages, given.prompt, transcript=transcript,
        settings=settings, own=agent.tools, model=agent.model, bound=agent.bound, rag_runtime=agent.rag_runtime,
    )
    needs_tools = settings.execution_mode not in WITHOUT_TOOLS
    # Skills are no tools to work with: with only them, the agent would claim what it cannot do.
    if agent.tools.missing and needs_tools and not set(tools.tool_map) - {READ_SKILL} and not asked:
        result = no_tools_result([name for _, name in agent.tools.missing], transcript, given.count, settings)
        if steps_before(given.messages):
            mark_unfinished(result["messages"], state["agent_id"], settings.llm_config, given.messages, failed=True)
        return {"result": result}

    messages = given.messages
    if not needs_tools:
        messages = await with_whole_documents(messages, state)
    request_text = request_of(messages, agent.model.adapter, list(tools.tool_map))
    _check_the_question(asked, tools.tool_map, agent)
    work = AgentWork(
        settings=settings,
        adapter=agent.model.adapter,
        prompt=tools.prompt or "",
        llm=agent.model.llm,
        llm_with_tools=tools.bound.llm_with_tools,
        llm_followup=tools.bound.llm_followup,
        fallbacks=fallback_models(
            agent.fallback_rows, list(tools.tool_map.values()), pii_guard_config=settings.pii_guard_config,
        ),
        tool_map=tools.tool_map,
        guard_configs=agent.tools.guard_configs,
        max_tool_rounds=tools.max_tool_rounds,
        finish_after=tools.finish_after,
        manuals=agent.manuals,
        skill_ids=agent.tools.skill_ids,
        call_tools=tool_caller(state, settings),
        publish_status=agent.reporter.status,
        deep_review=agent.tools.deep_review,
        in_app=state.get("channel_type") == IN_APP,
        can_go_on=can_go_on(state, settings),
    )

    paused = bool(steps_before(given.messages))  # when it breaks off, the next turn goes on from them too
    try:
        if queued:
            paused = True
            return await _make_queued_call(queued, transcript, work)

        if tools.knowledge:
            messages = await prepend_rag_context(
                messages, tools.knowledge, settings.node_name, settings.pii_guard_config,
            )
            add_to_material(messages)
        if settings.makes_media and not settings.only_draws:
            messages = await with_images(messages, settings.llm_config)
        messages, (said, status, waiting) = await _first_attempt(
            agent, state, messages, work, request_text=request_text, transcript=transcript, asked=asked,
        )
        if waiting:
            paused = True
            return {"transcript": said, "waiting": waiting}

        done = await _judge_and_report(
            agent, state, work, given.instruction, messages, said, status,
            transcript=transcript, count=given.count, started_at=started_at,
        )
        paused = "waiting" in done or is_unfinished(done["result"]["messages"])
        return done
    except GraphBubbleUp:  # a deep agent's tool asks a reviewer
        paused = True
        raise
    finally:
        # While paused, the rest of the run still reads them, and after a limit the next turn. A suite of the simulator runs
        # again with them.
        if tools.document_ids and not paused and not settings.dry_run:
            if state.get("workflow_id") and not state.get("agent_id"):
                clear_scratchpad_only(notes_owner(state))  # the run deletes them at its end
            else:
                await cleanup_document_resources(tools.document_ids, notes_owner(state))


def _check_the_question(asked: list[Any], tool_map: dict[str, Any], agent: _Agent) -> None:
    """Raises when the agent cannot use the answer to what it had ``asked``."""
    if not asked:
        return
    node_name, mode = agent.settings.node_name, agent.settings.execution_mode
    missing = {ask.get("tool_name") for ask, _ in asked} - tool_map.keys()
    if missing and agent.tools.missing and mode == "deep_agent":
        raise WorkflowBuilderError(
            f"The tools of agent '{node_name}' could not be loaded. Please try again.", status_code=503,
        )
    if missing or mode != "deep_agent":
        logger.warning("Agent '%s' cannot use the answer it waited for, nothing run", node_name)
        raise ApprovedToolGoneError()


async def _make_queued_call(queued: dict[str, Any], transcript: list[Any], work: AgentWork) -> AgentRun:
    """Make this call with the tools and the guards of now."""
    call = queued["call"]
    if "tools" not in queued:  # stored by an older version, which did not check who may use the tool
        return {"transcript": [*transcript, not_run(
            call, f"'{call.get('name', '')}' was not run. Call it again if it is still needed.",
        )]}
    its_tools = {name: tool for name, tool in work.tool_map.items() if name in queued["tools"]}
    try:
        [said] = await work.call_tools(
            [call], its_tools, work.settings.node_name, guard_configs=work.guard_configs,
        )
    except GuardApprovalRequired as ga:
        return {"transcript": transcript, "waiting": ga.waiting}
    return {"transcript": [*transcript, said]}


async def _first_attempt(
    agent: _Agent,
    state: WorkflowState,
    messages: list[Any],
    work: AgentWork,
    *,
    request_text: str,
    transcript: list[Any],
    asked: list[Any],
) -> tuple[list[Any], Outcome]:
    """What the agent was given in the end, and what came of it."""
    settings, reporter = agent.settings, agent.reporter
    await reporter.log(state, "node_started")
    await reporter.log(state, "llm_request", model_name=settings.model_name)
    await reporter.status("thinking")

    mode, transcript = mode_after_a_pause(settings.execution_mode, transcript)
    first = FirstAttempt(
        request_text=request_text,
        workflow_id=state.get("workflow_id", ""),
        tool_metadata=agent.tools.metadata,
        transcript=transcript,
        asked=asked,
    )
    if works_in_parts(mode):
        return messages, await run_mode(mode, messages, work, first)

    messages = await with_solo_prompt(messages, work, first)
    tell("thinking")  # it may have made a plan for itself
    said, status, waiting = await run_mode(mode, messages, work, first)
    if status == "success" and not waiting:
        said, status, waiting = await complete_the_answer(
            messages, said, transcript=transcript, request_text=request_text, work=work,
        )
    return messages, (said, status, waiting)


async def _judge_and_report(
    agent: _Agent,
    state: WorkflowState,
    work: AgentWork,
    instruction: str,
    messages: list[Any],
    said: list[Any],
    status: str,
    *,
    transcript: list[Any],
    count: int,
    started_at: datetime,
) -> AgentRun:
    """Tell what the agent has done, and let the judge send it back to its task. Then it may have to wait too."""
    settings, reporter = agent.settings, agent.reporter
    final_msg = said[-1]
    if isinstance(final_msg, AIMessage):
        final_msg.additional_kwargs["agent"] = settings.node_name

    verdict = Verdict()
    task = instruction or settings.task_description
    if (
        settings.task_validation_enabled
        and status == "success"
        and task
        and not any(is_rejected(m) for m in said)
    ):
        satisfied, reason, said, status, judge_status, waiting = await validate_and_retry(
            scoped_instruction=task,
            new_messages=said,
            status=status,
            original_messages=messages,
            work=work,
            max_retries=settings.max_task_retries - retries_in(transcript, "task"),
            state=state,
            log_event=reporter.log,
        )
        if waiting:
            return {"transcript": said, "waiting": waiting}
        verdict = Verdict(satisfied, reason, judge_status)

    if work.can_go_on:
        text = said_by_agent(said[-1])
        failed = status.startswith("failure") and (not text or is_failed_text(text))
        mark_unfinished(said, state["agent_id"], settings.llm_config, messages, failed=failed)

    if writes_by_outcome(said)[1] and status.startswith("success"):
        status = OUTCOME_UNKNOWN  # also in the place of success:partial: nobody is to go on before it is checked
    done, unknown = writes_by_outcome(said, to_tell=True)
    earlier = [] if is_unfinished(said) else perhaps_done(messages, said)  # no later turn is told of them, so the answer says it
    unknown += earlier
    if done or unknown:
        # What reads JSON takes no other text. The feedback tells it.
        said = _tell_the_person(said, [] if settings.output_format == "json" else unknown)

    if status.startswith("success") and (missing := not_made(said)):
        if status == "success":
            status = "success:partial"
        if settings.output_format != "json":
            said = _with_line(said, missing)

    if works_in_parts(settings.execution_mode) and settings.output_format != "json" and (links := links_left_out(said, _delivered(said, state))):
        said = _with_line(said, links)  # whoever puts the parts together can leave one out

    for msg in said:
        if isinstance(msg, AIMessage) and not (msg.additional_kwargs or {}).get("agent"):
            msg.additional_kwargs["agent"] = settings.node_name

    feedback = await feedback_of(said, status, verdict, sorted(work.tool_map), settings)
    feedback.outcome_unknown.extend(earlier)  # by it the chat shows the notices
    if status.startswith("failure") and is_paid_already(said_by_agent(said[-1])):
        feedback.outcome_unknown.append("video_generation" if makes_videos(settings.llm_config) else "image_generation")  # so that neither an evaluator nor the supervisor orders it again
    result = result_of(said, status, feedback, count, settings)
    await log_the_end(reporter, state, started_at)
    return {"result": result}


def _delivered(said: list[Any], state: WorkflowState) -> set[str]:
    """The addresses of the files that the chat of this agent shows beside the answer. A plan and a channel have only its text."""
    from app.features.workflow import made_files  # which needs this package

    if not state.get("agent_id") or state.get("waits_for") or state.get("channel_type") != IN_APP:
        return set()
    return {file["file_url"] for file in made_files.from_results(said, thread_of_files())}


def _with_line(said: list[Any], line: str) -> list[Any]:
    """These messages with ``line`` at the end of the answer."""
    at = next((i for i in reversed(range(len(said))) if said_by_agent(said[i])), None)
    if at is None:
        return [*said, AIMessage(content=line)]
    return [*said[:at], said[at].model_copy(update={"content": joined_content(said[at].content, line)}), *said[at + 1:]]


def _tell_the_person(said: list[Any], unknown: list[str]) -> list[Any]:
    """These messages of an agent that has, or may have, written something, with what nobody knows at the end of the answer.

    When the answer only says that it failed, it must not say to try again.
    """
    at = next((i for i in reversed(range(len(said))) if said_by_agent(said[i])), None)
    if at is None:
        return [*said, AIMessage(content=with_notices("", unknown))] if unknown else said
    text = said_by_agent(said[at])
    if is_failed_text(text):
        text = without_try_again(text)
        content: Any = with_notices(text, unknown) if unknown else f"{text} {CHECK_FIRST}"
    elif is_incomplete(text) and not unknown:
        content = joined_content(said[at].content, CHECK_FIRST)
    elif missing := missing_notices(text, unknown):
        content = joined_content(said[at].content, missing)
    else:
        return said
    return [*said[:at], said[at].model_copy(update={"content": content}), *said[at + 1:]]
