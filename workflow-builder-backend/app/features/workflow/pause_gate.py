"""Who may continue a paused run. Every resume command is built here.

A pause that waits for a reviewer continues only through its approval
(``approval_answer``). Everything else a person can send is a typed answer
(``typed_answer``) and is refused there, for every role and every text.

Each command names its pause. LangGraph gives an answer without a name to the
next question the run asks, whatever that is and whoever it is for, so a run
that stopped without a question is never resumed with text: it gets a new
request instead.

The pause is read from the stored checkpoint, not through the compiled graph: a
thread belongs to no workflow, so a graph other than the one that paused sees no
pause, and its run would silently replace it.
"""

from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_config
from langgraph.errors import UnknownInterruptError
from langgraph.graph import END, START, StateGraph
from langgraph.pregel._task_status import read_task_statuses
from langgraph.types import Command, _interrupt_id, interrupt

from app.features.workflow.checkpoint_pool import get_async_postgres_saver
from app.graph.state import WorkflowState
from app.utils.errors import (
    ApprovalOutOfDateError,
    NoQuestionError,
    QuestionClosedError,
    ReviewerRequiredError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

# LangGraph's strict resume, for the "configurable" of a run: an answer to a
# pause that has ended is refused with UnknownInterruptError. Without it the
# answer goes to the node's next pause. The library has no public name for this
# yet, nor for read_task_statuses, _interrupt_id and the channels and keys below.
# ``check_library`` proves at startup that they all mean what is assumed here.
STRICT_RESUME = {"__pregel_strict_resume": True}
_ANSWERS = "__resume__"  # the answers a step has received, in order
_STEP_TRIGGER = "branch:to:"  # + step name: the channel that starts a step
_SENT_STEPS = "__pregel_tasks"  # steps started with Send
_CHECKPOINTER = "__pregel_checkpointer"  # in the "configurable" of a step that can pause
_GIVEN = "__pregel_resume_map"  # there too: the answers this run was started with, by pause

REVIEWER_CHANNELS = frozenset({"approvals_page", "slack"})

RETRIED_MESSAGE = (
    "The last step failed after its question was answered, so I tried it again with that "
    "answer. Your new message was not used. Please send it again if you still need it."
)


@dataclass(frozen=True)
class WaitingPause:
    id: str
    value: Any
    answered: bool  # the answer is stored, but the step did not finish


@dataclass(frozen=True)
class Continuation:
    """How a run goes on. ``query`` None repeats the failed step with its stored answer."""

    query: Command | None
    note: str = ""  # for the sender, when the text was not used


@dataclass(frozen=True)
class ReviewerQuestion:
    """What a thread asks its reviewers, and the state of the run that asks."""

    pauses: list[WaitingPause]
    state: dict[str, Any]


def channel_of(value: Any) -> str:
    """Where a pause asks. One that does not say goes to the approvals page."""
    channel = value.get("notification_channel") if isinstance(value, dict) else None
    return channel or "approvals_page"


def _needs_reviewer(pause: WaitingPause) -> bool:
    return not pause.answered and channel_of(pause.value) in REVIEWER_CHANNELS


# ---------------------------------------------------------------------------
# Reading the checkpoint
# ---------------------------------------------------------------------------


def _is_answered(saved: Any, pause_id: str) -> bool | None:
    """Whether this checkpoint holds the answer to the pause. None when the pause is not its own.

    A pause's id is made from its step and the number of answers the step had
    when it asked. So the answer is there when the step has more answers now.
    """
    checkpoint = saved.checkpoint
    names = {
        c.removeprefix(_STEP_TRIGGER)
        for c in checkpoint["channel_versions"] if c.startswith(_STEP_TRIGGER)
    }
    sent = checkpoint["channel_values"].get(_SENT_STEPS) or []
    names |= {getattr(step, "node", "") for step in sent}
    inside = saved.config["configurable"].get("checkpoint_ns")
    prefix = f"{inside}|" if inside else ""

    writes = saved.pending_writes or []
    for task_id in {task_id for task_id, _, _ in writes}:
        stored = next((v for t, c, v in writes if t == task_id and c == _ANSWERS), [])
        answers = len(stored) if isinstance(stored, list) else 1
        for name in names:
            for number in range(answers + 1):
                if _interrupt_id(f"{prefix}{name}:{task_id}", number) == pause_id:
                    return number < answers
    return None


async def _has_answer(checkpointer: Any, saved: Any, pause_id: str) -> bool:
    answered = _is_answered(saved, pause_id)
    if answered is None:  # asked inside a subgraph, which keeps checkpoints of its own
        thread = {"configurable": {"thread_id": saved.config["configurable"]["thread_id"]}}
        async for inner in checkpointer.alist(thread):
            answered = _is_answered(inner, pause_id)
            if answered is not None:
                break
    if answered is None:
        logger.warning("A pause belongs to no known step, taken as unanswered: pause=%s", pause_id)
    return bool(answered)


async def _saved(checkpointer: Any, thread_id: str) -> Any:
    return await checkpointer.aget_tuple(
        {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}},
    )


async def waiting_pauses(checkpointer: Any, thread_id: str) -> dict[str, WaitingPause]:
    """The pauses the thread waits at, by id."""
    return await _pauses_in(checkpointer, await _saved(checkpointer, thread_id))


async def _pauses_in(checkpointer: Any, saved: Any) -> dict[str, WaitingPause]:
    if saved is None:
        return {}
    return {
        pause.id: WaitingPause(
            pause.id, pause.value, await _has_answer(checkpointer, saved, pause.id),
        )
        for status in read_task_statuses(saved.pending_writes or []).values()
        for pause in status.pending_interrupts
    }


# ---------------------------------------------------------------------------
# Typed answers
# ---------------------------------------------------------------------------


async def _pauses_of(thread_id: str | None) -> list[WaitingPause] | None:
    checkpointer = await get_async_postgres_saver() if thread_id else None
    if checkpointer is None:
        return None
    return list((await waiting_pauses(checkpointer, thread_id)).values())


async def ensure_typed_allowed(thread_id: str | None) -> None:
    """Refuse early, before files are processed or a job is queued.

    ``typed_answer`` decides again when the run continues. A reviewer who was
    never asked, because the run was cut off, is asked now. When nobody can be
    asked, the question is ended and ``QuestionClosedError`` says so once.
    """
    from app.features.workflow import workflow_executor

    pauses = await _pauses_of(thread_id)
    if pauses and any(_needs_reviewer(pause) for pause in pauses):
        if await workflow_executor.repair_question(thread_id):
            raise QuestionClosedError()
    if pauses and all(_needs_reviewer(pause) for pause in pauses):
        raise ReviewerRequiredError()


async def ensure_question(thread_id: str) -> None:
    """Refuse an answer early when nothing was asked."""
    if await _pauses_of(thread_id) == []:
        raise NoQuestionError()


async def typed_answer(compiled: Any, config: dict[str, Any], value: Any) -> Continuation | None:
    """How the run goes on when a person sends ``value``. None: as a new request.

    Raises ``ReviewerRequiredError`` when the pause waits for a reviewer. A step
    that failed after its answer is repeated with that answer, and ``value`` is
    not used. Errors while reading are raised, never taken for "not paused".
    """
    checkpointer = getattr(compiled, "checkpointer", None)
    if checkpointer is None:
        return None
    pauses = await waiting_pauses(checkpointer, config["configurable"]["thread_id"])
    if not pauses:
        return None  # new, finished, or stopped without a question
    state = await compiled.aget_state(config)
    shown = [pauses[i.id] for task in state.tasks for i in task.interrupts if i.id in pauses]
    if not shown:  # another graph than the one that paused
        if any(_needs_reviewer(p) for p in pauses.values()):
            raise ReviewerRequiredError()
        return None
    if any(pause.answered for pause in shown):
        return Continuation(None, RETRIED_MESSAGE)
    pause = shown[0]
    if _needs_reviewer(pause):
        raise ReviewerRequiredError()
    return Continuation(Command(resume={pause.id: value}))


async def typed_resume(compiled: Any, config: dict[str, Any], value: Any) -> Continuation:
    """``typed_answer`` for callers that only answer. ``NoQuestionError`` when nothing was asked."""
    answer = await typed_answer(compiled, config, value)
    if answer is None:
        raise NoQuestionError()
    return answer


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------


async def approval_answer(
    compiled: Any, config: dict[str, Any], interrupt_id: str | None, value: Any,
) -> Continuation:
    """The command that gives an approval's answer to its own pause, and to no other."""
    pauses = await waiting_pauses(compiled.checkpointer, config["configurable"]["thread_id"])
    if interrupt_id not in pauses or pauses[interrupt_id].answered:
        raise ApprovalOutOfDateError()
    return Continuation(Command(resume={interrupt_id: value}))


# What an approval showed, as _check_interrupt names it and as the node gave it.
_SHOWN = {
    "interrupt_prompt": "prompt", "interrupt_node": "node", "interrupt_content": "content",
    "tool_name": "tool_name", "tool_args": "tool_args",
    "tool_call_id": "tool_call_id", "args_digest": "args_digest",
}


def shows(asked: dict[str, Any], pause: WaitingPause) -> bool:
    """Whether ``asked`` (an approval's interrupt data) was made for this pause.

    Data from before ids were recorded matches a pause that shows exactly the same.
    """
    if recorded := asked.get("interrupt_id"):
        return recorded == pause.id
    return isinstance(pause.value, dict) and all(
        (asked.get(stored) or None) == (pause.value.get(given) or None)
        for stored, given in _SHOWN.items()
    )


async def reviewer_question(thread_id: str) -> ReviewerQuestion | None:
    """What the thread asks its reviewers. None when it waits for none of them."""
    checkpointer = await get_async_postgres_saver()
    saved = await _saved(checkpointer, thread_id) if checkpointer else None
    pauses = [p for p in (await _pauses_in(checkpointer, saved)).values() if _needs_reviewer(p)]
    return ReviewerQuestion(pauses, saved.checkpoint["channel_values"]) if pauses else None


async def state_of(thread_id: str) -> dict[str, Any]:
    """The stored state of the thread's run. Empty when there is none."""
    checkpointer = await get_async_postgres_saver()
    saved = await _saved(checkpointer, thread_id) if checkpointer else None
    return saved.checkpoint["channel_values"] if saved else {}


async def find_waiting_pause(thread_id: str, asked: dict[str, Any]) -> WaitingPause | None:
    """The pause that ``asked`` was made for (see ``shows``). None when the run no longer waits there."""
    checkpointer = await get_async_postgres_saver()
    if checkpointer is None:
        raise RuntimeError("no checkpointer")
    pauses = await waiting_pauses(checkpointer, thread_id)
    return next((pause for pause in pauses.values() if shows(asked, pause)), None)


async def end_questions(thread_id: str) -> None:
    """Let the thread wait for nothing any more. What has been said stays. Only for the holder of the thread."""
    checkpointer = await get_async_postgres_saver()
    if checkpointer is None:
        return
    builder = StateGraph(WorkflowState)
    builder.add_node("nothing", lambda state: {})
    builder.add_edge(START, "nothing")
    graph = builder.compile(checkpointer=checkpointer)
    await graph.aupdate_state({"configurable": {"thread_id": thread_id}}, None, as_node=END)


# ---------------------------------------------------------------------------
# Inside a running step
# ---------------------------------------------------------------------------


def can_pause() -> bool:
    """Whether the graph that runs now keeps checkpoints, so it can pause and continue."""
    try:
        return get_config()["configurable"].get(_CHECKPOINTER) is not None
    except RuntimeError:  # not in a graph
        return False


async def questions_of_this_step() -> list[tuple[dict[str, Any], Any]]:
    """What the running step of the outermost graph had asked when it paused, with the answers given now.

    An answer is None when this run brought none for that question. The list is
    empty when the step did not pause before.
    """
    if not can_pause():
        return []
    conf = get_config()["configurable"]
    step_id = conf["checkpoint_ns"].split("|")[0].rpartition(":")[2]
    saved = await _saved(conf[_CHECKPOINTER], conf["thread_id"])
    status = read_task_statuses(saved.pending_writes or []).get(step_id) if saved else None
    given = conf.get(_GIVEN) or {}
    return [
        (pause.value, given.get(pause.id))
        for pause in (status.pending_interrupts if status else ()) if isinstance(pause.value, dict)
    ]


# ---------------------------------------------------------------------------
# Startup check
# ---------------------------------------------------------------------------


async def check_library() -> None:
    """Refuse to start when LangGraph does not store pauses and answers as read above.

    Pauses a small graph twice, in memory, and lets its step fail after the
    second answer. Raises ``RuntimeError``.
    """
    async def ask_twice(state: dict[str, Any]) -> dict[str, Any]:
        interrupt("one")
        interrupt("two")
        raise ValueError("after the answer")

    builder = StateGraph(dict)
    builder.add_node("ask", ask_twice)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    graph = builder.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "check", **STRICT_RESUME}}

    async def waiting(text: str, answered: bool) -> str:
        [pause] = (await waiting_pauses(graph.checkpointer, "check")).values()
        if (pause.value, pause.answered) != (text, answered):
            raise ValueError("a pause is stored in another way")
        return pause.id

    try:
        await graph.ainvoke({"a": 1}, config)
        first = await waiting("one", False)
        await graph.ainvoke(Command(resume={first: "yes"}), config)
        second = await waiting("two", False)
        try:
            await graph.ainvoke(Command(resume={first: "yes"}), config)
        except UnknownInterruptError:
            pass
        else:
            raise ValueError("an old answer is accepted")
        try:
            await graph.ainvoke(Command(resume={second: "yes"}), config)
        except ValueError:
            pass
        await waiting("two", True)
    except Exception as exc:
        raise RuntimeError(
            "The installed LangGraph does not fit app/features/workflow/pause_gate.py, so approvals "
            f"would not be safe. Install the version in requirements.txt. ({type(exc).__name__}: {exc})"
        ) from exc
