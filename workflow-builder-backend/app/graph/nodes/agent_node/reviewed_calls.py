"""An agent's work in steps, so that it can wait for a reviewer in the middle.

A node that pauses runs again from its beginning when it is answered. An agent
must not: its model would be called again and could ask for something else than
was approved. So the agent node runs a small graph of its own. ``work`` lets the
agent go on until its turn has calls for a reviewer, and stores them with the
whole conversation. ``review`` then asks about one call, and runs exactly that
stored call when it is approved. An answer is used in the step that asked, so it
can reach no other call and nothing of it is left for a later one.

The checkpoints belong to the graph around the node: the inner graph has no
checkpointer of its own, which makes LangGraph use that one.
"""

import hashlib
import json
from typing import Any, Awaitable, Callable, TypedDict

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.utils.logger import get_logger

logger = get_logger(__name__)

_APPROVALS = frozenset({"approved", "approve", "yes", "true"})
_STEP_LIMIT = 10_000  # the agent's own limit on tool rounds ends the run long before


class AgentRun(TypedDict, total=False):
    transcript: list[Any]  # what the agent and its tools said in this run
    waiting: list[dict[str, Any]]  # what must happen before the agent goes on: {"ask", "call"}
    actions: list[str]
    result: dict[str, Any]  # what the node returns


# Continues the agent after ``transcript``. Returns ``result`` when it is done,
# else the longer ``transcript`` and what is ``waiting``.
Work = Callable[[list[Any]], Awaitable[AgentRun]]
RunCall = Callable[[dict[str, Any]], Awaitable[ToolMessage]]


def arguments_digest(args: dict[str, Any]) -> str:
    """The same text for the same arguments, whole: what a person is shown may be cut."""
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


def can_wait() -> bool:
    """Whether the graph that runs now keeps checkpoints, so it can pause and continue.

    LangGraph has no public name for this. Without the key the answer is no, and
    guarded tools are refused.
    """
    try:
        return get_config()["configurable"].get("__pregel_checkpointer") is not None
    except RuntimeError:  # not in a graph
        return False


def is_rejected(message: Any) -> bool:
    """Whether this is the result of a call that a reviewer rejected."""
    return isinstance(message, ToolMessage) and bool(message.additional_kwargs.get("rejected_by_reviewer"))


def _not_run(call: dict[str, Any], reason: str, **extra: Any) -> ToolMessage:
    return ToolMessage(
        content=f"Error: {reason}", tool_call_id=call.get("id") or "", name=call.get("name", ""),
        additional_kwargs=extra,
    )


def refuse(call: dict[str, Any]) -> ToolMessage:
    """The result of a guarded call in a run that cannot wait for an answer."""
    return _not_run(call, (
        f"'{call.get('name', '')}' needs a reviewer's approval, and this run cannot wait for one, "
        "so it was not run. Do not try it again here."
    ))


def _decision(answer: Any) -> tuple[bool, str]:
    """``(approved, feedback)``. Whatever is not clearly an approval is a rejection."""
    text = str(answer).strip()
    return text.lower() in _APPROVALS, text.partition(":")[2].strip()


async def answer_call(
    call: dict[str, Any], ask: dict[str, Any], answer: Any, run_call: RunCall,
) -> tuple[ToolMessage, str]:
    """What the model is told about a call after the reviewer's ``answer``, and how it ended."""
    approved, feedback = _decision(answer)
    name = call.get("name", "")
    if not approved:
        logger.info("Guarded call rejected: tool=%s agent=%s", name, ask.get("node"))
        told = f" The reviewer's feedback: {feedback}" if feedback else ""
        reason = (
            f"the reviewer rejected '{name}', so it was not run.{told} "
            "Do not send the same request again."
        )
        kind = "guard_rejected_with_feedback" if feedback else "guard_rejected"
        return _not_run(call, reason, rejected_by_reviewer=True), kind
    if (call.get("id"), arguments_digest(call.get("args") or {})) != (
        ask.get("tool_call_id"), ask.get("args_digest"),
    ):
        logger.error("Guarded call differs from its approval, not run: tool=%s agent=%s", name, ask.get("node"))
        return _not_run(call, f"'{name}' is not the action that was approved, so it was not run."), "guard_mismatch"
    logger.info("Guarded call approved: tool=%s agent=%s", name, ask.get("node"))
    return await run_call(call), "guard_approved"


def _guidance(ask: dict[str, Any], answer: Any) -> HumanMessage:
    """What a person decided about a tool that keeps failing. It lets no call through."""
    tool = ask.get("tool_name", "unknown")
    approved, feedback = _decision(answer)
    text = str(answer).strip()
    if approved or text.lower() in ("retry", "try again"):
        return HumanMessage(content=(
            f"[Human Guidance] Please retry the tool '{tool}'. The underlying issue may have been resolved."
        ))
    if text.lower() in ("rejected", "skip", "continue", "ignore"):
        return HumanMessage(content=(
            f"[Human Guidance] The tool '{tool}' has been skipped due to permanent failure. "
            "Continue your task without using this tool — find an alternative approach."
        ))
    return HumanMessage(content=f"[Human Guidance] Regarding the failed tool '{tool}': {feedback or text}")


async def run_in_steps(work: Work, run_call: RunCall, node_name: str) -> dict[str, Any]:
    """Run an agent to its end, with a pause for each action that needs a reviewer."""

    async def work_step(run: AgentRun) -> AgentRun:
        return {"waiting": [], **await work(run.get("transcript") or [])}

    async def review_step(run: AgentRun) -> AgentRun:
        # Runs again from here when the answer arrives: nothing may happen before ``interrupt``.
        item, *later = run["waiting"]
        ask, call = item.get("ask"), item.get("call")
        actions = run.get("actions") or []
        if ask is None:  # a call that only had to wait for the one before it
            said: Any = await run_call(call)
        else:
            answer = interrupt(ask)
            if call is None:
                said, kind = _guidance(ask, answer), "tool_failure_answered"
            else:
                said, kind = await answer_call(call, ask, answer, run_call)
            actions = [*actions, f"{node_name}:{kind}:{ask.get('tool_name')}"]
        return {"transcript": [*run["transcript"], said], "waiting": later, "actions": actions}

    def after_work(run: AgentRun) -> str:
        return "review" if run["waiting"] else END

    def after_review(run: AgentRun) -> str:
        return "review" if run["waiting"] else "work"

    graph = StateGraph(AgentRun)
    graph.add_node("work", work_step)
    graph.add_node("review", review_step)
    graph.add_edge(START, "work")
    graph.add_conditional_edges("work", after_work, ["review", END])
    graph.add_conditional_edges("review", after_review, ["review", "work"])

    done = await graph.compile().ainvoke({"transcript": []}, {"recursion_limit": _STEP_LIMIT})
    result = done["result"]
    return {**result, "actions": [*(done.get("actions") or []), *result.get("actions", [])]}
