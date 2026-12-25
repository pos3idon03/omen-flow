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

An approved action runs once for its approval. When its step failed afterwards,
nothing says how far it came, so nothing goes on from there, not even an answer
to another question of that moment: the graph would run the failed step again.
The run ends instead (``stop.end_cut_off_action``).
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, TypedDict

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_config
from langgraph.errors import UnknownInterruptError
from langgraph.graph import END, START, StateGraph
from langgraph.pregel._task_status import read_task_statuses
from langgraph.types import Command, _interrupt_id, interrupt

from app.features.workflow import agent_text, thread_lock
from app.features.workflow.checkpoint_pool import get_async_postgres_saver, is_store_down
from app.features.workflow.run_event_stream import was_thread_stopped
from app.graph.state import WorkflowState
from app.utils.errors import (
    ActionTooLongError,
    ApprovalOutOfDateError,
    NoQuestionError,
    OnlyTheOwnerError,
    QuestionClosedError,
    QuestionNotShownError,
    QuestionUnknownError,
    ReviewerRequiredError,
    ThreadBusyError,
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
_ANSWERED_STEP = "answered_step"  # our own, there too: the step of the outermost graph that this run answers

_MOST_BEGUN = 50  # of ``begun_actions``
_CUT_OFF = "cut_off"  # the mark of the note that ``end_questions`` adds

DEFAULT_CHANNEL = "approvals_page"
REVIEWER_CHANNELS = frozenset({DEFAULT_CHANNEL, "slack"})
GUARD_CHANNELS = REVIEWER_CHANNELS | {"chat"}  # "chat": the person in the conversation is asked

RETRIED_MESSAGE = (
    "The last step failed after its question was answered, so I tried it again with that "
    "answer. Your new message was not used. Please send it again if you still need it."
)


@dataclass(frozen=True)
class WaitingPause:
    id: str
    value: Any
    answered: bool  # the answer is stored, but the step did not finish
    step: str = ""  # the id of the step of the outermost graph that asked
    answer: Any = None  # the one that is stored


@dataclass(frozen=True)
class Continuation:
    """How a run goes on. ``query`` None repeats the failed step with its stored answer."""

    query: Command | None
    note: str = ""  # for the sender, when the text was not used


@dataclass(frozen=True)
class AppAnswer:
    """What the app sends along with a typed text."""

    interrupt_id: str | None = None  # of the question on the screen
    is_admin: bool = False  # may read the question of a run that someone else started


@dataclass(frozen=True)
class ReviewerQuestion:
    """What a thread asks its reviewers, and the state of the run that asks."""

    pauses: list[WaitingPause]
    state: dict[str, Any]


def guard_channel(configured: Any) -> str:
    """Where a guard or a gate asks. With a channel that nobody knows it asks on the approvals page."""
    return configured if isinstance(configured, str) and configured in GUARD_CHANNELS else DEFAULT_CHANNEL


def channel_of(value: Any) -> str:
    """Where a pause asks. One that does not say goes to the approvals page."""
    if not isinstance(value, dict):
        return DEFAULT_CHANNEL
    channel = value.get("notification_channel")
    return guard_channel(channel) if value.get("type") in ("guard", "gate") else channel or DEFAULT_CHANNEL


def needs_reviewer(pause: WaitingPause) -> bool:
    """Whether it still waits, and for a reviewer."""
    return not pause.answered and channel_of(pause.value) in REVIEWER_CHANNELS


def may_have_acted(pause: WaitingPause) -> bool:
    """Whether an action that was approved here may have run. Certainly not when the stored answer is a no."""
    from app.graph.nodes.agent_node.reviewed_calls import is_approval

    asks_to_act = channel_of(pause.value) in REVIEWER_CHANNELS or (
        isinstance(pause.value, dict) and pause.value.get("type") == "guard"
    )
    return pause.answered and asks_to_act and is_approval(pause.answer)


# ---------------------------------------------------------------------------
# Reading the checkpoint
# ---------------------------------------------------------------------------


def _answers_to(saved: Any, pause_id: str) -> list[Any] | None:
    """The answer to the pause that this checkpoint holds, if any. None when the pause is not its own.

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
        answers = stored if isinstance(stored, list) else [stored]
        for name in names:
            for number in range(len(answers) + 1):
                if _interrupt_id(f"{prefix}{name}:{task_id}", number) == pause_id:
                    return answers[number:number + 1]
    return None


async def _stored_answer(checkpointer: Any, saved: Any, pause_id: str) -> list[Any]:
    """The answer that the pause was given. Empty when it still waits."""
    answers = _answers_to(saved, pause_id)
    if answers is None:  # asked inside a subgraph, which keeps checkpoints of its own
        thread = {"configurable": {"thread_id": saved.config["configurable"]["thread_id"]}}
        async for inner in checkpointer.alist(thread):
            answers = _answers_to(inner, pause_id)
            if answers is not None:
                break
    if answers is None:
        logger.warning("A pause belongs to no known step, taken as unanswered: pause=%s", pause_id)
    return answers or []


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
    pauses = {}
    for step, status in read_task_statuses(saved.pending_writes or []).items():
        for pause in status.pending_interrupts:
            answer = await _stored_answer(checkpointer, saved, pause.id)
            pauses[pause.id] = WaitingPause(pause.id, pause.value, bool(answer), step, *answer)
    return pauses


# ---------------------------------------------------------------------------
# Typed answers
# ---------------------------------------------------------------------------


async def _pauses_of(thread_id: str | None) -> list[WaitingPause] | None:
    checkpointer = await get_async_postgres_saver() if thread_id else None
    if checkpointer is None:
        return None
    return list((await waiting_pauses(checkpointer, thread_id)).values())


async def said_by_waiting_step(thread_id: str) -> list[Any]:
    """The messages of the agent and its tools in the step that waits, oldest first. Some can be there twice.

    The thread has them only when the step ends. Until then they are in the checkpoints of the graphs inside it,
    also of a deep agent and its subagents.
    """
    checkpointer = await get_async_postgres_saver()
    if checkpointer is None:
        return []
    steps = {pause.step for pause in (await waiting_pauses(checkpointer, thread_id)).values()}
    if not steps:
        return []
    inside: list[Any] = []
    async for saved in checkpointer.alist({"configurable": {"thread_id": thread_id}}):
        place = saved.config["configurable"].get("checkpoint_ns") or ""
        if place.partition("|")[0].rpartition(":")[2] in steps:
            inside.append(saved)
        elif inside and not place:  # the newest come first, and what is older than the step has nothing of it
            break
    # A deep agent stores each message only as a write, and not in the state again.
    return [
        message
        for saved in sorted(inside, key=lambda one: one.checkpoint["ts"])
        for channel, value in (
            *saved.checkpoint["channel_values"].items(), *((channel, value) for _, channel, value in saved.pending_writes or []),
        )
        if channel in ("transcript", "messages") and isinstance(value, list)
        for message in value
    ]


async def cut_off_actions(thread_id: str) -> list[WaitingPause]:
    """The pauses of the thread whose approved action may have run, though its step did not finish."""
    return [pause for pause in await _pauses_of(thread_id) or [] if may_have_acted(pause)]


async def actions_at_work(thread_id: str) -> list[WaitingPause]:
    """``cut_off_actions`` for the holder of a thread whose run was stopped.

    An answer is stored only when its step ends, so until then only the hold knows of a yes.
    """
    approved = thread_lock.approved_on(thread_id)
    return [pause for pause in await _pauses_of(thread_id) or [] if pause.id == approved or may_have_acted(pause)]


async def can_go_on(thread_id: str) -> bool:
    """Whether an answer or a message could still continue the run that the thread stopped with."""
    return not all(may_have_acted(pause) for pause in await _pauses_of(thread_id) or [])


async def waits(thread_id: str) -> bool:
    """Whether the thread has a question, for anyone, or an answered one whose step did not finish."""
    return bool(await _pauses_of(thread_id))


async def open_pauses(thread_id: str) -> list[WaitingPause]:
    """The questions of the thread that nobody has answered yet. ``QuestionUnknownError`` when nobody can tell."""
    pauses = await _pauses_of(thread_id)
    if pauses is None and await is_store_down():
        raise QuestionUnknownError()
    return [pause for pause in pauses or [] if not pause.answered]


async def can_be_answered(thread_id: str) -> bool:
    """Whether the thread has such a question."""
    return bool(await open_pauses(thread_id))


async def takes_text(thread_id: str) -> bool:
    """Whether typed text would count as the answer to what the thread waits for."""
    pauses = await _pauses_of(thread_id)
    return bool(pauses) and not all(needs_reviewer(pause) for pause in pauses)


async def _ensure_not_stopped(thread_id: str | None) -> list[WaitingPause] | None:
    """The pauses of the thread, after those that a stopped run left were ended. No text may answer them."""
    from app.features.workflow import stop

    pauses = await _pauses_of(thread_id)
    if pauses and await was_thread_stopped(thread_id):
        await stop.finish_stop(thread_id)
        pauses = await _pauses_of(thread_id)
        if pauses:
            raise ThreadBusyError()
    return pauses


def _approves_unseen(pause: WaitingPause, value: Any) -> bool:
    """Whether ``value`` approves an action that was too long to be shown in full."""
    from app.features.approvals.approval_formatter import is_too_long
    from app.graph.nodes.agent_node.reviewed_calls import is_approval

    shown = pause.value.get("approval_metadata") if isinstance(pause.value, dict) else None
    return is_too_long(shown) and is_approval(value)


# The questions that are answered with a text of one's own. Any other one lets an action or a result through.
_TEXT_QUESTIONS = ("input", "clarification")


def _answers_unshown(pause: WaitingPause, value: Any, app: AppAnswer) -> bool:
    """Whether ``value`` was sent without having been shown this question."""
    from app.graph.nodes.agent_node.reviewed_calls import is_clear_rejection

    if app.interrupt_id:
        return app.interrupt_id != pause.id
    kind = pause.value.get("type", "input") if isinstance(pause.value, dict) else "input"
    return kind not in _TEXT_QUESTIONS and not is_clear_rejection(value)


async def _not_shown(
    thread_id: str, pause: WaitingPause, app: AppAnswer, user_id: str | None,
) -> QuestionNotShownError:
    """The refusal. It holds the question, as its event did, for who started the run and for an administrator."""
    from app.features.workflow.reviewer_questions import describe_pause

    state = await state_of(thread_id)
    if not app.is_admin and (not user_id or user_id != state.get("requester_user_id")):
        return QuestionNotShownError()
    asker = "agent_id" if state.get("agent_id") else "workflow_id"
    return QuestionNotShownError({
        "type": "interrupt", "thread_id": thread_id, asker: state.get(asker),
        **describe_pause(pause.id, pause.value),
    })


async def ensure_typed_allowed(
    thread_id: str | None, text: str = "", app: AppAnswer | None = None, user_id: str | None = None,
) -> None:
    """Refuse early, before files are processed or a job is queued.

    ``text``, ``app`` and ``user_id`` are what was typed and by whom, if it is queued.

    ``typed_answer`` decides again when the run continues. A reviewer who was
    never asked, because the run was cut off, is asked now. When nobody can be
    asked, the question is ended and ``QuestionClosedError`` says so once.
    """
    from app.features.workflow import reviewer_questions

    pauses = await _ensure_not_stopped(thread_id)
    cut_off = any(may_have_acted(pause) for pause in pauses or [])  # ended, and told, as the message takes the thread
    if pauses and not cut_off and any(needs_reviewer(pause) for pause in pauses):
        if await reviewer_questions.repair_question(thread_id):
            raise QuestionClosedError()
    if pauses and all(needs_reviewer(pause) for pause in pauses):
        raise ReviewerRequiredError()
    for_sender = [pause for pause in pauses or [] if not needs_reviewer(pause)]
    if app and for_sender and all(not p.answered and _answers_unshown(p, text, app) for p in for_sender):
        raise await _not_shown(thread_id, for_sender[0], app, user_id)
    if app and app.interrupt_id and pauses == []:
        raise NoQuestionError()
    if pauses and all(not pause.answered and _approves_unseen(pause, text) for pause in pauses):
        raise ActionTooLongError()


async def ensure_question(thread_id: str) -> None:
    """Refuse an answer early when nothing was asked."""
    if await _ensure_not_stopped(thread_id) == []:
        raise NoQuestionError()


def _resume(config: dict[str, Any], pause: WaitingPause, value: Any) -> Command:
    """The command that answers this pause. ``config`` tells its step so (see ``questions_of_this_step``).

    ``ActionTooLongError`` when it would approve what could not be shown in full.
    """
    if _approves_unseen(pause, value):
        raise ActionTooLongError()
    acts = may_have_acted(replace(pause, answered=True, answer=value))
    thread_lock.goes_on_from_question(config["configurable"]["thread_id"], pause.id if acts else None)
    config["configurable"][_ANSWERED_STEP] = pause.step
    return Command(resume={pause.id: value})


# Which of the pauses shown is answered. Raises when the answer is not allowed for it.
Choose = Callable[[list[WaitingPause]], WaitingPause]


async def typed_answer(
    compiled: Any, config: dict[str, Any], value: Any, choose: Choose | None = None,
) -> Continuation | None:
    """How the run goes on when a person sends ``value``. None: as a new request.

    Raises ``ReviewerRequiredError`` when the pause waits for a reviewer. A step
    that failed after its answer is repeated with that answer, and ``value`` is
    not used; ``NoQuestionError`` when it may have acted on it. Errors while reading are raised, never taken for "not paused".
    Without ``choose`` the first pause is answered.
    """
    thread_id = config["configurable"]["thread_id"]
    checkpointer = getattr(compiled, "checkpointer", None)
    if checkpointer is None:
        if await waits(thread_id):  # compiled while the store was down: this graph cannot go on from there
            raise QuestionUnknownError()
        return None
    pauses = await waiting_pauses(checkpointer, thread_id)
    if not pauses:
        return None  # new, finished, or stopped without a question
    state = await compiled.aget_state(config)
    shown = [pauses[i.id] for task in state.tasks for i in task.interrupts if i.id in pauses]
    if not shown:  # another graph than the one that paused
        if any(needs_reviewer(p) for p in pauses.values()):
            raise ReviewerRequiredError()
        return None
    if any(may_have_acted(pause) for pause in shown):
        raise NoQuestionError()
    if any(pause.answered for pause in shown):
        thread_lock.goes_on_from_question(thread_id)
        return Continuation(None, RETRIED_MESSAGE)
    pause = choose(shown) if choose else shown[0]
    if needs_reviewer(pause):
        raise ReviewerRequiredError()
    return Continuation(_resume(config, pause, value))


async def _nothing_asked(config: dict[str, Any]) -> NoQuestionError:
    """For an answer that found no question. ``QuestionUnknownError`` when nobody can tell whether there is one."""
    await open_pauses(config["configurable"]["thread_id"])
    return NoQuestionError()


async def typed_resume(
    compiled: Any, config: dict[str, Any], value: Any, choose: Choose | None = None,
) -> Continuation:
    """``typed_answer`` for callers that only answer. ``NoQuestionError`` when nothing was asked."""
    answer = await typed_answer(compiled, config, value, choose)
    if answer is None:
        raise await _nothing_asked(config)
    return answer


class _NotShown(Exception):
    def __init__(self, pause: WaitingPause) -> None:
        self.pause = pause


async def app_answer(
    compiled: Any, config: dict[str, Any], value: Any, app: AppAnswer, user_id: str | None,
) -> Continuation | None:
    """``typed_answer`` for a message of ``user_id`` in the app, which answers only the question it was shown.

    Raises ``QuestionNotShownError`` when it was shown another one, or none and it
    needed to be. A message that names a question is never a new request:
    ``NoQuestionError`` when nothing is asked any more.
    """
    chosen: list[WaitingPause] = []

    def choose(pauses: list[WaitingPause]) -> WaitingPause:
        pause = next((p for p in pauses if p.id == app.interrupt_id), pauses[0])
        if not needs_reviewer(pause) and _answers_unshown(pause, value, app):
            raise _NotShown(pause)
        chosen.append(pause)
        return pause

    try:
        answer = await typed_answer(compiled, config, value, choose)
    except _NotShown as exc:
        raise await _not_shown(config["configurable"]["thread_id"], exc.pause, app, user_id) from None
    if answer is None and app.interrupt_id:
        raise await _nothing_asked(config)
    if chosen and app.is_admin:  # nobody else writes in the conversation of another person
        await _ensure_own_account(config["configurable"]["thread_id"], chosen[0], value, user_id)
    return answer


async def _ensure_own_account(thread_id: str, pause: WaitingPause, value: Any, user_id: str | None) -> None:
    """Refuse a yes to what a connected app does with the account of somebody else."""
    from app.features.tools.connected_apps.catalogue import ACTION_NAMES, OWN_ACCOUNT
    from app.graph.nodes.agent_node.reviewed_calls import is_clear_rejection

    asked = pause.value if isinstance(pause.value, dict) else {}
    if not (asked.get(OWN_ACCOUNT) or asked.get("tool_name") in ACTION_NAMES) or is_clear_rejection(value):
        return
    if (await state_of(thread_id)).get("requester_user_id") != user_id:
        raise OnlyTheOwnerError()


async def app_resume(
    compiled: Any, config: dict[str, Any], value: Any, app: AppAnswer, user_id: str | None,
) -> Continuation:
    """``app_answer`` for callers that only answer. ``NoQuestionError`` when nothing was asked."""
    answer = await app_answer(compiled, config, value, app, user_id)
    if answer is None:
        raise await _nothing_asked(config)
    return answer


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------


async def approval_answer(
    compiled: Any, config: dict[str, Any], interrupt_id: str | None, value: Any,
) -> Continuation:
    """The command that gives an approval's answer to its own pause, and to no other."""
    thread_id = config["configurable"]["thread_id"]
    await ensure_nothing_cut_off(thread_id)
    pauses = await waiting_pauses(compiled.checkpointer, thread_id)
    if interrupt_id not in pauses or pauses[interrupt_id].answered:
        raise ApprovalOutOfDateError()
    return Continuation(_resume(config, pauses[interrupt_id], value))


async def ensure_nothing_cut_off(thread_id: str) -> None:
    """Refuse a reviewer's answer when an approved action of the same moment may have run (see the top)."""
    from app.features.workflow import stop

    if note := stop.note_on(await cut_off_actions(thread_id)):
        raise ApprovalOutOfDateError(stop.why_refused(note))


# What an approval showed, as describe_pause names it and as the node gave it.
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
    pauses = [p for p in (await _pauses_in(checkpointer, saved)).values() if needs_reviewer(p)]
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


async def _write_state(thread_id: str, schema: Any, values: dict[str, Any] | None, as_node: str) -> None:
    checkpointer = await get_async_postgres_saver()
    if checkpointer is None:
        return
    builder = StateGraph(schema)
    builder.add_node("nothing", lambda state: {})
    builder.add_edge(START, "nothing")
    graph = builder.compile(checkpointer=checkpointer)
    await graph.aupdate_state({"configurable": {"thread_id": thread_id}}, values, as_node=as_node)


async def end_questions(thread_id: str, note: str = "") -> None:
    """Let the thread wait for nothing any more. What has been said stays. Only for the holder of the thread.

    ``note``, about an approved action that was cut off, is added to what has been said: the next run reads it.
    """
    await _write_state(thread_id, WorkflowState, None, END)
    if note:
        await _write_state(thread_id, WorkflowState, {"messages": [agent_text.note(note, **{_CUT_OFF: True})]}, "nothing")


async def has_steps_left(thread_id: str) -> bool:
    """Whether the run of the thread has steps to do. When nobody runs it, and it waits for no answer, it was cut off."""
    checkpointer = await get_async_postgres_saver()
    if not checkpointer or not (saved := await _saved(checkpointer, thread_id)):
        return False
    checkpoint = saved.checkpoint
    values, versions, seen = (checkpoint[key] for key in ("channel_values", "channel_versions", "versions_seen"))
    return bool(values.get(_SENT_STEPS)) or any(
        channel in values and version != seen.get(channel.removeprefix(_STEP_TRIGGER), {}).get(channel)
        for channel, version in versions.items() if channel.startswith(_STEP_TRIGGER)
    )


async def add_answer(thread_id: str, text: str, message_id: str) -> None:
    """Add what became ready after the last run to what its agents have said. Only for the holder of a thread that waits
    for nothing."""
    await _write_state(thread_id, WorkflowState, {"messages": [AIMessage(text, id=message_id)]}, "nothing")


async def last_note(thread_id: str) -> str:
    """The ``note`` of ``end_questions``, when nothing has been said after it."""
    said = (await state_of(thread_id)).get("messages") or []
    return said[-1].content if said and said[-1].additional_kwargs.get(_CUT_OFF) else ""


class _PlanRun(TypedDict):
    """What is known for good about a run of a plan. ``waiting_steps`` says what it means."""

    open_step: int | None
    paused: dict[str, Any]  # who to tell when it is stopped while it waits for the user; empty once that has answered
    stopped: bool
    ran: list[str]  # of one that asked the user: a line for each step with tools that may have changed something


class _PlanPause(TypedDict):
    run_id: str


class _Documents(TypedDict):
    ids: list[str]


def _documents_thread(thread_id: str) -> str:
    return f"documents-{thread_id}"


async def delete_state(thread_id: str) -> None:
    """Delete all that is stored for one conversation. Only for the holder of a thread that waits for nothing."""
    if checkpointer := await get_async_postgres_saver():
        for stored in (thread_id, _documents_thread(thread_id), _begun_thread(thread_id)):
            await checkpointer.adelete_thread(stored)


async def documents_of(thread_id: str) -> list[str]:
    """The uploaded documents that must be deleted when the workflow run on this thread ends."""
    return (await state_of(_documents_thread(thread_id))).get("ids") or []


async def set_documents(thread_id: str, ids: list[str]) -> None:
    """See ``documents_of``. Kept for good: another process may go on with the run after a question."""
    await _write_state(_documents_thread(thread_id), _Documents, {"ids": ids}, "nothing")


class _BegunActions(TypedDict):
    actions: list[dict[str, Any]]


def _begun_thread(thread_id: str) -> str:
    return f"begun-{thread_id}"


async def begun_actions(thread_id: str) -> list[dict[str, Any]]:
    """The newest actions that turns of this conversation have begun, as ``add_begun_action`` was told of them."""
    actions = (await state_of(_begun_thread(thread_id))).get("actions") or []
    # A chat could have this id before it was kept for the app, with "actions" of its own.
    return [a for a in actions if isinstance(a, dict) and isinstance(a.get("name"), str) and isinstance(a.get("at"), int)]


async def add_begun_action(thread_id: str, at: int, name: str) -> None:
    """Keep for good that the tool ``name`` begins now, in the turn that began with ``at`` messages in the conversation.

    A turn that is stopped, or whose worker is killed, leaves nothing else of what it has done.
    """
    actions = [*await begun_actions(thread_id), {"at": at, "name": name}][-_MOST_BEGUN:]
    await _write_state(_begun_thread(thread_id), _BegunActions, {"actions": actions}, "nothing")


def plan_run_thread(run_id: str) -> str:
    return f"plan-run-{run_id}"


async def set_plan_run(run_id: str, **values: Any) -> None:
    """Remember ``values`` (see ``_PlanRun``) for good, where the questions are.

    Each in a record of its own: the plan and whoever stops it write at the same time.
    """
    for key, value in values.items():
        await _write_state(f"{plan_run_thread(run_id)}-{key}", _PlanRun, {key: value}, "nothing")


async def plan_run(run_id: str) -> dict[str, Any]:
    """See ``_PlanRun``. Empty for a run that nothing is known about."""
    known: dict[str, Any] = {}
    for key in _PlanRun.__annotations__:
        known |= await state_of(f"{plan_run_thread(run_id)}-{key}")
    return known


async def set_pause_run(pause_id: str, run_id: str) -> None:
    """Remember for good which run of a plan waits at this pause, or has taken its answer."""
    await _write_state(f"plan-pause-{pause_id}", _PlanPause, {"run_id": run_id}, "nothing")


async def pause_run(pause_id: str) -> str | None:
    return (await state_of(f"plan-pause-{pause_id}")).get("run_id")


async def set_open_step(run_id: str, step: int | None) -> None:
    """Remember for good which step of a plan's run may ask. None: no step, or none any more.

    It is kept where the questions are: whoever can read a question can read this.
    """
    await set_plan_run(run_id, open_step=step)


async def open_step(run_id: str) -> int | None:
    """See ``set_open_step``. None for a run that nothing is known about."""
    return (await plan_run(run_id)).get("open_step")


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
    empty when the step did not pause before. Raises ``RuntimeError`` when the
    run answers this step but its question is not found: the answer may be a no.
    """
    try:
        conf = get_config()["configurable"]
    except RuntimeError:  # not in a graph
        return []
    step = conf.get("checkpoint_ns", "").split("|")[0].rpartition(":")[2]
    questions: list[tuple[dict[str, Any], Any]] = []
    if can_pause():
        saved = await _saved(conf[_CHECKPOINTER], conf["thread_id"])
        status = read_task_statuses(saved.pending_writes or []).get(step) if saved else None
        given = conf.get(_GIVEN) or {}
        questions = [
            (pause.value, given.get(pause.id))
            for pause in (status.pending_interrupts if status else ()) if isinstance(pause.value, dict)
        ]
    if not questions and step and conf.get(_ANSWERED_STEP) == step:
        raise RuntimeError("The question that was answered could not be found, so nothing was done.")
    return questions


# ---------------------------------------------------------------------------
# Startup check
# ---------------------------------------------------------------------------


async def _check_questions_of_a_step() -> None:
    found: list[Any] = []

    async def ask(state: dict[str, Any]) -> dict[str, Any]:
        interrupt({"ask": "this"})
        return {}

    inner = StateGraph(dict)
    inner.add_node("ask", ask)
    inner.add_edge(START, "ask")
    inner_graph = inner.compile()

    async def work(state: dict[str, Any]) -> dict[str, Any]:
        found.append(await questions_of_this_step())
        await inner_graph.ainvoke({"a": 1})
        return {}

    outer = StateGraph(dict)
    outer.add_node("work", work)
    outer.add_edge(START, "work")
    graph = outer.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "check", **STRICT_RESUME}}
    await graph.ainvoke({"a": 1}, config)
    [pause] = await waiting_pauses(graph.checkpointer, "check")
    await graph.ainvoke((await approval_answer(graph, config, pause, "no")).query, config)
    if found != [[], [({"ask": "this"}, "no")]]:
        raise ValueError("a step does not find its question")


async def check_library() -> None:
    """Refuse to start when LangGraph does not store pauses and answers as read above.

    Pauses a small graph twice, in memory, and lets its step fail after the
    second answer. Then a step that asks inside a graph of its own must find its
    question, with the answer. Raises ``RuntimeError``.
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
        await _check_questions_of_a_step()
    except Exception as exc:
        raise RuntimeError(
            "The installed LangGraph does not fit app/features/workflow/pause_gate.py, so approvals "
            f"would not be safe. Install the version in requirements.txt. ({type(exc).__name__}: {exc})"
        ) from exc
