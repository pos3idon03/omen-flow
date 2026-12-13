"""Default (no-op) normalizer and invoke strategy for non-Gemini vendors.

OpenAI, Anthropic, and other providers generally handle mixed content,
foreign tool messages, and consecutive same-role messages without issues.
These implementations are intentionally minimal pass-throughs, but still
retry on transient API errors (503, 429) with exponential backoff.

When fallback LLM factories are provided, *any* failure that exhausts
retries on the primary model triggers automatic fallback to the secondary
and then tertiary system LLMs.  This includes non-transient errors such
as authentication failures, invalid models, and content-policy violations.
"""

import asyncio
import random
from typing import Any

from langchain_core.messages import AIMessage

from app.utils.llm_compat.base import FallbackLLMFactory, InvokeStrategy, MessageNormalizer
from app.utils.llm_compat.transient_errors import (
    is_rate_limit_error,
    is_transient_llm_error,
    parse_retry_delay,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

_TRANSIENT_MAX_RETRIES = 4
_TRANSIENT_BASE_DELAY = 2.0
_TRANSIENT_MAX_DELAY = 60.0

_FALLBACK_TIER_LABELS = ("secondary", "tertiary", "fallback-3", "fallback-4")


class DefaultNormalizer(MessageNormalizer):
    """Pass-through normalizer for vendors that don't need special handling."""

    def normalize_ai_message(self, msg: AIMessage) -> AIMessage:
        return msg

    def normalize_all_messages(self, messages: list) -> list:
        return messages

    def strip_foreign_tool_messages(
        self, messages: list, known_tool_names: set[str],
    ) -> list:
        return messages

    def merge_consecutive_messages(self, messages: list) -> list:
        return messages


async def _retry_single_model(
    llm: Any,
    messages: list[Any],
    *,
    node_name: str,
    model_label: str = "primary",
    call_timeout: int | None = None,
) -> AIMessage:
    """Try a single LLM with transient-error retries and exponential backoff.

    Raises after ``_TRANSIENT_MAX_RETRIES`` consecutive transient failures.
    Non-transient errors are re-raised immediately.

    Each ``ainvoke`` is wrapped with ``asyncio.wait_for`` so a hung API
    call cannot block the worker indefinitely.
    """
    if call_timeout is None:
        from app.utils.config import get_llm_call_timeout
        call_timeout = get_llm_call_timeout()

    transient_failures = 0
    while True:
        try:
            return await asyncio.wait_for(
                llm.ainvoke(messages), timeout=call_timeout,
            )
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


class DefaultInvokeStrategy(InvokeStrategy):
    """Invoke with transient-error retry, exponential backoff, and model fallback."""

    async def invoke_with_retry(
        self,
        llm: Any,
        messages: list[Any],
        *,
        node_name: str = "",
        max_attempts: int = 3,
        base_delay: float = 1.0,
        fallback_llm_factories: list[FallbackLLMFactory] | None = None,
        available_tool_names: list[str] | None = None,
    ) -> AIMessage:
        try:
            return await _retry_single_model(
                llm, messages, node_name=node_name, model_label="primary",
            )
        except Exception as primary_exc:
            if not fallback_llm_factories:
                raise

            logger.warning(
                "Agent '%s': primary LLM failed (%s: %s), trying fallback models",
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
                    response = await _retry_single_model(
                        fallback_llm, sanitized, node_name=node_name, model_label=tier,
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
