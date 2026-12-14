"""Gemini-specific normalizations and invoke strategy.

Addresses known Gemini / LiteLLM quirks:
- Content returned as lists instead of strings
- Empty content when response consists solely of tool calls
- Requirement that every ``functionCall`` has a matching declaration
- Strictly alternating user/model roles
- Intermittent zero-candidate responses (IndexError)
- Transient 503/429 errors during high-demand periods
- Image generation responses where ``images`` is dropped by langchain-litellm

When fallback LLM factories are provided, *any* failure that exhausts
retries on the primary model triggers automatic fallback to the secondary
and then tertiary system LLMs.  This includes non-transient errors such
as authentication failures, invalid models, and content-policy violations.
"""

import asyncio
import random
from difflib import SequenceMatcher
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.utils.agent_summary import truncate_preserving_links
from app.utils.llm_content import extract_text_content
from app.utils.llm_compat.base import FallbackLLMFactory, InvokeStrategy, MessageNormalizer
from app.utils.llm_compat.transient_errors import (
    is_rate_limit_error,
    is_transient_llm_error,
    parse_retry_delay,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Monkey-patch: preserve ``images`` from LiteLLM image-generation responses.
#
# ``langchain-litellm`` <=0.5.x does not read the ``images`` key that LiteLLM
# attaches to the assistant message dict for Gemini image-generation models.
# We wrap the internal converter so that when ``images`` is present it is
# carried through in ``AIMessage.additional_kwargs["images"]``.
# ---------------------------------------------------------------------------

def _patch_convert_dict_to_message() -> None:
    """One-shot patch applied at import time."""
    try:
        import langchain_litellm.chat_models.litellm as _llm_mod
    except ImportError:
        return

    _original = getattr(_llm_mod, "_convert_dict_to_message", None)
    if _original is None or getattr(_original, "_images_patched", False):
        return

    def _patched(d: Any) -> Any:
        msg = _original(d)
        images = d.get("images") if hasattr(d, "get") else None
        if images and isinstance(msg, AIMessage):
            msg.additional_kwargs["images"] = images
        return msg

    _patched._images_patched = True  # type: ignore[attr-defined]
    _llm_mod._convert_dict_to_message = _patched
    logger.debug("Patched _convert_dict_to_message to preserve images field")


_patch_convert_dict_to_message()

_THINKING_BLOCK_TYPES = frozenset({"thinking", "reasoning"})

_LLM_RETRY_ATTEMPTS = 3
_LLM_RETRY_BASE_DELAY = 1.0
_TRANSIENT_MAX_RETRIES = 4
_TRANSIENT_BASE_DELAY = 2.0
_TRANSIENT_MAX_DELAY = 60.0
_MALFORMED_FC_MAX_RETRIES = 3
# Tool payloads longer than this are shortened on Gemini empty-generation retries.
# Large enough for typical JSON tool results; URLs are preserved via link-aware truncation.
_RETRY_TRUNCATE_CHARS = 30_000


_RETRYABLE_FINISH_REASONS = frozenset({
    "MALFORMED_FUNCTION_CALL",
    "UNEXPECTED_TOOL_CALL",
})

_UNEXPECTED_TOOL_CALL_NUDGE = (
    "SYSTEM: Your previous response attempted to call {tool_names}, "
    "which {verb} NOT available as {noun} callable function tool. "
    "You can ONLY call tools that appear in your function declarations. "
    "Do NOT attempt to call tools by name that are not in your tool list. "
    "{available_hint}"
    "If you need information you do not have, state your assumptions and "
    "proceed with the task using ONLY the tools from your function declarations."
)

_MALFORMED_FC_NUDGE = (
    "SYSTEM: Your previous function call had invalid syntax and could not be "
    "parsed. This is a formatting error, NOT a logic error — all prior tool "
    "results are preserved. You MUST retry the intended tool call with correct "
    "JSON formatting. Do NOT give up, do NOT summarize as if the task is "
    "complete — call the tool again with valid syntax."
)


class MalformedFunctionCallError(RuntimeError):
    """Raised when Gemini persistently returns MALFORMED_FUNCTION_CALL or
    UNEXPECTED_TOOL_CALL after all retries are exhausted.

    By raising instead of returning a soft recovery ``AIMessage``, the
    ``invoke_with_retry`` caller can trigger the cross-model fallback
    chain (Claude, GPT, etc.) that can often handle the same tool call
    without issues.
    """


def _extract_unexpected_tool_names(response: AIMessage) -> list[str]:
    """Return tool names from an UNEXPECTED_TOOL_CALL response."""
    return [
        tc.get("name", "")
        for tc in (getattr(response, "tool_calls", None) or [])
        if tc.get("name")
    ]


def _build_unexpected_tool_nudge(
    tool_names: list[str],
    available_tool_names: list[str] | None = None,
) -> str:
    """Build a retry nudge when the model calls undeclared tools."""
    names = ", ".join(f"'{n}'" for n in tool_names)
    plural = len(tool_names) > 1
    if available_tool_names:
        available_hint = (
            "Your available tools are: "
            + ", ".join(f"'{n}'" for n in available_tool_names)
            + ". Please retry using one of these exact tool names. "
        )
    else:
        available_hint = ""
    return _UNEXPECTED_TOOL_CALL_NUDGE.format(
        tool_names=names,
        verb="are" if plural else "is",
        noun="" if plural else "a",
        available_hint=available_hint,
    )


_FUZZY_MATCH_THRESHOLD = 0.75


def _fuzzy_match_tool_name(
    hallucinated: str,
    available: list[str],
) -> str | None:
    """Return the best-matching available tool name if above threshold.

    Uses ``SequenceMatcher`` from the stdlib.  A ratio >= 0.75 catches
    common Gemini hallucinations like ``markitdown_toolkit_convert_to_markdown``
    for the actual ``markitdown_convert_to_markdown`` (~0.85 ratio).
    """
    best_name: str | None = None
    best_ratio = 0.0
    for name in available:
        ratio = SequenceMatcher(None, hallucinated, name).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_name = name
    if best_ratio >= _FUZZY_MATCH_THRESHOLD:
        return best_name
    return None


def _try_autocorrect_tool_calls(
    response: AIMessage,
    available_tool_names: list[str],
    node_name: str,
    model_label: str,
) -> AIMessage | None:
    """Attempt to rewrite hallucinated tool names to their correct counterparts.

    Returns a corrected ``AIMessage`` when **every** undeclared tool call
    can be fuzzy-matched to a declared tool.  Returns ``None`` when any
    call cannot be matched, signalling the caller to fall through to the
    retry-nudge path.
    """
    tool_calls = getattr(response, "tool_calls", None) or []
    if not tool_calls:
        return None

    available_set = set(available_tool_names)
    corrected_calls: list[dict] = []
    corrections: list[tuple[str, str]] = []

    for tc in tool_calls:
        name = tc.get("name", "")
        if name in available_set:
            corrected_calls.append(tc)
            continue
        match = _fuzzy_match_tool_name(name, available_tool_names)
        if match is None:
            return None
        corrected_call = dict(tc)
        corrected_call["name"] = match
        corrected_calls.append(corrected_call)
        corrections.append((name, match))

    if not corrections:
        return None

    for old, new in corrections:
        logger.info(
            "Agent '%s' [%s]: auto-corrected tool name '%s' -> '%s'",
            node_name, model_label, old, new,
        )

    corrected = AIMessage(
        content=response.content or "\u200b",
        tool_calls=corrected_calls,
        additional_kwargs={
            **response.additional_kwargs,
            "autocorrected_tool_names": corrections,
        },
    )
    meta = dict(getattr(response, "response_metadata", None) or {})
    meta.pop("finish_reason", None)
    corrected.response_metadata = meta
    return corrected


def _is_malformed_function_call(response: AIMessage) -> bool:
    """Detect Gemini finish reasons that indicate a broken tool call.

    ``MALFORMED_FUNCTION_CALL`` — the model generated tool-call JSON
    that failed to parse.
    ``UNEXPECTED_TOOL_CALL`` — the model tried to call a tool that was
    not declared in the API request's ``tools`` parameter.

    Both return empty content, 0 completion tokens, and no usable
    ``tool_calls``.  LangChain surfaces these as a normal ``AIMessage``
    so they silently terminate the ReAct loop instead of being retried.
    """
    meta = getattr(response, "response_metadata", None) or {}
    return meta.get("finish_reason") in _RETRYABLE_FINISH_REASONS


def _joined(first: str | list, second: str | list) -> str | list:
    """The contents of two messages as one. An image stays one, as its address in the text is of no use to a model."""
    parts = []
    for content in filter(None, (first, second)):
        parts += content if isinstance(content, list) else [{"type": "text", "text": content}]
    if any(isinstance(part, dict) and part.get("type") != "text" for part in parts):
        return parts
    return f"{extract_text_content(first)}\n\n{extract_text_content(second)}"


class GeminiNormalizer(MessageNormalizer):
    """Handle Gemini's content format and role-alternation requirements."""

    def normalize_ai_message(self, msg: AIMessage) -> AIMessage:
        """Ensure AIMessage.content is a plain, non-empty string.

        Gemini via LiteLLM may return content as a list of strings, a list of
        content-block dicts, or even an empty list / None when the response
        consists solely of tool calls.

        Image blocks (``{"type": "image_url", ...}``) are extracted into
        ``additional_kwargs["images"]`` so that the downstream
        ``extract_and_upload_images`` pipeline can upload them to storage and
        inject stable markdown links.

        Thinking / reasoning blocks (``{"type": "thinking", ...}``) are
        silently dropped — they carry no user-facing content and pollute
        downstream text checks (e.g. image-generation bypass) when
        str()-ified.
        """
        content = msg.content
        if isinstance(content, list):
            text_parts: list[str] = []
            image_blocks: list[dict] = []
            for el in content:
                if isinstance(el, str):
                    text_parts.append(el)
                elif isinstance(el, dict) and "text" in el:
                    text_parts.append(el["text"])
                elif isinstance(el, dict) and el.get("type") == "image_url":
                    image_blocks.append(el)
                elif isinstance(el, dict) and el.get("type") in _THINKING_BLOCK_TYPES:
                    continue
                else:
                    text_parts.append(str(el))
            msg.content = "".join(text_parts)
            if image_blocks:
                existing = msg.additional_kwargs.get("images") or []
                msg.additional_kwargs["images"] = existing + image_blocks

        if not msg.content and getattr(msg, "tool_calls", None):
            msg.content = "\u200b"

        return msg

    def normalize_all_messages(self, messages: list) -> list:
        """Normalize all messages in-place.

        HumanMessages with multimodal content (image_url blocks) are preserved
        so agents can see uploaded images.  For AI messages, image_url blocks
        are extracted into ``additional_kwargs["images"]`` and the remaining
        content is collapsed to a plain string (LiteLLM's Gemini formatter
        crashes on list content).
        """
        for msg in messages:
            content = getattr(msg, "content", None)
            if isinstance(content, list):
                if isinstance(msg, HumanMessage) and any(
                    isinstance(el, dict) and el.get("type") == "image_url"
                    for el in content
                ):
                    continue
                text_parts: list[str] = []
                image_blocks: list[dict] = []
                for el in content:
                    if isinstance(el, str):
                        text_parts.append(el)
                    elif isinstance(el, dict) and "text" in el:
                        text_parts.append(el["text"])
                    elif (
                        isinstance(msg, AIMessage)
                        and isinstance(el, dict)
                        and el.get("type") == "image_url"
                    ):
                        image_blocks.append(el)
                    elif isinstance(el, dict) and el.get("type") in _THINKING_BLOCK_TYPES:
                        continue
                if text_parts:
                    msg.content = "".join(text_parts)
                else:
                    msg.content = ""
                if image_blocks and isinstance(msg, AIMessage):
                    existing = msg.additional_kwargs.get("images") or []
                    msg.additional_kwargs["images"] = existing + image_blocks
            if (
                isinstance(msg, AIMessage)
                and not getattr(msg, "content", None)
                and getattr(msg, "tool_calls", None)
            ):
                msg.content = "\u200b"
        return messages

    @staticmethod
    def flatten_multimodal_for_tools(messages: list) -> list:
        """Convert multimodal HumanMessages to text-only when tools are bound.

        Gemini struggles to produce valid function calls when the input
        contains ``image_url`` content blocks alongside tool declarations.
        This method extracts the image URL into a plain-text reference so
        the model can pass it to tools that accept an image URL
        without entering the (buggy) multimodal + tool-calling code path.
        """
        for msg in messages:
            if not isinstance(msg, HumanMessage):
                continue
            content = getattr(msg, "content", None)
            if not isinstance(content, list):
                continue

            has_image = any(
                isinstance(el, dict) and el.get("type") == "image_url"
                for el in content
            )
            if not has_image:
                continue

            text_parts: list[str] = []
            for el in content:
                if isinstance(el, str):
                    text_parts.append(el)
                elif isinstance(el, dict) and el.get("type") == "text":
                    text_parts.append(el.get("text", ""))
                elif isinstance(el, dict) and el.get("type") == "image_url":
                    url = (el.get("image_url") or {}).get("url", "")
                    if url:
                        text_parts.append(f"\n[Attached image URL: {url}]")
                else:
                    text_parts.append(str(el))
            msg.content = "\n".join(p for p in text_parts if p)

        return messages

    def strip_foreign_tool_messages(
        self, messages: list, known_tool_names: set[str],
    ) -> list:
        """Remove tool-call / tool-result messages for tools this agent doesn't own.

        Gemini requires every ``functionCall`` in the conversation to have a
        matching function declaration.
        """
        if not known_tool_names:
            return [
                m for m in messages
                if not isinstance(m, ToolMessage)
                and not (isinstance(m, AIMessage) and getattr(m, "tool_calls", None))
            ]

        foreign_call_ids: set[str] = set()
        filtered: list = []

        for msg in messages:
            if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                own = [c for c in msg.tool_calls if c.get("name", "") in known_tool_names]
                foreign = [c for c in msg.tool_calls if c.get("name", "") not in known_tool_names]
                foreign_call_ids.update(c.get("id", "") for c in foreign)

                if own:
                    new_msg = AIMessage(
                        content=msg.content or "\u200b",
                        tool_calls=own,
                        additional_kwargs=dict(msg.additional_kwargs),
                    )
                    filtered.append(new_msg)
                elif msg.content and str(msg.content).strip() and str(msg.content).strip() != "\u200b":
                    filtered.append(AIMessage(
                        content=msg.content,
                        additional_kwargs=dict(msg.additional_kwargs),
                    ))
                continue

            if isinstance(msg, ToolMessage):
                if getattr(msg, "tool_call_id", "") in foreign_call_ids:
                    continue
                if getattr(msg, "name", "") and msg.name not in known_tool_names:
                    continue

            filtered.append(msg)

        return filtered

    def merge_consecutive_messages(self, messages: list) -> list:
        """Collapse consecutive messages of the same role.

        Gemini requires strictly alternating user/model roles.  AI messages
        that carry tool calls are never merged so that the tool-call /
        tool-result pairing remains intact.

        The messages given are the stored ones, so they stay as they are.
        """
        if not messages:
            return messages

        merged: list = []
        for msg in messages:
            if not merged:
                merged.append(msg)
                continue

            prev = merged[-1]

            if isinstance(msg, HumanMessage) and isinstance(prev, HumanMessage):
                merged[-1] = prev.model_copy(update={"content": _joined(prev.content, msg.content)})
                continue

            if (
                isinstance(msg, AIMessage)
                and isinstance(prev, AIMessage)
                and not getattr(msg, "tool_calls", None)
                and not getattr(prev, "tool_calls", None)
            ):
                prev_text = extract_text_content(prev.content)
                msg_text = extract_text_content(msg.content)
                merged[-1] = prev.model_copy(update={"content": f"{prev_text}\n\n{msg_text}"})
                continue

            merged.append(msg)

        return merged


_FALLBACK_TIER_LABELS = ("secondary", "tertiary", "fallback-3", "fallback-4")


async def _retry_gemini_model(
    llm: Any,
    messages: list[Any],
    *,
    node_name: str,
    model_label: str = "primary",
    max_attempts: int = _LLM_RETRY_ATTEMPTS,
    base_delay: float = _LLM_RETRY_BASE_DELAY,
    call_timeout: int | None = None,
    available_tool_names: list[str] | None = None,
) -> AIMessage:
    """Try a single Gemini LLM with empty-generation and transient retries.

    Raises after ``_TRANSIENT_MAX_RETRIES`` consecutive transient failures.
    Returns a soft fallback ``AIMessage`` when empty-generation retries are
    exhausted (IndexError).  Non-transient errors are re-raised immediately.

    Each ``ainvoke`` is wrapped with ``asyncio.wait_for`` so a hung API
    call cannot block the worker indefinitely.
    """
    if call_timeout is None:
        from app.utils.config import get_llm_call_timeout
        call_timeout = get_llm_call_timeout()

    empty_gen_failures = 0
    transient_failures = 0
    malformed_fc_failures = 0

    while True:
        try:
            result = await asyncio.wait_for(
                llm.ainvoke(messages), timeout=call_timeout,
            )
            if _is_malformed_function_call(result):
                malformed_fc_failures += 1
                finish = (getattr(result, "response_metadata", None) or {}).get(
                    "finish_reason", "MALFORMED_FUNCTION_CALL"
                )
                if malformed_fc_failures >= _MALFORMED_FC_MAX_RETRIES:
                    logger.warning(
                        "Agent '%s' [%s]: %s persisted after %d "
                        "attempts; raising to trigger fallback chain.",
                        node_name, model_label, finish, malformed_fc_failures,
                    )
                    raise MalformedFunctionCallError(
                        f"{finish} persisted after "
                        f"{malformed_fc_failures} attempts on {model_label}"
                    )

                if finish == "UNEXPECTED_TOOL_CALL":
                    undeclared = _extract_unexpected_tool_names(result)

                    if undeclared and available_tool_names:
                        corrected = _try_autocorrect_tool_calls(
                            result, available_tool_names, node_name, model_label,
                        )
                        if corrected is not None:
                            return corrected

                    if undeclared:
                        nudge_text = _build_unexpected_tool_nudge(
                            undeclared, available_tool_names,
                        )
                        if messages and isinstance(messages[-1], HumanMessage):
                            merged = _joined(messages[-1].content, nudge_text)
                            messages = [*messages[:-1], HumanMessage(content=merged)]
                        else:
                            messages = [*messages, HumanMessage(content=nudge_text)]
                        logger.info(
                            "Agent '%s' [%s]: UNEXPECTED_TOOL_CALL for %s — "
                            "injecting nudge for retry",
                            node_name, model_label, ", ".join(undeclared),
                        )
                elif finish == "MALFORMED_FUNCTION_CALL":
                    nudge_text = _MALFORMED_FC_NUDGE
                    if messages and isinstance(messages[-1], HumanMessage):
                        merged = _joined(messages[-1].content, nudge_text)
                        messages = [*messages[:-1], HumanMessage(content=merged)]
                    else:
                        messages = [*messages, HumanMessage(content=nudge_text)]
                    logger.info(
                        "Agent '%s' [%s]: MALFORMED_FUNCTION_CALL — "
                        "injecting nudge for retry",
                        node_name, model_label,
                    )

                if malformed_fc_failures >= 2:
                    messages = _truncate_tool_messages(messages, node_name)
                logger.warning(
                    "Agent '%s' [%s]: %s (attempt %d/%d), retrying…",
                    node_name, model_label, finish,
                    malformed_fc_failures, _MALFORMED_FC_MAX_RETRIES,
                )
                await asyncio.sleep(base_delay * malformed_fc_failures)
                continue
            return result
        except asyncio.TimeoutError:
            transient_failures += 1
            logger.warning(
                "Agent '%s' [%s]: LLM call timed out after %ds (attempt %d/%d)",
                node_name, model_label, call_timeout,
                transient_failures, _TRANSIENT_MAX_RETRIES,
            )
            if transient_failures >= _TRANSIENT_MAX_RETRIES:
                raise
            delay = min(
                _TRANSIENT_BASE_DELAY * (2 ** (transient_failures - 1)),
                _TRANSIENT_MAX_DELAY,
            )
            await asyncio.sleep(delay + random.uniform(0, delay * 0.25))
        except IndexError:
            empty_gen_failures += 1
            if empty_gen_failures >= max_attempts:
                logger.error(
                    "Agent '%s' [%s]: LLM returned empty generations on all %d attempts; "
                    "returning fallback response.",
                    node_name, model_label, max_attempts,
                )
                return AIMessage(
                    content=(
                        "I was unable to process the previous tool results due to a "
                        "content processing limitation. Let me try a different approach."
                    ),
                )

            if empty_gen_failures >= 2:
                messages = _truncate_tool_messages(messages, node_name)

            logger.warning(
                "Agent '%s' [%s]: LLM returned empty generations (attempt %d/%d), retrying…",
                node_name, model_label, empty_gen_failures, max_attempts,
            )
            await asyncio.sleep(base_delay * empty_gen_failures)
        except Exception as exc:
            if not is_transient_llm_error(exc):
                raise
            transient_failures += 1
            if transient_failures >= _TRANSIENT_MAX_RETRIES:
                logger.error(
                    "Agent '%s' [%s]: transient LLM error persisted after %d attempts: %s",
                    node_name, model_label, transient_failures, type(exc).__name__,
                )
                raise

            if is_rate_limit_error(exc):
                server_delay = parse_retry_delay(exc, default=0.0)
                delay = max(server_delay + 1.0, _TRANSIENT_BASE_DELAY * (2 ** (transient_failures - 1)))
            else:
                delay = _TRANSIENT_BASE_DELAY * (2 ** (transient_failures - 1))

            delay = min(delay, _TRANSIENT_MAX_DELAY)
            jitter = random.uniform(0, delay * 0.25)
            wait = delay + jitter
            logger.warning(
                "Agent '%s' [%s]: transient LLM error (attempt %d/%d), retrying in %.1fs: %s",
                node_name, model_label, transient_failures, _TRANSIENT_MAX_RETRIES, wait, type(exc).__name__,
            )
            await asyncio.sleep(wait)


class GeminiInvokeStrategy(InvokeStrategy):
    """Retry on empty-generation ``IndexError`` and transient API errors.

    On the second empty-generation retry, ``ToolMessage`` contents are
    truncated to ``_RETRY_TRUNCATE_CHARS`` so the LLM receives a lighter
    context that is more likely to produce a valid response.

    When *fallback_llm_factories* are supplied and the primary model fails
    for any reason (transient or otherwise), each factory is tried in
    priority order before giving up.
    """

    async def invoke_with_retry(
        self,
        llm: Any,
        messages: list[Any],
        *,
        node_name: str = "",
        max_attempts: int = _LLM_RETRY_ATTEMPTS,
        base_delay: float = _LLM_RETRY_BASE_DELAY,
        fallback_llm_factories: list[FallbackLLMFactory] | None = None,
        available_tool_names: list[str] | None = None,
    ) -> AIMessage:
        try:
            return await _retry_gemini_model(
                llm, messages,
                node_name=node_name, model_label="primary",
                max_attempts=max_attempts, base_delay=base_delay,
                available_tool_names=available_tool_names,
            )
        except Exception as primary_exc:
            if not fallback_llm_factories:
                raise

            logger.warning(
                "Agent '%s': primary Gemini LLM failed (%s: %s), trying fallback models",
                node_name, type(primary_exc).__name__, type(primary_exc).__name__,
            )
            last_exc = primary_exc
            from app.utils.llm_compat.fallback_sanitizer import sanitize_messages_for_fallback
            sanitized = sanitize_messages_for_fallback(messages)
            for idx, factory in enumerate(fallback_llm_factories):
                tier = _FALLBACK_TIER_LABELS[idx] if idx < len(_FALLBACK_TIER_LABELS) else f"fallback-{idx}"
                try:
                    fallback_llm = await factory()
                except Exception as build_exc:
                    logger.warning(
                        "Agent '%s': failed to build %s fallback LLM: %s",
                        node_name, tier, type(build_exc).__name__,
                    )
                    continue

                logger.info(
                    "Agent '%s': falling back to %s LLM after primary failed",
                    node_name, tier,
                )
                try:
                    response = await _retry_gemini_model(
                        fallback_llm, sanitized,
                        node_name=node_name, model_label=tier,
                        max_attempts=max_attempts, base_delay=base_delay,
                        available_tool_names=available_tool_names,
                    )
                    response.additional_kwargs["fallback_model"] = tier
                    return response
                except Exception as fb_exc:
                    logger.warning(
                        "Agent '%s': %s fallback LLM also failed: %s",
                        node_name, tier, type(fb_exc).__name__,
                    )
                    last_exc = fb_exc
                    continue

            raise last_exc


def _truncate_tool_messages(
    messages: list[Any],
    node_name: str,
    limit: int = _RETRY_TRUNCATE_CHARS,
) -> list[Any]:
    """Return a shallow copy of *messages* with oversized ToolMessage content truncated.

    Uses link-aware truncation so signed download URLs and markdown links are not
    dropped when the body is shortened (critical for document-generation tools).
    """
    truncated: list[Any] = []
    for msg in messages:
        if isinstance(msg, ToolMessage) and len(getattr(msg, "content", "") or "") > limit:
            original_len = len(msg.content)
            new_content = truncate_preserving_links(msg.content, limit=limit)
            new_content = f"{new_content}\n...[truncated from {original_len} chars for retry]"
            logger.warning(
                "Agent '%s': truncating ToolMessage '%s' from %d to %d chars for retry",
                node_name, getattr(msg, "name", ""), original_len, limit,
            )
            truncated.append(ToolMessage(
                content=new_content,
                tool_call_id=getattr(msg, "tool_call_id", ""),
                name=getattr(msg, "name", ""),
            ))
        else:
            truncated.append(msg)
    return truncated
