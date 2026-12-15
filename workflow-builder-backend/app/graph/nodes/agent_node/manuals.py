"""The manuals of the toolkits: an agent has one from the first result of a tool on, unless it is in its prompt already.

They are put into a copy of what a model is given, just before it is asked, and are kept nowhere. What was used is seen
in the results of the tools, so this is right after a pause too.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import SystemMessage, ToolMessage

from app.features.workflow.prompt_builder import TOOL_RECOVERY_ADDENDUM, belongs_in_prompt, in_frames, manual_of
from app.features.workflow.tool_relevance import score_tool_relevance
from app.utils.llm_compat.shared import joined_content

from .reviewed_calls import is_rejected


@dataclass(frozen=True)
class Manuals:
    metadata: list[dict[str, Any]]  # of each toolkit of the agent
    owners: dict[str, str]  # tool name -> the toolkit that it belongs to
    in_prompt: frozenset[str]  # the toolkits whose manual is in the prompt of the agent

    def added_to(self, messages: list[Any], said: list[Any], tools: Collection[str], step: str = "") -> list[Any]:
        """These messages with the manuals that the model needs now, see ``system_message``."""
        at = next((i for i, m in enumerate(messages) if isinstance(m, SystemMessage)), None)
        system = self.system_message(None if at is None else messages[at], said, tools, step)
        if at is None:
            return [system, *messages] if system else messages
        return [*messages[:at], system, *messages[at + 1:]]

    def system_message(
        self, message: SystemMessage | None, said: list[Any], tools: Collection[str], step: str = "",
    ) -> SystemMessage | None:
        """This message with the manuals for this ``step`` of a plan, and of the toolkits whose ``tools`` were used in ``said``.

        ``said`` must be whole, also when the model gets a shortened form of it. Each manual is there once, in the order
        of the first use, so that the text only grows from one call to the next.
        """
        needed = score_tool_relevance(step, self.metadata) if step else set()
        toolkits = [meta for meta in self.metadata if meta.get("source_tool") in needed]
        for result in said:
            if isinstance(result, ToolMessage) and not is_rejected(result) and result.name in tools:
                toolkits += self._toolkit_of(result.name)
        found = (manual_of(meta) for meta in toolkits if _id(meta) not in self.in_prompt)
        manuals = dict.fromkeys(manual for manual in found if manual)
        if not manuals:
            return message
        # Before the manuals, as the text must only grow. The prompt has it when it has a manual.
        recovery = [] if message and TOOL_RECOVERY_ADDENDUM in message.text else [TOOL_RECOVERY_ADDENDUM.strip()]
        text = "\n\n".join([*recovery, "## Manuals of your toolkits", in_frames(manuals)])
        if message is None:
            return SystemMessage(content=text)
        return message.model_copy(update={"content": joined_content(message.content, text)})

    def _toolkit_of(self, tool: str) -> list[dict[str, Any]]:
        owner = self.owners.get(tool)
        return [
            meta for meta in self.metadata
            if owner is not None and (meta.get("tool_id") or "") == owner and tool in (meta.get("tool_names") or [])
        ][:1]


def manuals_of(metadata: list[dict[str, Any]], owners: dict[str, str], relevant_sources: set[str]) -> Manuals:
    return Manuals(metadata, owners, frozenset(_id(m) for m in metadata if belongs_in_prompt(m, relevant_sources)))


def _id(meta: dict[str, Any]) -> str:
    return str(meta.get("tool_id") or meta.get("name"))
