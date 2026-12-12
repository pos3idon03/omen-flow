"""Agent-response synthesis and single-agent passthrough logic."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.features.workflow.agent_text import is_note, since_request
from app.graph.nodes.node_utils import filter_agent_messages, fallback_last_ai_content
from app.graph.state import WorkflowState
from app.utils.agent_summary import format_agent_feedback_block
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.url_preservation import extract_signed_urls_from_messages, restore_signed_urls

logger = get_logger(__name__)

_EVALUATOR_AGENT_TAG = "_evaluator"

_PASSTHROUGH_MAX_LEN = 20_000

SYNTHESIS_PROMPT = (
    "You are a supervisor consolidating outputs from multiple specialized agents "
    "into a single, well-structured **Markdown** response.\n\n"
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
    "briefly (e.g. 'Document created', 'Email sent') with any download links."
)


def strip_failed_attempt_messages(messages: list) -> list:
    """Remove agent outputs that belong to evaluation-failed attempts.

    Walks the message list and identifies sequences where an agent's
    AIMessage is followed (possibly with intervening messages) by an
    evaluator AIMessage that contains a failure marker.  The failed
    agent's output and the evaluator failure message are both stripped so
    the synthesis only sees the final successful output for each step.

    Supervisor ``[Plan]`` / ``[REPLAN]`` messages are also removed so
    the synthesis focuses on agent results rather than orchestration
    bookkeeping.
    """
    keep: list[bool] = [True] * len(messages)

    i = 0
    while i < len(messages):
        msg = messages[i]
        if not isinstance(msg, AIMessage):
            i += 1
            continue

        agent_tag = (msg.additional_kwargs or {}).get("agent", "")
        if not agent_tag or agent_tag.startswith("_"):
            i += 1
            continue

        eval_idx = _find_next_evaluator(messages, i + 1)
        if eval_idx is not None:
            eval_content = extract_text_content(messages[eval_idx].content)
            if _says_failed(eval_content):
                keep[i] = False
                keep[eval_idx] = False
                logger.debug(
                    "Synthesis filter: dropping failed output from '%s' at index %d "
                    "and evaluator at index %d",
                    agent_tag, i, eval_idx,
                )
        i += 1

    for idx, msg in enumerate(messages):
        if not isinstance(msg, AIMessage):
            continue
        content = extract_text_content(msg.content) if getattr(msg, "content", None) else ""
        if content.startswith("[Plan]") or content.startswith("[REPLAN"):
            keep[idx] = False

    return [m for m, k in zip(messages, keep) if k]


def _says_failed(evaluation: str) -> bool:
    return any("failed" in line.partition("[evaluation]")[2] for line in evaluation.lower().split("\n"))


def _find_next_evaluator(messages: list, start: int) -> int | None:
    """Return the index of the next evaluator AIMessage after *start*."""
    for idx in range(start, len(messages)):
        msg = messages[idx]
        if not isinstance(msg, AIMessage):
            continue
        tag = (msg.additional_kwargs or {}).get("agent", "")
        if tag == _EVALUATOR_AGENT_TAG:
            return idx
        if tag and not tag.startswith("_"):
            return None
    return None


def build_supervisor_context(state: WorkflowState) -> list:
    """Build a trimmed message list for the supervisor routing decision.

    Preserves **all** user HumanMessages so the supervisor has the
    complete conversational intent across turns.  Agent AIMessages
    tagged with an ``agent`` key are kept as well.  Older conversation
    turns have their agent responses condensed to control context
    growth, while recent turns are kept at full detail.

    Drops tool calls, tool results, and intermediate orchestration noise
    so the supervisor makes routing decisions based on structured
    summaries rather than the entire conversation transcript.
    """
    return filter_agent_messages(list(state.get("messages", [])))


def try_single_agent_passthrough(
    state: WorkflowState,
) -> tuple[str, AIMessage | None] | None:
    """Return the sole agent's output when exactly one agent contributed to this request.

    A question to the user and an answer of the writer are no contribution.
    Avoids a redundant synthesis LLM call for single-agent workflows.
    Returns ``None`` when zero or multiple agents contributed, when the only
    message is a note of the app, **or** when
    the single agent's output exceeds ``_PASSTHROUGH_MAX_LEN``, signalling
    that synthesis is needed to condense the response.
    """
    filtered = strip_failed_attempt_messages(
        filter_agent_messages(since_request(list(state.get("messages", []))), cap=0),
    )
    agent_msgs = [
        msg
        for msg in filtered
        if isinstance(msg, AIMessage) and msg.additional_kwargs.get("agent") != "_final_response"
        and msg.additional_kwargs.get("node_type") != "clarification"
    ]
    if len(agent_msgs) != 1 or is_note(agent_msgs[0]):
        return None
    text = extract_text_content(agent_msgs[0].content)
    if len(text) > _PASSTHROUGH_MAX_LEN:
        logger.info(
            "Single-agent passthrough skipped: output length %d exceeds cap %d "
            "— routing to synthesis",
            len(text), _PASSTHROUGH_MAX_LEN,
        )
        return None
    return text, agent_msgs[0]


async def synthesize_agent_responses(
    llm: Any,
    state: WorkflowState,
    normalizer: Any = None,
    invoker: Any = None,
    fallback_llm_factories: list[Any] | None = None,
) -> tuple[str, AIMessage | None]:
    """Produce a single consolidated response from all agent contributions.

    Called when the supervisor decides to finish.  Filters the
    conversation to keep only the original user request and agent final
    responses, then asks the LLM to synthesize them.

    Returns ``(content, raw_message)`` so the caller can log token usage
    from the raw AIMessage.
    """
    all_messages = list(state.get("messages", []))
    original_signed_urls = extract_signed_urls_from_messages(all_messages)

    messages = strip_failed_attempt_messages(
        filter_agent_messages(all_messages),
    )
    if normalizer is not None:
        messages = normalizer.normalize_all_messages(messages)
    else:
        from app.utils.llm_compat.gemini import GeminiNormalizer
        messages = GeminiNormalizer().normalize_all_messages(messages)

    synthesis_messages = [SystemMessage(content=SYNTHESIS_PROMPT)] + messages
    fb_block = format_agent_feedback_block(state.get("agent_feedback"))
    if fb_block:
        synthesis_messages.append(HumanMessage(content=fb_block))
    synthesis_messages.append(
        HumanMessage(
            content=(
                "Based on all the agent responses above, produce a single "
                "well-structured Markdown response that addresses the original "
                "request. Condense the information — do NOT copy raw data, JSON, "
                "or extracted text. Preserve any download or document URLs as "
                "Markdown links."
            ),
        ),
    )

    try:
        if invoker is not None:
            result = await invoker.invoke_with_retry(
                llm, synthesis_messages, node_name="supervisor_synthesis",
                fallback_llm_factories=fallback_llm_factories,
            )
        else:
            result = await llm.ainvoke(synthesis_messages)
        text = extract_text_content(result.content)
        if original_signed_urls:
            text = restore_signed_urls(text, original_signed_urls)
        return text, result if isinstance(result, AIMessage) else None
    except Exception as exc:
        logger.warning("Supervisor synthesis call failed: %s", type(exc).__name__)
        return fallback_last_ai_content(messages), None
