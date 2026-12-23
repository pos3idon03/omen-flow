"""HumanNode: input node using LangGraph interrupt.

Human nodes pause the workflow to collect user input — clarification,
approval decisions, or feedback.  Raw agent output is reformatted into
clean Markdown before it is presented to the reviewer, by the model of
``llm_config`` or else the primary one of the settings.
"""

import re
from typing import Any, Callable
from datetime import UTC, datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.approvals.approval_expiry import PERIOD_KEY
from app.features.approvals.approval_formatter import SHORTENED, clip_for_review
from app.features.guardrails.pii_guardrails import PIIGuardedChatModel
from app.features.observability import activity_manager
from app.features.workflow.agent_text import ANSWER, WRITTEN, said_by_agent, since_request
from app.features.workflow.llm_provider import build_llm_from_config_row
from app.features.workflow.pause_gate import DEFAULT_CHANNEL, REVIEWER_CHANNELS
from app.graph.state import WorkflowState
from app.utils.answer_words import comment_of_rejection
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_CONTEXT_LEN = 10000
_MAX_COMMENT_LEN = 300
REVIEWED_AT = "reviewed_at"  # on the answer of a reviewer: the node that asked
EARLIER_ROUND = "An earlier round was rejected and is not shown here."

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
    "- If the output says why a person has to look at it, such as a list of "
    "reasons or a check that failed, put that first, under a short heading and "
    "in plain words. If it gives no reason, do not write about one.\n"
    "- If the content is already well-formatted Markdown and begins with any "
    "such reason, return it as-is."
)

_CHANNEL_FIELDS: dict[str, list[str]] = {
    "slack": ["slack_channel_id", "slack_bot_id", "operational_role_id", PERIOD_KEY],
    "approvals_page": ["operational_role_id", PERIOD_KEY],
}


def _resolve_static_channel(
    notification_channel: str,
    config: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Resolve channel config from static node configuration."""
    channel_config: dict[str, Any] = {}
    for key in _CHANNEL_FIELDS.get(notification_channel, []):
        val = config.get(key)
        if val:
            channel_config[key] = val
    return notification_channel, channel_config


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


def _this_round(messages: list[Any], node: str) -> tuple[list[Any], str]:
    """The messages of this request since a reviewer last rejected at ``node``, and what to tell about the rounds before.

    A rejection elsewhere ends nothing: whoever is asked here has not seen what was rejected there.
    When nothing was said since the rejection, the round that was rejected is shown.
    """
    messages = since_request(messages)
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].additional_kwargs.get(REVIEWED_AT) != node:
            continue
        comment = comment_of_rejection(extract_text_content(messages[index].content))
        since = messages[index + 1:]
        if comment is not None and _extract_conversation_context({"messages": since}):
            comment = " ".join(comment.split())
            if len(comment) > _MAX_COMMENT_LEN:
                comment = f"{comment[:_MAX_COMMENT_LEN]}…"
            return since, f"{EARLIER_ROUND} Comment: {comment}" if comment else EARLIER_ROUND
    return messages, ""


def _extract_conversation_context(state: WorkflowState) -> str:
    """Extract the agent outputs of this request as context for the human reviewer.

    Walks messages in reverse collecting what the agents said, without the
    app's notes, until the context budget is exhausted. This provides the
    human with the actual content to review (e.g., a synthesized proposal)
    rather than just the node's static description. Whatever is left out is marked.
    """
    snippets: list[str] = []
    budget = _MAX_CONTEXT_LEN

    for msg in reversed(since_request(state.get("messages", []))):
        text = said_by_agent(msg)
        if not text or not msg.additional_kwargs.get("agent"):
            continue
        if budget <= 0:
            snippets.append(SHORTENED)
            break
        snippets.append(clip_for_review(text, budget))
        budget -= len(text)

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
    if the LLM call fails for any reason, or if its guard would change the
    text: the reviewer must see what is really there, e.g. a recipient.
    """
    protected, image_map = _protect_image_urls(raw_content)
    try:
        if isinstance(llm, PIIGuardedChatModel) and llm.changes(protected):
            return raw_content
        result = await llm.ainvoke([
            SystemMessage(content=_FORMAT_SYSTEM_PROMPT),
            HumanMessage(content=protected),
        ])
        formatted = result.content
        if formatted and isinstance(formatted, str) and formatted.strip():
            return _restore_image_urls(formatted.strip(), image_map)
    except Exception as exc:
        logger.warning("Content formatting LLM call failed, using raw content: %s", type(exc).__name__)
    return raw_content


async def create_human_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that pauses for human input.

    Uses LangGraph's interrupt mechanism so the frontend can resume
    with the user's response.

    When placed after a supervisor that signalled ``needs_clarification``,
    the interrupt prompt automatically includes the clarification question.
    Otherwise, the node extracts recent agent outputs as context so the
    user sees the actual content to review (e.g., a proposal to approve).

    If ``notification_channel`` is ``"trigger"``, the interrupt is stored as
    a pending interrupt and the prompt is sent back to the sender on the
    channel that started the run (Telegram, Slack), in the same thread.
    """
    node_name = config.get("node_name", "human")
    graph_name = config.get("graph_name", node_name)
    description = config.get("description", "Please provide additional information")
    configured_channel = config.get("notification_channel") or DEFAULT_CHANNEL
    workflow_name = config.get("_workflow_name", "")

    format_llm = None
    try:
        format_llm = await build_llm_from_config_row(
            config.get("llm_config"), pii_guard_config=config.get("pii_guard_config"),
        )
    except Exception as exc:
        logger.warning(
            "Human node '%s': failed to init formatting LLM, "
            "content will be shown raw: %s", node_name, type(exc).__name__,
        )

    static_notification_channel: str | None = None
    static_channel_config: dict[str, Any] | None = None
    if configured_channel != "trigger":
        static_notification_channel, static_channel_config = _resolve_static_channel(
            configured_channel, config,
        )

    async def human_node(state: WorkflowState) -> dict[str, Any]:
        from langgraph.types import interrupt
        started_at = datetime.now(UTC)

        obs_context = activity_manager.build_state_context(state)

        if configured_channel == "trigger":
            # The prompt goes back to the sender through the channel replier,
            # which needs no channel fields: the pending interrupt holds the
            # sender key and the thread.
            effective_channel, channel_config = "chat", {}
        else:
            effective_channel = static_notification_channel  # type: ignore[assignment]
            channel_config = static_channel_config or {}

        clarification = _extract_clarification_question(state)

        if clarification:
            prompt_text = clarification
            interrupt_type = "clarification"
            review_context = ""
        else:
            messages, left_out = _this_round(state.get("messages", []), graph_name)
            review_context = _extract_conversation_context({"messages": messages})
            if review_context and format_llm:
                review_context = await _format_content_for_review(format_llm, review_context)
            if left_out:  # not before: the model could drop it
                review_context = f"{left_out}\n\n{review_context}"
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

        # The answer is the user's text: never written to the logs.
        logger.info("Human node '%s' received input", node_name)

        msg_kwargs: dict[str, Any] = {ANSWER: True}
        if isinstance(human_input, dict) and WRITTEN in human_input:
            msg_kwargs[WRITTEN] = str(human_input[WRITTEN])
        if effective_channel in REVIEWER_CHANNELS and not clarification:
            msg_kwargs[REVIEWED_AT] = graph_name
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
