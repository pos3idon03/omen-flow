"""HumanNode: input node using LangGraph interrupt.

Human nodes pause the workflow to collect user input — clarification,
approval decisions, or feedback.  When ``llm_config`` is present the
node reformats raw agent output into clean Markdown before presenting
it to the reviewer.
"""

import re
from typing import Any, Callable
from datetime import UTC, datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.observability import activity_manager
from app.features.workflow.llm_provider import init_chat_llm_from_db
from app.graph.state import WorkflowState
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_CONTEXT_LEN = 10000

_FORMAT_SYSTEM_PROMPT = (
    "You are a formatting assistant. Your ONLY job is to take the raw agent "
    "output below and reformat it into clean, scannable Markdown suitable for "
    "a human reviewer.\n\n"
    "Rules:\n"
    "- Use headings, bullet lists, bold labels, and tables where appropriate.\n"
    "- Preserve ALL data, numbers, names, URLs, and links exactly as given.\n"
    "- Do NOT add, infer, or remove any information.\n"
    "- Do NOT wrap the output in a code fence.\n"
    "- Keep it concise — no filler text or unnecessary commentary.\n"
    "- If the content is already well-formatted Markdown, return it as-is."
)

_CHANNEL_FIELDS: dict[str, list[str]] = {
    "slack": ["slack_channel_id", "slack_tool_id"],
    "approvals_page": ["operational_role_id"],
}

_TRIGGER_CONTEXT_MAP: dict[str, dict[str, str]] = {
    "slack": {
        "slack_tool_id": "_channel_tool_id",
        "slack_channel_id": "_channel_id",
    },
}


def _resolve_static_channel(
    notification_channel: str,
    config: dict[str, Any],
) -> tuple[str, dict[str, str]]:
    """Resolve channel config from static node configuration."""
    channel_config: dict[str, str] = {}
    for key in _CHANNEL_FIELDS.get(notification_channel, []):
        val = config.get(key)
        if val:
            channel_config[key] = val
    return notification_channel, channel_config


def _resolve_trigger_channel(
    trigger_context: dict[str, Any],
) -> tuple[str, dict[str, str]]:
    """Resolve channel and config dynamically from ``trigger_context``.

    Returns ``("chat", {})`` when the trigger context lacks channel
    metadata (e.g. workflow started from the chat UI).
    """
    service = trigger_context.get("_channel_type", "")
    field_map = _TRIGGER_CONTEXT_MAP.get(service)
    if not field_map:
        return "chat", {}

    channel_config: dict[str, str] = {}
    for config_key, ctx_key in field_map.items():
        val = trigger_context.get(ctx_key, "")
        if val:
            channel_config[config_key] = str(val)

    return service, channel_config


def _extract_clarification_question(state: WorkflowState) -> str | None:
    """Return the clarification question only if the latest pending action is a
    ``needs_clarification`` that has not yet been answered by a ``human_input``.

    Walks the actions list in reverse: if a ``human_input`` action is found
    before a ``needs_clarification`` action, the clarification was already
    handled and ``None`` is returned.
    """
    for action in reversed(state.get("actions", [])):
        if ":human_input" in action:
            return None
        if ":needs_clarification" in action:
            break
    else:
        return None

    for msg in reversed(state.get("messages", [])):
        if not isinstance(msg, AIMessage) or not getattr(msg, "content", None):
            continue
        if getattr(msg, "additional_kwargs", {}).get("node_type") == "clarification":
            return extract_text_content(msg.content)
    return None


def _extract_conversation_context(state: WorkflowState) -> str:
    """Extract recent agent outputs as context for the human reviewer.

    Walks messages in reverse collecting AI messages from agents until
    the context budget is exhausted. This provides the human with the
    actual content to review (e.g., a synthesized proposal) rather than
    just the node's static description.
    """
    snippets: list[str] = []
    budget = _MAX_CONTEXT_LEN

    for msg in reversed(state.get("messages", [])):
        if not isinstance(msg, AIMessage):
            continue
        content = getattr(msg, "content", None)
        if not content or not isinstance(content, str):
            continue
        agent = getattr(msg, "additional_kwargs", {}).get("agent", "")
        if not agent:
            continue

        snippet = content[:budget].strip()
        if not snippet:
            continue
        snippets.append(snippet)
        budget -= len(snippet)
        if budget <= 0:
            break

    if not snippets:
        return ""
    snippets.reverse()
    return "\n\n---\n\n".join(snippets)


_IMAGE_MD_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")


def _protect_image_urls(content: str) -> tuple[str, dict[str, str]]:
    """Replace markdown images with placeholders to shield URLs from LLM mangling.

    Returns (sanitized_content, {placeholder: original_markdown}).
    """
    placeholder_map: dict[str, str] = {}
    counter = 0

    def _replace(m: re.Match) -> str:
        nonlocal counter
        counter += 1
        key = f"__IMAGE_{counter}__"
        placeholder_map[key] = m.group(0)
        return key

    sanitized = _IMAGE_MD_RE.sub(_replace, content)
    return sanitized, placeholder_map


def _restore_image_urls(content: str, placeholder_map: dict[str, str]) -> str:
    """Re-inject original image markdown in place of placeholders."""
    for key, original in placeholder_map.items():
        content = content.replace(key, original)
    return content


async def _format_content_for_review(llm: Any, raw_content: str) -> str:
    """Reformat raw agent output into clean Markdown via a lightweight LLM call.

    Image markdown is shielded from the LLM to prevent URL truncation,
    then restored after formatting.  Returns *raw_content* unchanged
    if the LLM call fails for any reason.
    """
    protected, image_map = _protect_image_urls(raw_content)
    try:
        result = await llm.ainvoke([
            SystemMessage(content=_FORMAT_SYSTEM_PROMPT),
            HumanMessage(content=protected),
        ])
        formatted = result.content
        if formatted and isinstance(formatted, str) and formatted.strip():
            return _restore_image_urls(formatted.strip(), image_map)
    except Exception as exc:
        logger.warning("Content formatting LLM call failed, using raw content: %s", exc)
    return raw_content


async def create_human_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that pauses for human input.

    Uses LangGraph's interrupt mechanism so the frontend can resume
    with the user's response.

    When placed after a supervisor that signalled ``needs_clarification``,
    the interrupt prompt automatically includes the clarification question.
    Otherwise, the node extracts recent agent outputs as context so the
    user sees the actual content to review (e.g., a proposal to approve).

    If ``notification_channel`` is ``"trigger"``, the node resolves the
    actual channel dynamically from ``state["trigger_context"]`` at
    interrupt time, routing the notification back to the originating
    channel (Telegram, Gmail, etc.).  Falls back to ``"chat"`` when no
    trigger context is available (e.g. chat-initiated workflows).
    """
    node_name = config.get("node_name", "human")
    graph_name = config.get("graph_name", node_name)
    description = config.get("description", "Please provide additional information")
    configured_channel = config.get("notification_channel") or "approvals_page"
    workflow_name = config.get("_workflow_name", "")

    llm_config = config.get("llm_config")
    format_llm = None
    if llm_config:
        try:
            from app.features.workflow.llm_provider import resolve_llm_config
            llm_config = await resolve_llm_config(llm_config)
            format_llm = init_chat_llm_from_db(llm_config)
        except Exception as exc:
            logger.warning(
                "Human node '%s': failed to init formatting LLM, "
                "content will be shown raw: %s", node_name, exc,
            )

    static_notification_channel: str | None = None
    static_channel_config: dict[str, str] | None = None
    if configured_channel != "trigger":
        static_notification_channel, static_channel_config = _resolve_static_channel(
            configured_channel, config,
        )

    async def human_node(state: WorkflowState) -> dict[str, Any]:
        from langgraph.types import interrupt
        started_at = datetime.now(UTC)

        obs_context = activity_manager.build_state_context(state)

        if configured_channel == "trigger":
            trigger_ctx = state.get("trigger_context") or {}
            effective_channel, channel_config = _resolve_trigger_channel(trigger_ctx)
        else:
            effective_channel = static_notification_channel  # type: ignore[assignment]
            channel_config = static_channel_config or {}

        clarification = _extract_clarification_question(state)

        if clarification:
            prompt_text = clarification
            interrupt_type = "clarification"
            review_context = ""
        else:
            review_context = _extract_conversation_context(state)
            if review_context and format_llm:
                review_context = await _format_content_for_review(format_llm, review_context)
            prompt_text = description
            interrupt_type = "input"

        from app.features.approvals.approval_formatter import format_human_metadata

        interrupt_data: dict[str, Any] = {
            "prompt": prompt_text,
            "node": node_name,
            "type": interrupt_type,
            "notification_channel": effective_channel,
            "agent_name": node_name,
            "approval_metadata": format_human_metadata(node_name, interrupt_type),
            **channel_config,
        }
        if review_context:
            interrupt_data["content"] = review_context

        await activity_manager.log_event(
            workflow_id=obs_context.get("workflow_id"),
            workflow_name=obs_context.get("workflow_name") or workflow_name,
            thread_id=obs_context.get("thread_id", ""),
            source="node",
            event_type="human_interrupt_requested",
            actor_name=node_name,
            node_name=node_name,
            node_type="human",
            started_at=started_at,
        )
        human_input = interrupt(interrupt_data)

        if isinstance(human_input, dict) and "content" in human_input:
            content = human_input["content"]
        elif isinstance(human_input, str):
            content = human_input
        else:
            content = str(human_input)

        preview = extract_text_content(content)[:100]
        logger.info("Human node '%s' received input: %s", node_name, preview[:100])

        msg_kwargs: dict[str, Any] = {}
        if clarification:
            msg_kwargs["source"] = "clarification_response"
            msg_kwargs["in_response_to"] = clarification[:200]

        finished_at = datetime.now(UTC)
        await activity_manager.log_event(
            workflow_id=obs_context.get("workflow_id"),
            workflow_name=obs_context.get("workflow_name") or workflow_name,
            thread_id=obs_context.get("thread_id", ""),
            source="node",
            event_type="human_input_received",
            actor_name=node_name,
            node_name=node_name,
            node_type="human",
            started_at=started_at,
            finished_at=finished_at,
        )

        return {
            "messages": [HumanMessage(content=content, additional_kwargs=msg_kwargs)],
            "actions": [f"{node_name}:human_input"],
            "invocations": {graph_name: 1},
        }

    return human_node
