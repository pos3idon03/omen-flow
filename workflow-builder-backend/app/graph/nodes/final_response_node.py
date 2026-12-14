"""FinalResponseNode: synthesises all agent outputs into a polished user response.

Auto-injected at compile time between the orchestration loop and END.
Aggregates successful agent step results, removes orchestration noise,
and produces a clean Markdown response via an LLM call.
"""

import asyncio
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.workflow.agent_text import CLOSING, NO_RESPONSE, is_note, note, said_by_agent, since_request
from app.features.workflow.prompt_builder import build_date_context
from app.graph.nodes.node_utils import filter_agent_messages
from app.graph.state import WorkflowState
from app.graph.nodes.supervisor_node.planning import NO_STEPS
from app.graph.nodes.supervisor_node.synthesis import try_single_agent_passthrough
from app.utils.agent_summary import (
    append_agent_feedback_if_links_missing,
    format_agent_feedback_block,
)
from app.utils.image_upload import keep_notice
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.url_preservation import (
    build_url_placeholder_mapping,
    expand_url_placeholders,
    extract_signed_urls_from_messages,
    replace_signed_urls_in_text,
    replace_signed_urls_with_placeholders,
    restore_signed_urls,
)

logger = get_logger(__name__)

_FINAL_RESPONSE_AGENT_TAG = "_final_response"

_SYNTHESIS_MSG_CAP = 4000
_SYNTHESIS_TIMEOUT_S = 120

_FINAL_RESPONSE_SYSTEM_PROMPT = (
    "You are a senior writer agent producing the FINAL response for the user. "
    "Multiple specialist agents have completed tasks on behalf of the user. "
    "Your job is to compile their outputs into a single, well-structured "
    "**Markdown** response.\n\n"
    "## Formatting Rules\n"
    "- Use Markdown headings (##, ###), bullet lists, bold, and italic for structure.\n"
    "- Organize information into logical sections with clear headings.\n"
    "- Be concise: summarize data and findings; do NOT reproduce raw content.\n\n"
    "## Content Rules\n"
    "- NEVER include raw JSON, raw extracted document text, or verbatim tool output.\n"
    "- Condense and restructure agent contributions into human-readable prose and lists.\n"
    "- Do not add information that wasn't provided by the agents.\n"
    "- Preserve user-facing URLs, reference links, and citations from agent outputs. "
    "Include them inline as Markdown links next to the relevant information, "
    "or in a Sources section at the end.\n"
    "- If agents generated documents, images, or sent emails, mention the outcome "
    "briefly (e.g. 'Document created', 'Email sent') with any download links.\n"
    "- Download links appear as {{DOWNLOAD:filename}} placeholders. "
    "Preserve them exactly as-is in your Markdown links — they will be "
    "expanded to real URLs automatically.\n"
    "- Remove all internal logs, evaluation messages, and orchestration chatter.\n"
    "- Focus on directly answering the user's original question or fulfilling "
    "the supervisor's prompt."
)


async def create_final_response_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that synthesises the final user response."""
    node_name = config.get("node_name", "_final_response")
    graph_name = config.get("graph_name", node_name)
    supervisor_llm_config = config.get("llm_config")

    llm = await _build_llm(supervisor_llm_config, config.get("pii_guard_config"))

    def _end_with(text: str, action: str) -> dict[str, Any]:
        tag = {"agent": _FINAL_RESPONSE_AGENT_TAG}
        return {
            "messages": [note(text, **tag) if text == NO_RESPONSE else AIMessage(content=text, additional_kwargs=tag)],
            "actions": [action],
            "next_nodes": [],
            "invocations": {graph_name: 1},
        }

    async def final_response_node(state: WorkflowState) -> dict[str, Any]:
        logger.info("FinalResponse: aggregating results for synthesis")

        messages = list(state.get("messages", []))
        last = messages[-1] if messages else None
        if isinstance(last, AIMessage) and last.additional_kwargs.get("node_type") == CLOSING:
            return _end_with(last.content, f"{node_name}:complete:closed")
        if _supervisor_planned(state) and not _agent_outputs(messages):
            return _end_with(NO_RESPONSE, f"{node_name}:complete:nothing_said")

        passthrough = try_single_agent_passthrough(state)
        if passthrough is not None:
            text, _raw_msg = passthrough
            logger.info(
                "FinalResponse: single agent detected — passing through "
                "without synthesis (%d chars)",
                len(text),
            )
            fb = state.get("agent_feedback")
            text = append_agent_feedback_if_links_missing(
                text, fb if isinstance(fb, dict) else None,
            )
            return _end_with(text, f"{node_name}:complete:passthrough")

        original_signed_urls = extract_signed_urls_from_messages(messages)

        synthesis_messages, placeholder_to_url = _build_synthesis_messages(state)

        try:
            result = await asyncio.wait_for(
                llm.ainvoke(synthesis_messages),
                timeout=_SYNTHESIS_TIMEOUT_S,
            )
            text = extract_text_content(result.content)
        except asyncio.TimeoutError:
            logger.warning(
                "FinalResponse synthesis LLM call timed out after %ds — using fallback",
                _SYNTHESIS_TIMEOUT_S,
            )
            text = _fallback_aggregate(state)
        except Exception as exc:
            logger.warning("FinalResponse synthesis LLM call failed: %s", type(exc).__name__)
            text = _fallback_aggregate(state)

        if placeholder_to_url:
            text = expand_url_placeholders(text, placeholder_to_url)

        if original_signed_urls:
            text = restore_signed_urls(text, original_signed_urls)

        fb = state.get("agent_feedback")
        text = append_agent_feedback_if_links_missing(
            text, fb if isinstance(fb, dict) else None,
        )

        return _end_with(keep_notice(text, _agent_outputs(messages)), f"{node_name}:complete")

    return final_response_node


def _build_synthesis_messages(
    state: WorkflowState,
) -> tuple[list, dict[str, str]]:
    """Build the message list for the synthesis LLM call.

    Returns ``(messages, placeholder_to_url)`` where *placeholder_to_url*
    maps ``{{DOWNLOAD:…}}`` tokens back to the original signed URLs.

    Includes the original user query, all successful agent outputs
    (cleaned), and the agent feedback block.  Signed URLs are replaced
    with short placeholders before the messages are assembled.
    """
    messages = list(state.get("messages", []))

    messages, placeholder_to_url = replace_signed_urls_with_placeholders(messages)

    filtered = _filter_for_synthesis(messages)

    url_to_placeholder = {v: k for k, v in placeholder_to_url.items()}

    date_ctx = build_date_context()
    system_prompt = f"{_FINAL_RESPONSE_SYSTEM_PROMPT}\n\n{date_ctx}"
    synthesis = [SystemMessage(content=system_prompt)] + filtered

    fb_block = format_agent_feedback_block(
        state.get("agent_feedback"),
        url_to_placeholder=url_to_placeholder,
    )
    if fb_block:
        synthesis.append(HumanMessage(content=fb_block))

    plan = state.get("plan") or []
    if plan:
        plan_summary = "\n".join(
            f"  Step {s.get('step_number', i+1)}: {s.get('agent_name', '?')} — {s.get('task', '?')}"
            for i, s in enumerate(plan)
        )
        synthesis.append(HumanMessage(content=(
            f"The plan that was executed:\n{plan_summary}\n\n"
            "Based on all the agent responses above, produce a single "
            "well-structured Markdown response that addresses the original "
            "request. Condense the information — do NOT copy raw data, JSON, "
            "or extracted text. Preserve any download or document URLs as "
            "Markdown links."
        )))
    else:
        synthesis.append(HumanMessage(content=(
            "Based on all the agent responses above, produce a single "
            "well-structured Markdown response that addresses the original "
            "request."
        )))

    return synthesis, placeholder_to_url


def _filter_for_synthesis(messages: list) -> list:
    """Keep only the original user query and successful agent AIMessages.

    Drops evaluator messages, tool calls/results, and the app's notes to
    give the synthesis LLM clean inputs.
    """
    said = [m for m in messages if not (isinstance(m, AIMessage) and is_note(m))]
    return filter_agent_messages(said, cap=_SYNTHESIS_MSG_CAP, skip_internal_tags=True)


def _fallback_aggregate(state: WorkflowState) -> str:
    """Build a plain-text fallback when the synthesis LLM call fails."""
    return "\n\n---\n\n".join(_agent_outputs(state.get("messages", []))) or NO_RESPONSE


def _supervisor_planned(state: WorkflowState) -> bool:
    """Whether the supervisor gave the request to its agents, or reached its limit. Else it is for the writer."""
    decisions = [a for a in state.get("actions") or [] if ":planned:" in a or ":routed:" in a]
    return bool(decisions) and not decisions[-1].endswith(f":{NO_STEPS}")


def _agent_outputs(messages: list) -> list[str]:
    """What the agents have said to this request, without the nodes of the app and the questions to the user."""
    outputs = []
    for message in since_request(messages):
        text = said_by_agent(message)
        agent = message.additional_kwargs.get("agent", "")
        if text and agent and not agent.startswith("_") and message.additional_kwargs.get("node_type") != "clarification":
            outputs.append(text)
    return outputs


async def _build_llm(
    llm_config: dict[str, Any] | None,
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Build the LLM for synthesis, preferring the supervisor's config."""
    if llm_config:
        from app.features.workflow.llm_provider import resolve_llm_config, init_chat_llm_from_db
        resolved = await resolve_llm_config(llm_config)
        if resolved:
            return init_chat_llm_from_db(resolved, pii_guard_config=pii_guard_config)

    try:
        from app.features.settings.settings_manager import get_system_llm_config
        from app.features.workflow.llm_provider import init_chat_llm_from_db as init_db
        system_config = await get_system_llm_config("primary")
        return init_db(system_config, pii_guard_config=pii_guard_config)
    except Exception:
        from app.features.workflow.llm_provider import init_chat_llm
        from app.utils.config import get_llm_config
        return init_chat_llm(get_llm_config(), pii_guard_config=pii_guard_config)
