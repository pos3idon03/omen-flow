"""What an agent works on in one run: its task, what it sees of the conversation, and its prompt."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage

from app.features.workflow.agent_text import APP_NOTE, IF_NOT_GIVEN, NO_ORDERS, quoted
from app.features.workflow.prompt_builder import build_date_context
from app.features.workflow.soul_context import append_memory_context, append_relevant_company_context
from app.graph.nodes.node_utils import normalize_node_name, steps_at_work, task_of
from app.graph.state import WorkflowState, get_completed_steps
from app.utils.llm_compat import VendorAdapter
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

from .base_prompt import with_section
from .context import build_scoped_context, strip_orchestration_messages, unanswered
from .cut_off import with_steps_before
from .documents import attached_documents, whole_documents
from .drawing import what_to_draw
from .modes import works_in_parts
from .schema_utils import format_generated_files_as_data, format_generated_files_block
from .settings import AgentSettings, of_this_agent
from .triggers import build_trigger_reply_instructions

logger = get_logger(__name__)

_TASK_CHARS = 150  # of each step of the plan, for the agents of the others


@dataclass(frozen=True)
class RunInput:
    count: int  # how often the agent has worked on this request
    instruction: str
    messages: list[Any]
    prompt: str


def read_input(
    state: WorkflowState, settings: AgentSettings, base_prompt: str, templates: str, tool_names: list[str],
    begun: Sequence[dict[str, Any]] = (),
) -> RunInput:
    """``begun`` are the actions that turns of this conversation have begun, see ``begun_actions``."""
    count = _count_in_this_turn(state, settings)
    messages = strip_orchestration_messages(list(state.get("messages", [])))
    instruction, input_mode = _task_and_input_mode(state, messages, settings)
    if settings.only_draws:
        mode = _input_mode(state, settings)
        own = of_this_agent(state.get("agent_instructions", {}), settings) or settings.task_description
        return RunInput(count, instruction, [HumanMessage(what_to_draw(state, messages, own, mode, settings, templates))], base_prompt)
    # An image model would draw the other steps too.
    others = "" if settings.makes_media or input_mode == "prompt_only" else _other_steps(state, settings)
    messages = build_scoped_context(
        messages,
        instruction=instruction + others,
        node_name=settings.node_name,
        agent_feedback=state.get("agent_feedback"),
        current_agent=settings.node_name,
        invocation_count=count,
        agent_data=_agent_data(state, settings),
        max_context_messages=settings.max_context_messages,
        input_mode=input_mode,
        available_tool_names=sorted(tool_names) if tool_names and not settings.tools_optional else None,
    )
    if input_mode == "full" and can_go_on(state, settings):
        messages = with_steps_before(
            messages, state.get("messages", []), state["agent_id"], list(begun), settings.llm_config,
        )
    if others:
        messages[-1].additional_kwargs[APP_NOTE] = others  # so that it supports nothing that the agent writes
    return RunInput(count, instruction, messages, _prompt(state, base_prompt, templates))


def can_go_on(state: WorkflowState, settings: AgentSettings) -> bool:
    """Whether the next message to this agent lets it go on after its limit of tool rounds: in its own chat, when it speaks
    for itself. A plan and a workflow go their own way."""
    return bool(state.get("agent_id")) and not state.get("waits_for") and not works_in_parts(settings.execution_mode)


def _count_in_this_turn(state: WorkflowState, settings: AgentSettings) -> int:
    count = state.get("invocations", {}).get(settings.graph_name, 0)
    if state.get("current_turn", 0) == 0 and count > 0:
        logger.info(
            "Agent '%s': new conversation turn detected — resetting "
            "invocation count from %d to 0",
            settings.node_name, count,
        )
        return 0
    return count


def _input_mode(state: WorkflowState, settings: AgentSettings) -> str:
    """How much of the conversation the agent may see."""
    if chosen := of_this_agent(state.get("agent_input_mode", {}), settings):
        return chosen
    sees_the_source = state.get("include_source_context", {})
    legacy = sees_the_source.get(settings.graph_name, sees_the_source.get(settings.node_name, None))
    return "full" if legacy is None or legacy else "scoped"


def _task_and_input_mode(state: WorkflowState, messages: list[Any], settings: AgentSettings) -> tuple[str, str]:
    instruction = of_this_agent(state.get("agent_instructions", {}), settings) or settings.task_description
    input_mode = _input_mode(state, settings)
    if not settings.makes_media or input_mode != "full":
        return instruction, input_mode

    logger.info(
        "Agent '%s': image-generation model detected — overriding "
        "input_mode from 'full' to 'scoped' to prevent full "
        "conversation history from being used as the image prompt",
        settings.node_name,
    )
    last_user_query = next(
        (extract_text_content(m.content)
         for m in reversed(messages) if isinstance(m, HumanMessage)),
        None,
    )
    # The request itself is the prompt, unless the plan has divided it into several steps of this agent.
    own_steps = [
        s for s in state.get("plan") or [] if normalize_node_name(s.get("agent_name", "")) == settings.graph_name
    ]
    if last_user_query and len(own_steps) < 2:
        instruction = last_user_query
    return instruction, "scoped"


def _other_steps(state: WorkflowState, settings: AgentSettings) -> str:
    """The other steps of the supervisor's plan, so that this agent leaves them alone. Empty without any."""
    plan, done = state.get("plan") or [], get_completed_steps(state)
    own = steps_at_work(state).get(normalize_node_name(settings.graph_name))
    if own is None or len(plan) < 2:
        return ""
    lines = [
        f"- {quoted(step.get('agent_name', ''))}, {'done' if i in done else 'not done'}: {' '.join(task_of(step).split())[:_TASK_CHARS]}"
        for i, step in enumerate(plan) if i != own
    ]
    of_the_earlier = f"{IF_NOT_GIVEN} " if done else ""
    return "\n".join([
        "\n\n[Other steps of the plan. Leave them to their agents, also when you have the tools for them]", *lines,
        f"{of_the_earlier}{NO_ORDERS}",
    ])


def _agent_data(state: WorkflowState, settings: AgentSettings) -> dict[str, Any] | None:
    """What the supervisor sends with the task, and the files of earlier agents unless it already names files."""
    data = of_this_agent(state.get("agent_data", {}), settings)
    files = state.get("generated_files") or []
    if not files or (data and any(k.startswith("attachment_") for k in data)):
        return data
    file_data = format_generated_files_as_data(files)
    if not file_data:
        return data
    logger.info(
        "Agent '%s': injected %d generated-file reference(s) "
        "from prior nodes into agent_data",
        settings.node_name,
        len(files),
    )
    return {**(data or {}), **file_data}


def _prompt(state: WorkflowState, base_prompt: str, templates: str) -> str:
    prompt = append_relevant_company_context(
        f"{base_prompt.rstrip()}\n\n{templates}".strip() if templates else base_prompt,
        state.get("soul_summary"),
    )
    prompt = append_memory_context(prompt, state.get("memory_context"))
    if files := state.get("generated_files"):
        prompt = with_section(prompt, format_generated_files_block(files))
    if trigger := state.get("trigger_context"):
        prompt = with_section(prompt, build_trigger_reply_instructions(trigger))
    return with_section(prompt, build_date_context())


async def with_whole_documents(messages: list[Any], state: WorkflowState) -> list[Any]:
    """These messages with the long documents of the conversation before the task, for an agent that can open none."""
    documents = attached_documents(state)
    if not documents:
        return messages
    return [*messages[:-1], await whole_documents(documents, state), *messages[-1:]]


def request_of(messages: list[Any], adapter: VendorAdapter, tool_names: list[str]) -> str:
    """The text that the agent has to answer.

    In the form of the model, so that it plans with the address of an image when that is what it gets.
    """
    return "\n\n".join(
        extract_text_content(m.content) for m in unanswered(adapter.prepare_messages(messages, tool_names))
    )
