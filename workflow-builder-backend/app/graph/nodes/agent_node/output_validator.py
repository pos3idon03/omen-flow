"""Post-execution output validation against original user intent.

After the ReAct loop completes, this module checks whether the agent's
output actually fulfills the user's request.  When the output is
incomplete (e.g. file created but no download link, or search done but
results not summarized), it returns a retry prompt so the agent can
complete the missing steps.

Max validation-retry cycles are capped to prevent infinite loops.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.features.claims.corrections import made_whole
from app.features.workflow.agent_text import _EXPORT, failed_text
from app.features.workflow.live_status import tell
from app.utils.llm_compat import has_tool_calls, invoke_model
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.tool_outcome import may_have_changed, no_such_file, outcome_of

from .attempts import retries_in, second_attempt, tools_called
from .cut_off import steps_before
from .modes import AgentWork, Outcome
from .reviewed_calls import is_rejected
from .schema_utils import GuardApprovalRequired, link_tool_for

logger = get_logger(__name__)

MAX_VALIDATION_RETRIES = 2

_DOWNLOAD_TOOLS = frozenset({
    "get_excel_download_link",
    "get_powerpoint_download_link",
    "get_pdf_download_link",
    "get_document_download_link",
})

_CREATION_PREFIXES = ("excel_", "powerpoint_", "pdf_", "word_", "document_")


@dataclass
class ValidationResult:
    """Outcome of output validation."""

    is_complete: bool
    missing_actions: list[str] = field(default_factory=list)
    suggested_tools: list[str] = field(default_factory=list)
    retry_prompt: str = ""


def _get_tools_used(messages: list[Any]) -> list[str]:
    """The names of the tools that have done their work, and of those that may have written something."""
    names: list[str] = []
    for m in messages:
        if isinstance(m, ToolMessage):
            name = getattr(m, "name", "")
            if name and (outcome_of(m) == "done" or may_have_changed(m, name)) and name not in names:
                names.append(name)
    return names


def _makes_a_file(tool: str) -> bool:
    return tool.startswith(_CREATION_PREFIXES) and any(word in tool for word in ("create", "edit", "design", "revise"))


def _has_creation_without_download(tools_used: list[str], tool_map: dict[str, Any]) -> str | None:
    """Return the download tool name if file was created but no link provided."""
    if not any(map(_makes_a_file, tools_used)):
        return None

    has_download = any(t in _DOWNLOAD_TOOLS for t in tools_used)
    if has_download:
        return None

    return link_tool_for(tools_used, tool_map)


def _no_tools_used_but_available(
    tools_used: list[str],
    tool_map: dict[str, Any],
    agent_output: str,
) -> bool:
    """Detect when no tools were used but the task likely required them."""
    if tools_used:
        return False
    if not tool_map:
        return False
    if len(agent_output) < 50:
        return True
    intent_phrases = [
        "i would", "i will", "i can", "you could", "you should",
        "here's how", "here is how", "to do this",
        "the steps are", "you need to",
    ]
    lower = agent_output.lower()
    return any(phrase in lower for phrase in intent_phrases)


async def validate_output(
    original_request: str,
    agent_output: str,
    new_messages: list[Any],
    tool_map: dict[str, Any],
    llm: Any | None = None,
) -> ValidationResult:
    """Check if the agent output fulfills the original request.

    Uses rule-based checks first (fast, no LLM cost).  Falls back to
    LLM-based validation only for ambiguous cases when an LLM is provided.
    """
    tools_used = _get_tools_used(new_messages)

    missing_download = _has_creation_without_download(tools_used, tool_map)
    if missing_download:
        return ValidationResult(
            is_complete=False,
            missing_actions=["File created but download link not provided"],
            suggested_tools=[missing_download],
            retry_prompt=(
                f"SYSTEM: You created a file but did NOT provide a download link. "
                f"The user cannot access the file without one. You MUST call "
                f"'{missing_download}' with the filename NOW to generate a "
                f"downloadable link for the user. Do NOT explain — just call the tool."
            ),
        )

    # Who asked for the link and cannot make the file was told to give the content in its answer.
    if any(map(no_such_file, new_messages)) and not any(_makes_a_file(name) or name == _EXPORT for name in tool_map):
        return ValidationResult(is_complete=True)

    if _no_tools_used_but_available(tools_used, tool_map, agent_output):
        available = list(tool_map.keys())[:10]
        return ValidationResult(
            is_complete=False,
            missing_actions=["No tools were used despite being available"],
            suggested_tools=available[:5],
            retry_prompt=(
                "SYSTEM: You provided a text-only response but you have tools "
                "available that can accomplish this task. Do NOT describe what "
                "could be done — actually DO it by calling the appropriate tools. "
                f"Available tools include: {', '.join(available[:5])}. "
                "Execute the task now using your tools."
            ),
        )

    if llm and not tools_used and tool_map and len(agent_output) > 100:
        is_incomplete = await _llm_validate(
            original_request, agent_output, list(tool_map.keys()), llm,
        )
        if is_incomplete:
            return ValidationResult(
                is_complete=False,
                missing_actions=["LLM determined output is incomplete"],
                suggested_tools=[],
                retry_prompt=(
                    "SYSTEM: Your response does not fully complete the user's "
                    "request. You have tools available — use them to actually "
                    "perform the requested action instead of just describing it. "
                    "Complete the task now."
                ),
            )

    return ValidationResult(is_complete=True)


async def _llm_validate(
    original_request: str,
    agent_output: str,
    available_tools: list[str],
    llm: Any,
) -> bool:
    """Use the LLM to determine if the output is incomplete.

    Returns True if the output is incomplete and needs retry.
    """
    tools_str = ", ".join(available_tools[:15])
    prompt = (
        "You are a quality checker. Determine if the following agent response "
        "actually COMPLETES the user's request, or if it merely DESCRIBES what "
        "could be done without taking action.\n\n"
        f"User request: {original_request[:500]}\n\n"
        f"Agent response (first 1000 chars): {agent_output[:1000]}\n\n"
        f"Available tools the agent had: {tools_str}\n\n"
        "Respond with ONLY 'COMPLETE' or 'INCOMPLETE'. "
        "INCOMPLETE means the agent described actions but didn't execute them, "
        "or left the task half-done."
    )
    tell("checking")
    try:
        # Without the callbacks of the run: an agent's chat shows every answer that they report.
        response = await llm.ainvoke([HumanMessage(content=prompt)], config={"callbacks": []})
        content = (
            response.content
            if isinstance(response.content, str)
            else str(response.content)
        ).strip().upper()
        return "INCOMPLETE" in content
    except Exception as exc:
        logger.warning("LLM validation failed: %s", type(exc).__name__)
        return False


async def complete_the_answer(
    messages: list[Any], said: list[Any], *, transcript: list[Any], request_text: str, work: AgentWork,
) -> Outcome:
    """Send a solo agent back to its tools while its answer is not complete.

    ``messages`` is what it was given and ``said`` what it made of it. An answer that is complete, or that nobody has
    to check, stays as it is.
    """
    node_name = work.settings.node_name
    if (
        not work.tool_map
        or work.settings.tools_optional
        or work.settings.is_image_model
        or any(is_rejected(m) for m in said)
        or steps_before(messages) and not tools_called(said)  # its tools ran in the turn before
    ):
        return said, "success", []

    last_ai = next((m for m in reversed(said) if isinstance(m, AIMessage)), None)
    agent_output = extract_text_content(last_ai.content if last_ai else "")
    for attempt in range(retries_in(transcript, "output"), MAX_VALIDATION_RETRIES):
        validation = await validate_output(
            original_request=request_text,
            agent_output=agent_output,
            new_messages=said,
            tool_map=work.tool_map,
            llm=work.llm if attempt == 0 else None,
        )
        if validation.is_complete:
            break

        logger.info(
            "Agent '%s' output validation failed (attempt %d/%d)",
            node_name, attempt + 1, MAX_VALIDATION_RETRIES,
        )
        try:
            agent_output = await _complete_once(
                messages, said, second_attempt("output", validation.retry_prompt), work,
            )
        except GuardApprovalRequired as ga:
            said.extend(ga.results)
            return said, "success", ga.waiting
        except Exception as exc:
            logger.warning(
                "Agent '%s' validation retry failed: %s",
                node_name, type(exc).__name__,
            )
            if isinstance(said[-1], ToolMessage):  # it has worked on, and cannot say what came of it
                said.append(AIMessage(content=failed_text(exc)))
                return said, f"failure:{type(exc).__name__}", []
            break
    return said, "success", []


async def _complete_once(messages: list[Any], said: list[Any], retry: HumanMessage, work: AgentWork) -> str:
    """The text of the next answer. All that is said and done goes to the end of ``said``, also when this breaks off."""
    how = {
        "adapter": work.adapter,
        "node_name": work.settings.node_name,
        "fallbacks": work.fallbacks,
        "available_tool_names": list(work.tool_map.keys()),
    }
    tell("thinking")
    reply = made_whole(await invoke_model(
        work.llm_with_tools, work.manuals.added_to(messages + said + [retry], said, work.tool_map), **how,
    ), messages + said)
    said.append(retry)
    said.append(reply)
    if not has_tool_calls(reply):
        return extract_text_content(reply.content)

    said.extend(await work.call_tools(
        reply.tool_calls, work.tool_map, work.settings.node_name, guard_configs=work.guard_configs,
    ))
    reply = await invoke_model(work.llm_followup, work.manuals.added_to(messages + said, said, work.tool_map), **how)
    said.append(reply)
    return extract_text_content(reply.content)
