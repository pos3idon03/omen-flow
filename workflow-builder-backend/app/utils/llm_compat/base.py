"""Abstract interfaces for vendor-specific LLM compatibility."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Coroutine
from typing import Any

from langchain_core.messages import AIMessage

FallbackLLMFactory = Callable[[], Coroutine[Any, Any, Any]]


class MessageNormalizer(ABC):
    """Transforms message lists to satisfy a specific LLM vendor's API constraints."""

    @abstractmethod
    def normalize_ai_message(self, msg: AIMessage) -> AIMessage:
        """Ensure a single AIMessage has vendor-safe content."""

    @abstractmethod
    def normalize_all_messages(self, messages: list) -> list:
        """Normalize every message in the conversation in-place."""

    @abstractmethod
    def strip_foreign_tool_messages(
        self, messages: list, known_tool_names: set[str],
    ) -> list:
        """Remove tool-call / tool-result messages for tools this agent doesn't own."""

    @abstractmethod
    def merge_consecutive_messages(self, messages: list) -> list:
        """Collapse consecutive same-role messages when the vendor requires alternating roles."""

    def prepare_for_llm(
        self, messages: list, known_tool_names: set[str],
    ) -> list:
        """Full pipeline: normalize -> strip foreign -> merge."""
        self.normalize_all_messages(messages)
        messages = self.strip_foreign_tool_messages(messages, known_tool_names)
        messages = self.merge_consecutive_messages(messages)
        return messages


class InvokeStrategy(ABC):
    """Wraps ``llm.ainvoke`` with vendor-appropriate retry / recovery logic."""

    @abstractmethod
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
        """Call the LLM with retries suited to this vendor's failure modes.

        When *fallback_llm_factories* is provided and the primary LLM
        fails for any reason (transient or non-transient), each factory
        is tried in order.  A factory is an ``async def`` that returns a
        ready-to-use LLM instance (including any tool bindings).

        When *available_tool_names* is provided, vendors that support it
        may use the names for fuzzy-matching tool-call corrections (e.g.
        correcting a hallucinated tool name to the closest declared one).
        """
