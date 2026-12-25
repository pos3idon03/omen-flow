"""A guarded tool for agents whose loop belongs to a library (deep agent mode).

``reviewed_calls`` stops an agent between its turns. A library's loop cannot be
stopped there, but it runs each call as a step of its own graph. So here the tool
asks, each time it is called, before anything happens. LangGraph repeats only
that step after the answer, with the stored call. The library hands the same tool
to its subagents, so they ask as well.

The tools are made anew after each pause, from settings that may have changed.
``Reviews`` holds what was asked before it: those tools always keep their reviewer.
"""

from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphInterrupt
from langgraph.types import interrupt

from app.features.claims.corrections import why_not_usable
from app.features.tools.connected_apps.catalogue import own_account
from app.features.workflow.live_status import tell_tool

from .reviewed_calls import answer_call, ask_key, call_key, is_approval, is_rejected, not_run, refuse
from .tool_execution import build_guard_data

_REJECTED_BEFORE = "rejected_before"  # in a question: how many calls of this run were rejected before it
_WHO_IS_ASKED = ("notification_channel", "slack_channel_id", "slack_bot_id", "operational_role_id")


class Reviews:
    """The questions an agent paused with, and how many of its calls were rejected in this run.

    The count is part of each question, because nothing else of a library's
    agent is stored when it pauses.
    """

    def __init__(self, questions: list[tuple[dict[str, Any], Any]]) -> None:
        self.asked = {ask_key(ask): ask for ask, _ in questions}
        self._before = max((ask.get(_REJECTED_BEFORE, 0) for ask in self.asked.values()), default=0)
        self._rejected = {ask_key(ask) for ask, given in questions if given is not None and not is_approval(given)}

    @property
    def rejected(self) -> int:
        return self._before + len(self._rejected)

    def count_rejection(self, call: dict[str, Any]) -> None:
        self._rejected.add(call_key(call))  # once, also when the answer was counted at the start

    def settings_of(self, tool_name: str) -> dict[str, Any] | None:
        """Who was asked about this tool. None when nobody was."""
        ask = next((ask for ask in self.asked.values() if ask.get("tool_name") == tool_name), None)
        return ask and {key: ask[key] for key in _WHO_IS_ASKED if ask.get(key)}


class ReviewedTool(BaseTool):
    """``inner``, with a reviewer in front of it. Only complete tool calls reach it."""

    inner: Any
    guard: dict[str, Any]
    node_name: str
    can_wait: bool
    reviews: Any
    max_rejections: int

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        call = input if isinstance(input, dict) and input.get("type") == "tool_call" else None
        if call is None or not self.can_wait:
            return refuse(call or {"name": self.name})
        if why := why_not_usable(self.name, call.get("args") or {}):
            return not_run(call, why)

        async def run_call(_: dict[str, Any]) -> ToolMessage:
            tell_tool(self.name)
            return await self.inner.ainvoke(call, config, **kwargs)

        asked = self.reviews.asked.get(call_key(call))
        ask = asked or build_guard_data(
            self.name, call.get("args") or {}, self.node_name, self.guard, call.get("id") or "",
        ) | own_account(self.inner)
        try:
            answer = interrupt({**ask, _REJECTED_BEFORE: self.reviews.rejected})
        except GraphInterrupt:  # there is no answer yet
            if self.reviews.rejected < self.max_rejections:
                raise
            return not_run(call, (
                f"reviewers have rejected {self.reviews.rejected} actions in this run, so nobody was asked about "
                f"'{self.name}' and it was not run. Stop calling tools that need an approval. Finish with what "
                "you have, and say what was not done."
            ))
        # An answer belongs to a stored question. Without one that fits this call, nothing runs.
        message, _ = await answer_call(call, asked or {}, answer, run_call)
        if is_rejected(message):
            self.reviews.count_rejection(call)
        return message

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return refuse(input if isinstance(input, dict) else {"name": self.name})

    def _run(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("a guarded tool runs only through ainvoke")


def review_tool(
    tool: Any,
    *,
    guard_configs: dict[str, dict[str, Any]],
    always: list[str],
    node_name: str,
    can_wait: bool,
    reviews: Reviews,
    max_rejections: int,
) -> Any:
    """``tool``, behind a reviewer when its skill is guarded, its name is in ``always`` or ``reviews`` has asked about it.

    Without ``can_wait`` nobody can be asked, and each call is refused.
    """
    name = getattr(tool, "name", "")
    asked = reviews.settings_of(name)
    if not (name in guard_configs or name in always or asked is not None):
        return tool
    return ReviewedTool(
        name=name, description=tool.description, args_schema=tool.args_schema or tool.get_input_schema(),
        inner=tool, guard=guard_configs.get(name) or asked or {}, node_name=node_name, can_wait=can_wait,
        reviews=reviews, max_rejections=max_rejections,
    )
