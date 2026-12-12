"""A guarded tool for agents whose loop belongs to a library (deep agent mode).

``reviewed_calls`` stops an agent between its turns. A library's loop cannot be
stopped there, but it runs each call as a step of its own graph. So here the tool
asks, each time it is called, before anything happens. LangGraph repeats only
that step after the answer, with the stored call. The library hands the same tool
to its subagents, so they ask as well.
"""

from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.types import interrupt

from .reviewed_calls import answer_call, refuse
from .tool_execution import build_guard_data, needs_review


class ReviewedTool(BaseTool):
    """``inner``, with a reviewer in front of it. Only complete tool calls reach it."""

    inner: Any
    guard: dict[str, Any]
    node_name: str
    can_wait: bool

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        call = input if isinstance(input, dict) and input.get("type") == "tool_call" else None
        if call is None or not self.can_wait:
            return refuse(call or {"name": self.name})

        async def run_call(_: dict[str, Any]) -> ToolMessage:
            return await self.inner.ainvoke(call, config, **kwargs)

        ask = build_guard_data(
            self.name, call.get("args") or {}, self.node_name, self.guard, call.get("id") or "",
        )
        return (await answer_call(call, ask, interrupt(ask), run_call))[0]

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
) -> Any:
    """``tool``, behind a reviewer when its skill is guarded or its name is in ``always``.

    Without ``can_wait`` nobody can be asked, and each call is refused.
    """
    name = getattr(tool, "name", "")
    if not (needs_review(name, guard_configs) or name in always):
        return tool
    return ReviewedTool(
        name=name, description=tool.description, args_schema=tool.args_schema or tool.get_input_schema(),
        inner=tool, guard=guard_configs.get(name) or {}, node_name=node_name, can_wait=can_wait,
    )
