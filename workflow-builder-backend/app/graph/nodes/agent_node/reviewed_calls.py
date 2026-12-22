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
from contextlib import contextmanager
from typing import Any, Awaitable, Callable, Iterator, TypedDict

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.utils.actions_begun import actions_begun, cut_off, cut_off_in_run
from app.utils.answer_words import approves, clearly_rejects
from app.utils.errors import ApprovalOutOfDateError
from app.utils.logger import get_logger
from app.utils.tool_outcome import OUTCOME

from . import begun_actions

logger = get_logger(__name__)

_STEP_LIMIT = 10_000  # the agent's own limit on tool rounds ends the run long before


class AgentRun(TypedDict, total=False):
    transcript: list[Any]  # what the agent and its tools said in this run
    # What must happen before the agent goes on: {"ask", "call"}, and without "ask" the "tools" of whoever made the call.
    waiting: list[dict[str, Any]]
    actions: list[str]
    result: dict[str, Any]  # what the node returns


# Continues the agent after ``transcript``. With an item of ``waiting`` that has no
# question it only makes this call, or returns it with one. Returns ``result`` when it is done, else the longer
# ``transcript`` and what is ``waiting``.
Work = Callable[[list[Any], dict[str, Any] | None], Awaitable[AgentRun]]
RunCall = Callable[[dict[str, Any]], Awaitable[ToolMessage]]


def arguments_digest(args: dict[str, Any]) -> str:
    """The same text for the same arguments, whole: what a person is shown may be cut."""
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


def call_key(call: dict[str, Any]) -> tuple[Any, ...]:
    """What makes this call the one that a reviewer was shown (see ``ask_key``)."""
    return call.get("name"), call.get("id") or "", arguments_digest(call.get("args") or {})


def ask_key(ask: dict[str, Any]) -> tuple[Any, ...]:
    return ask.get("tool_name"), ask.get("tool_call_id") or "", ask.get("args_digest")


def is_rejected(message: Any) -> bool:
    """Whether this is the result of a call that a reviewer rejected."""
    return isinstance(message, ToolMessage) and bool(message.additional_kwargs.get("rejected_by_reviewer"))


def is_approval(answer: Any) -> bool:
    return _decision(answer)[0]


def is_clear_rejection(answer: Any) -> bool:
    """Whether ``answer`` says no, and is not just some text. A text that does not approve rejects too."""
    return clearly_rejects(str(answer))


def not_run(call: dict[str, Any], reason: str, **extra: Any) -> ToolMessage:
    return ToolMessage(
        content=f"Error: {reason}", tool_call_id=call.get("id") or "", name=call.get("name", ""),
        additional_kwargs={OUTCOME: "nothing", **extra},
    )


def refuse(call: dict[str, Any]) -> ToolMessage:
    """The result of a guarded call in a run that cannot wait for an answer."""
    return not_run(call, (
        f"'{call.get('name', '')}' needs a reviewer's approval, and this run cannot wait for one, "
        "so it was not run. Do not try it again here."
    ), not_allowed=True)


def _decision(answer: Any) -> tuple[bool, str]:
    """``(approved, feedback)``. Whatever is not one of these words, alone or with a "." or "!", is a rejection."""
    text = str(answer).strip()
    return approves(text), text.partition(":")[2].strip()


@contextmanager
def once_it_has_acted() -> Iterator[None]:
    """Around a step of the graph: a failure after a tool that may change something has begun is an ``ActionCutOffError``.

    LangGraph does not try such a step again (``workflow_compiler``), nor does ``workflow_executor``.
    """
    names: list[str] = []
    token = actions_begun.set(names)
    try:
        yield
    except (GraphBubbleUp, ApprovalOutOfDateError):
        raise
    except BaseException as exc:  # also when it is cancelled, as another step has failed
        if (in_run := cut_off_in_run.get()) is not None:
            in_run.extend(names)
        if names and isinstance(exc, Exception):
            raise cut_off(exc)
        raise
    finally:
        actions_begun.reset(token)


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
        return not_run(call, reason, rejected_by_reviewer=True), kind
    if call_key(call) != ask_key(ask):
        logger.error("Guarded call differs from its approval, not run: tool=%s agent=%s", name, ask.get("node"))
        return not_run(call, f"'{name}' is not the action that was approved, so it was not run."), "guard_mismatch"
    logger.info("Guarded call approved: tool=%s agent=%s", name, ask.get("node"))
    await begun_actions.begin(name)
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


async def run_in_steps(
    work: Work, run_call: Callable[[dict[str, Any], list[Any]], Awaitable[ToolMessage]], node_name: str,
) -> dict[str, Any]:
    """Run an agent to its end, with a pause for each action that needs a reviewer.

    ``run_call`` carries out an approved call, and gets the transcript before it.
    """

    async def work_step(run: AgentRun) -> AgentRun:
        # Nothing with a question is left here: what is left only had to wait for the one before it.
        queued, *later = run.get("waiting") or [None]
        done = await work(run.get("transcript") or [], queued)
        return {**done, "waiting": [*(done.get("waiting") or []), *later]}

    async def review_step(run: AgentRun) -> AgentRun:
        # Runs again from here when the answer arrives: nothing may happen before ``interrupt``.
        item, *later = run["waiting"]
        ask, call = item["ask"], item.get("call")
        answer = interrupt(ask)
        said: Any
        if call is None:
            said, kind = _guidance(ask, answer), "tool_failure_answered"
        else:
            said, kind = await answer_call(call, ask, answer, lambda approved: run_call(approved, run["transcript"]))
        actions = [*(run.get("actions") or []), f"{node_name}:{kind}:{ask.get('tool_name')}"]
        return {"transcript": [*run["transcript"], said], "waiting": later, "actions": actions}

    def what_is_next(run: AgentRun) -> str:
        if run.get("result") is not None:
            return END
        return "review" if run["waiting"] and run["waiting"][0].get("ask") else "work"

    graph = StateGraph(AgentRun)
    graph.add_node("work", work_step)
    graph.add_node("review", review_step)
    graph.add_edge(START, "work")
    graph.add_conditional_edges("work", what_is_next, ["review", "work", END])
    graph.add_conditional_edges("review", what_is_next, ["review", "work"])

    done = await graph.compile().ainvoke({"transcript": []}, {"recursion_limit": _STEP_LIMIT})
    result = done["result"]
    return {**result, "actions": [*(done.get("actions") or []), *result.get("actions", [])]}
