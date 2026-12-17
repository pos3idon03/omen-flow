"""Shared tool-failure recovery middleware for all execution modes.

Encapsulates the multi-layered recovery strategy that was previously
inlined in ``solo_loop.py``:

1. **Error classification** — handled upstream by ``tool_error_classifier``
2. **Permanent failure counting** — track per-tool permanent error streaks
3. **Early recovery hint** — on 1st permanent fail, inject past lessons
4. **Full recovery prompt** — on threshold hit, inject schema + siblings + lessons
5. **Human escalation** — after recovery attempts exhausted, request guidance

All tool-calling execution modes (solo, plan-execute, crew) instantiate
this middleware and call ``process_tool_results`` after each tool round.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import HumanMessage, ToolMessage

from app.features.workflow.agent_text import note
from app.features.workflow.memory_retriever import fetch_recovery_memories
from app.utils.logger import get_logger

from .tool_execution import check_tool_failure_escalation
from .tool_recovery import (
    _MAX_RECOVERY_ATTEMPTS,
    build_early_recovery_hint,
    build_recovery_prompt,
)

logger = get_logger(__name__)

_OF_THE_APP = {"retry": "tool"}  # the words of a failed tool stand in these messages, and are none of the user


@dataclass
class RecoveryAction:
    """Result of processing tool results through the recovery middleware."""

    type: Literal["continue", "nudge", "escalate"]
    extra_messages: list[Any] = field(default_factory=list)
    escalation_data: dict[str, Any] | None = None
    failed_tool: str = ""


class ToolRecoveryMiddleware:
    """Stateful recovery handler shared across execution modes.

    Tracks permanent-failure counts and recovery attempts across tool
    rounds within a single agent invocation.  After each batch of
    ``ToolMessage`` results the caller invokes ``process_tool_results``
    and acts on the returned ``RecoveryAction``.

    Parameters
    ----------
    tool_map:
        Name-to-tool mapping for the current agent.
    node_name:
        Agent/node identifier for logging.
    tool_name_to_skill_id:
        Maps tool names to their parent skill IDs (for memory lookup).
    max_recovery_attempts:
        How many recovery nudges to inject before escalating to human.
    """

    def __init__(
        self,
        *,
        tool_map: dict[str, Any],
        node_name: str,
        tool_name_to_skill_id: dict[str, str] | None = None,
        max_recovery_attempts: int = _MAX_RECOVERY_ATTEMPTS,
    ) -> None:
        self.tool_map = tool_map
        self.node_name = node_name
        self.tool_name_to_skill_id = tool_name_to_skill_id or {}
        self.max_recovery_attempts = max_recovery_attempts

        self.permanent_failure_counts: dict[str, int] = {}
        self.recovery_attempts: int = 0

    async def process_tool_results(
        self,
        tool_results: list[ToolMessage],
    ) -> RecoveryAction:
        """Analyse tool results and return the appropriate recovery action.

        Returns
        -------
        RecoveryAction
            - ``"continue"`` — no recovery needed; caller should append
              tool_results and proceed normally.
            - ``"nudge"`` — a recovery ``HumanMessage`` was generated;
              caller should append tool_results + extra_messages then
              re-invoke the LLM.
            - ``"escalate"`` — recovery attempts exhausted; caller should
              append tool_results + the escalation AIMessage and return
              with a failure status.
        """
        escalation = check_tool_failure_escalation(
            tool_results, self.permanent_failure_counts, self.node_name,
        )

        if escalation is not None:
            return await self._handle_escalation(escalation, tool_results)

        return await self._check_early_hint(tool_results)

    async def _handle_escalation(
        self,
        escalation: dict[str, Any],
        tool_results: list[ToolMessage],
    ) -> RecoveryAction:
        """Handle a tool that hit the permanent-failure threshold."""
        failed_tool = escalation.get("tool_name", "unknown")

        if self.recovery_attempts < self.max_recovery_attempts:
            self.recovery_attempts += 1
            error_content = escalation.get("prompt", "")
            error_category = escalation.get("error_category", "")

            logger.info(
                "Agent '%s' tool '%s' entering recovery (attempt %d/%d)",
                self.node_name, failed_tool,
                self.recovery_attempts, self.max_recovery_attempts,
            )

            past_lessons = await self._fetch_lessons(failed_tool, error_content)

            recovery_nudge = HumanMessage(
                content=build_recovery_prompt(
                    failed_tool, error_content, error_category,
                    self.tool_map,
                    past_lessons=past_lessons,
                ),
                additional_kwargs=_OF_THE_APP,
            )

            self.permanent_failure_counts.pop(failed_tool, None)

            return RecoveryAction(
                type="nudge",
                extra_messages=[recovery_nudge],
                failed_tool=failed_tool,
            )

        logger.warning(
            "Agent '%s' tool '%s' recovery exhausted (%d attempts)",
            self.node_name, failed_tool, self.recovery_attempts,
        )

        escalation_response = note(
            f"Tool '{failed_tool}' has failed repeatedly with a permanent error. "
            f"Recovery attempts exhausted. Waiting for human guidance.",
        )

        return RecoveryAction(
            type="escalate",
            extra_messages=[escalation_response],
            escalation_data=escalation,
            failed_tool=failed_tool,
        )

    async def _check_early_hint(
        self,
        tool_results: list[ToolMessage],
    ) -> RecoveryAction:
        """Check for first-time permanent failures and inject early hints."""
        for msg in tool_results:
            name = getattr(msg, "name", "") or ""
            extra = getattr(msg, "additional_kwargs", {}) or {}

            if not extra.get("is_permanent"):
                continue
            if self.permanent_failure_counts.get(name) != 1:
                continue
            if not self.tool_name_to_skill_id:
                continue

            skill_id = self.tool_name_to_skill_id.get(name, "")
            if not skill_id:
                continue

            error_content = getattr(msg, "content", "")
            lessons = await fetch_recovery_memories([skill_id], error_content)

            if lessons:
                hint = HumanMessage(
                    content=build_early_recovery_hint(name, error_content, lessons),
                    additional_kwargs=_OF_THE_APP,
                )
                return RecoveryAction(
                    type="nudge",
                    extra_messages=[hint],
                    failed_tool=name,
                )

        return RecoveryAction(type="continue")

    async def _fetch_lessons(self, tool_name: str, error_content: str) -> str:
        """Retrieve past lessons for a failed tool via memory search."""
        if not self.tool_name_to_skill_id:
            return ""
        skill_id = self.tool_name_to_skill_id.get(tool_name, "")
        if not skill_id:
            return ""
        return await fetch_recovery_memories([skill_id], error_content)
