"""Stop: once it has answered "stopped", nothing of that run acts, nobody is asked, and the next message starts normally.

One rule does this. A thread has an owner: the run whose graph began on it last,
and whose question it waits with. A run becomes the owner in one step with the
check that neither it, nor the owner whose question it answers, was stopped
(``run_event_stream.claim_thread``), and ``thread_lock.Hold`` ends the graph of an
owner that is stopped later. So a stop only has to flag the right runs:

- the run itself (``stop_run``),
- and the owner, when the run was to answer its question and has not begun to,
- or the owner, whoever has the thread and whoever is queued for it, when the thread is named (``stop_thread``).

Then whoever can take the thread closes its approvals, ends its questions in the
checkpoint and records the stop, once (``_end``): the route, the run as it lets the
thread go, the next one to use the thread, or the scheduler. Until that is done the
owner's flag refuses every answer.

A run that is over, or that nobody knows any more, is not said to be stopped
(``Outcome``). A plan has a run of its own and agents on threads of their own
(``waiting_steps``); ``stop_plan`` stops both.
"""

import uuid
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from app.dal import approval_dal, logger_activity_dal
from app.features.approvals import approval_manager
from app.features.observability import activity_manager
from app.features.workflow import pause_gate, run_origin, thread_lock
from app.features.workflow.run_event_stream import (
    adopt_thread,
    begun_at,
    begun_thread,
    get_run_status,
    owner_of,
    queued_for,
    queued_on,
    request_cancellation,
    terminal_status,
    was_stopped,
    was_thread_stopped,
)
from app.features.workflow.run_publisher import publish_event
from app.utils import run_records
from app.utils.actions_begun import CHECK_FIRST
from app.utils.errors import OUT_OF_DATE_MESSAGE, RunLockUnavailableError, ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class Outcome(Enum):
    """What a stop did: whether it may be called stopped, and what to say."""

    ENDED = True, "Terminated"
    NOT_YET = True, "Cancellation requested."  # whoever has the thread ends it, or else the next one to use it
    NOT_BEGUN = True, "Cancellation requested"  # it will not begin
    OVER = False, "This run is over, so there was nothing to stop."
    NOTHING = False, "No active run"
    UNKNOWN = False, (
        "This run is not known any more, so it was not stopped. If its approval is still open, please reject it."
    )
    FAILED = False, "I could not find out whether this was stopped. Please try again."

    @property
    def stopped(self) -> bool:
        return self.value[0]

    @property
    def message(self) -> str:
        return self.value[1]

    @property
    def code(self) -> str:
        """The outcome as the routes return it (``StopOutcome``)."""
        return self.name.lower()


# ---------------------------------------------------------------------------
# Which runs to flag
# ---------------------------------------------------------------------------


async def stop_run(run_id: str) -> Outcome:
    """Stop this run, and end what it waits for or was to answer. Never raises."""
    try:
        await request_cancellation(run_id)
        return await _stop_run(run_id)
    except Exception as exc:
        logger.error("Run not stopped for certain: run=%s error=%s", run_id, type(exc).__name__)
        return Outcome.FAILED


async def _stop_run(run_id: str) -> Outcome:
    from app.features.agents import waiting_steps
    from app.features.workflow import cut_off_runs

    begun = await begun_thread(run_id)
    queued, asker = await queued_on(run_id)
    answer = await _answer_of(run_id)
    thread_id = begun or queued or (answer or {}).get("thread_id")
    if not thread_id:
        return Outcome.UNKNOWN
    if waiting_steps.is_plan_thread(thread_id):
        return await stop_plan(run_id)

    owner = await owner_of(thread_id)
    flagged = owner == run_id
    if not flagged:
        if answer:
            flagged = bool(await pause_gate.find_waiting_pause(thread_id, answer["interrupt_data"]))
            if flagged and await waiting_steps.runs_on(thread_id):
                return await stop_thread(thread_id)  # the plan waits for this answer
        elif queued:  # a typed message, for what waited then
            flagged = owner == asker and await pause_gate.takes_text(thread_id)
        if not flagged and begun and owner is None:
            since = await begun_at(run_id)
            if since is None:
                return Outcome.UNKNOWN
            flagged = not await cut_off_runs.went_on(thread_id, since)
        if flagged and owner is None:
            owner = await adopt_thread(thread_id, run_id)
            flagged = owner == run_id
        elif flagged:
            await request_cancellation(owner)
    outcome = await _hold_and_end(thread_id, owner) if flagged else Outcome.OVER
    if outcome is Outcome.OVER:
        if await thread_lock.holder_of(thread_id) == run_id:
            return Outcome.NOT_YET
        if not begun:
            return Outcome.NOT_BEGUN
    return outcome


async def _approval_of(run_id: str) -> dict[str, Any] | None:
    try:
        return await approval_dal.get_approval(str(uuid.UUID(run_id)))
    except ValueError:
        return None  # not the run of an approval


async def _answers_owner(run_id: str, thread_id: str) -> bool:
    """Whether the question that waits on this thread is the one that this run answers, or its own."""
    owner = await owner_of(thread_id)
    if owner == run_id:
        return True
    if approval := await _approval_of(run_id):
        return bool(await pause_gate.find_waiting_pause(thread_id, approval["interrupt_data"]))
    queued, asker = await queued_on(run_id)
    return owner == asker if queued else True  # one that was not queued found its question as it took the thread


async def _answer_of(run_id: str) -> dict[str, Any] | None:
    """The approval whose answer this run passes on, or will once it is given. None when it was given up."""
    approval = await _approval_of(run_id)
    if not approval or approval["status"] not in ("pending", "approved", "rejected"):
        return None
    return None if "resume_given_up_at" in (approval.get("metadata") or {}) else approval


async def flag_owner(thread_id: str) -> str | None:
    """Flag the owner of this thread, and return it. A question without one gets one, to be refused by its flag."""
    owner = await owner_of(thread_id)
    if owner is None and await pause_gate.waits(thread_id):
        owner = await adopt_thread(thread_id, uuid.uuid4().hex)
    if owner:
        await request_cancellation(owner)
    return owner


async def stop_thread(thread_id: str) -> Outcome:
    """Stop whatever this thread stands for: its run, the plan its agent works for, or the plans of a conversation.

    Never raises.
    """
    from app.features.agents import waiting_steps

    try:
        plans = await waiting_steps.runs_on(thread_id)
        stopped = [await stop_plan(run_id) for run_id in plans]
        if waiting_steps.is_plan_thread(thread_id):
            return _together(stopped)
        outcome = await _stop_owner(thread_id)
        return _together(stopped) if stopped else outcome
    except Exception as exc:
        logger.error("Thread not stopped for certain: thread=%s error=%s", thread_id, type(exc).__name__)
        return Outcome.FAILED


async def _stop_owner(thread_id: str) -> Outcome:
    holder = await thread_lock.holder_of(thread_id)
    if holder:
        await request_cancellation(holder)
    owner = await flag_owner(thread_id)  # after the holder's: that one can become the owner no more
    queued = await queued_for(thread_id)  # they are about to use the thread
    for run_id in queued:
        await request_cancellation(run_id)
    if holder:
        return Outcome.NOT_YET
    outcome = await _hold_and_end(thread_id, owner) if owner else Outcome.NOTHING
    return Outcome.NOT_BEGUN if queued and not outcome.stopped else outcome


def _together(outcomes: list[Outcome]) -> Outcome:
    """What to say about several plans. None: nobody knows which run to stop.

    One that is not known any more has nothing left that could act: a plan that waits for a reviewer keeps its stream.
    """
    for outcome in (Outcome.FAILED, Outcome.NOT_YET, Outcome.NOT_BEGUN, Outcome.ENDED):
        if outcome in outcomes:
            return outcome
    return Outcome.OVER if outcomes else Outcome.UNKNOWN


async def stop_plan(run_id: str) -> Outcome:
    """Stop this run of a plan, and what it waits for or was to answer. Never raises.

    A plan that waits has no job, so it is ended here. One that has a job looks at the
    flag before each step and after it has told the app that it waits, so it comes
    either to a flag that was set before, or the route sees here that it waits.
    """
    try:
        await request_cancellation(run_id)
        return await _stop_plan(run_id)
    except Exception as exc:
        logger.error("Plan not stopped for certain: run=%s error=%s", run_id, type(exc).__name__)
        return Outcome.FAILED


async def _stop_plan(run_id: str) -> Outcome:
    from app.features.agents import waiting_steps

    status = await terminal_status(run_id)
    if status == "waiting":
        step_thread = await waiting_steps.stop_if_waiting(run_id)
        if step_thread is None:
            return Outcome.FAILED
        await _stop_owner(step_thread)
        return Outcome.ENDED
    if status == "paused":
        ended = await waiting_steps.stop_if_paused(run_id)
        return Outcome.FAILED if ended is None else Outcome.ENDED if ended else Outcome.OVER
    if status:
        return Outcome.OVER
    if await get_run_status(run_id) or await pause_gate.open_step(run_id) is not None:
        return Outcome.NOT_YET
    if await begun_thread(run_id):
        return Outcome.OVER
    queued, asker = await queued_on(run_id)
    if asker:
        await stop_plan(asker)  # the plan that this run was to go on with
    return Outcome.NOT_BEGUN if queued else Outcome.UNKNOWN


# ---------------------------------------------------------------------------
# Ending what waits
# ---------------------------------------------------------------------------


async def _hold_and_end(thread_id: str, owner: str) -> Outcome:
    """End what the flagged ``owner`` left. Never raises: when that fails, its flag still refuses every answer."""

    async def end() -> Outcome:
        if await owner_of(thread_id) != owner:
            return Outcome.OVER
        waited = await pause_gate.waits(thread_id)
        if not waited and not await _last_record(thread_id):  # an agent's chat, which records only its questions
            return Outcome.OVER
        last = await _end(thread_id, owner)
        return Outcome.ENDED if waited or last not in run_records.FINAL else Outcome.OVER

    try:
        try:
            async with thread_lock.hold(thread_id) as held:
                return await held.finish(end)
        except (ThreadBusyError, RunLockUnavailableError):
            logger.info("Stopped run not ended yet, its thread is not free: thread=%s", thread_id)
            if await owner_of(thread_id) != owner:
                return Outcome.OVER
            if await thread_lock.holder_of(thread_id) in (owner, None) or await pause_gate.waits(thread_id):
                return Outcome.NOT_YET
            return Outcome.OVER  # a new message has the thread, and nothing was left for it to answer
    except Exception as exc:
        logger.error("Stopped run not ended yet: thread=%s error=%s", thread_id, type(exc).__name__)
        return Outcome.NOT_YET


async def end_if_stopped(thread_id: str, run_id: str | None = None, answers: bool = False) -> bool:
    """End what a stopped run left on this thread. Only for the holder of the thread. Returns whether it was stopped.

    ``run_id`` is the run that has, or had, the thread. When that was stopped while it
    ``answers`` a question, the question ends with it, also before it became the owner;
    when nothing waits the stop is recorded all the same.
    """
    run_stopped = bool(run_id) and await was_stopped(run_id)
    if run_stopped and answers and await _answers_owner(run_id, thread_id):
        await flag_owner(thread_id)
    owner_stopped = await was_thread_stopped(thread_id)
    if owner_stopped and await pause_gate.waits(thread_id):
        await _end(thread_id, await owner_of(thread_id))
    elif run_stopped and await _last_record(thread_id):
        await _record_and_tell(thread_id, run_id)
    return run_stopped or owner_stopped


async def finish_stop(thread_id: str) -> None:
    """``end_if_stopped`` for a thread that nobody holds. When somebody does, they do it."""
    try:
        async with thread_lock.hold(thread_id) as held:
            await held.finish(lambda: end_if_stopped(thread_id))
    except (ThreadBusyError, RunLockUnavailableError):
        logger.info("Stopped run not ended yet, its thread is not free: thread=%s", thread_id)


async def _end(thread_id: str, run_id: str | None) -> str | None:
    """Returns the last record of the thread before. A failure is only logged.

    Either of the first two steps is enough to refuse an answer, and so is the flag, which stays.
    """
    from app.features.workflow import made_files, workflow_executor

    note, agent_id, last = "", None, None
    try:
        if cut_off := await cut_off_action(await approval_dal.list_on_thread(thread_id)):
            note = cut_off[1]
        else:  # whoever started the run may approve too, and that has no record
            note = note_on(await pause_gate.actions_at_work(thread_id))
        agent_id = (await pause_gate.state_of(thread_id)).get("agent_id")
    except Exception as exc:
        logger.error("Approved actions not checked: thread=%s error=%s", thread_id, type(exc).__name__)

    async def close_approvals() -> None:
        from app.features.agents import waiting_steps

        reason = waiting_steps.PLAN_ENDED if await waiting_steps.step_of(thread_id) else ""
        await approval_manager.close_for_thread(thread_id, "plan_stopped", reason)

    async def record() -> None:
        nonlocal last
        last = await _record_and_tell(thread_id, run_id, note)

    async def tell_the_chat() -> None:
        from app.features.workflow import agent_tester

        if note and agent_id:
            await agent_tester.save_reply(agent_id, thread_id, note, [])

    async def tell_the_sender() -> None:
        if last != "workflow_completed":  # it ended just before
            await run_origin.tell_stopped(thread_id, note)

    for step in (
        lambda: made_files.keep_those_before_the_question(thread_id),  # first: each end that is told brings them
        close_approvals,
        lambda: _end_questions(thread_id, note),
        tell_the_chat,  # before the end of the run is told, which does not repeat it
        record,
        tell_the_sender,
        lambda: workflow_executor.delete_leftovers(thread_id),
    ):
        try:
            await step()
        except Exception as exc:
            logger.error("Stopped run not fully ended: thread=%s error=%s", thread_id, type(exc).__name__)
    return last


async def cut_off_action(approvals: list[dict[str, Any]]) -> tuple[dict[str, Any], str] | None:
    """The approved action that had begun and did not end, and what to say about it.

    Until its step ends, the checkpoint still has the question that was answered.
    """
    for row in approvals:
        if row["status"] != "approved" or "resume_started_at" not in (row.get("metadata") or {}):
            continue
        asked = row.get("interrupt_data") or {}
        if await pause_gate.find_waiting_pause(row["thread_id"], asked):
            return row, _partly_done(asked)
    return None


def _partly_done(asked: Any) -> str:
    tool = asked.get("tool_name") if isinstance(asked, dict) else None
    action = f"The approved action {tool}" if tool else "An approved action"
    return (
        f"{action} was at work when this was stopped, so it may already be partly done. "
        "Please check before you ask for it again."
    )


def note_on(actions: list[pause_gate.WaitingPause]) -> str:
    """What to say about ``pause_gate.cut_off_actions``. Empty without any."""
    return " ".join(dict.fromkeys(_partly_done(action.value) for action in actions))


def why_refused(note: str) -> str:
    """What whoever answers another question of that moment reads."""
    return f"{OUT_OF_DATE_MESSAGE} {note}"


async def end_cut_off_action(thread_id: str, acted: bool = False) -> str:
    """End what a thread waits for, when a step of it failed after its approved action may have run.

    Also when it has ``acted`` without an approval, and another one asks meanwhile.

    Nothing may go on from there: the graph would run that step again, whichever of
    its questions is answered. Only for the holder of the thread. Returns the note
    that its conversation keeps, and that the channel which started the run was
    sent. Empty, with nothing changed, when there is no such action.
    """
    from app.features.workflow import agent_tester

    note = note_on(await pause_gate.cut_off_actions(thread_id))
    if not note and acted and await pause_gate.waits(thread_id):
        note = CHECK_FIRST
    if not note:
        return ""
    agent_id = (await pause_gate.state_of(thread_id)).get("agent_id")
    await pause_gate.end_questions(thread_id, note)
    logger.warning("A step failed after its action, its run was ended: thread=%s", thread_id)
    for step in (
        lambda: approval_manager.close_for_thread(thread_id, "plan_ended", why_refused(note)),
        lambda: run_origin.tell_cut_off(thread_id, note),
    ):
        try:
            await step()
        except Exception as exc:  # the question has ended, so no answer counts
            logger.error("Cut off action not fully told: thread=%s error=%s", thread_id, type(exc).__name__)
    if agent_id:
        await agent_tester.save_reply(agent_id, thread_id, note, [])
    return note


async def end_failed_step(thread_id: str, acted: bool = False) -> tuple[str, bool]:
    """``end_cut_off_action`` for a run whose step has just failed, and whether the step may be tried again.

    Not when nobody can tell whether it has acted.
    """
    try:
        note = await end_cut_off_action(thread_id, acted)
        return note, not note and not acted
    except Exception as exc:
        logger.error("Failed step not checked, not tried again: thread=%s error=%s", thread_id, type(exc).__name__)
        return "", False


async def finish_cut_off(thread_id: str) -> str:
    """``end_cut_off_action`` for a thread that nobody holds. Empty when somebody does: they do it."""
    from app.features.workflow import made_files

    async def end() -> str:
        if await pause_gate.cut_off_actions(thread_id):
            await made_files.keep_those_before_the_question(thread_id)
        return await end_cut_off_action(thread_id)

    try:
        async with thread_lock.hold(thread_id) as held:
            return await held.finish(end)
    except (ThreadBusyError, RunLockUnavailableError):
        return ""


async def _end_questions(thread_id: str, note: str) -> None:
    if await pause_gate.waits(thread_id):
        await pause_gate.end_questions(thread_id, note)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


async def _record_and_tell(thread_id: str, run_id: str | None, note: str = "") -> str | None:
    before = await record_stop(thread_id)
    if before != "workflow_completed":  # it ended just before
        last = await get_run_status(run_id) if run_id else None
        if last and last["status"] not in ("done", "error", "terminated"):  # not every run has a stream
            told = {"type": "terminated", "thread_id": thread_id, **({"message": note} if note else {})}
            await publish_event(run_id, told)
    return before


async def _last_record(thread_id: str) -> dict[str, Any]:
    records = await logger_activity_dal.list_activities(thread_id=thread_id, event_types=list(run_records.LIFE), limit=1)
    return records[0] if records else {}


async def record_stop(thread_id: str, *, dismiss: bool = False, **fields: Any) -> str | None:
    """Record the stop in the activity log, once. Returns what the last record was before.

    Nothing is recorded for a run that is over. One at its step limit is over too and counts
    as completed, unless the operator takes it off Live Runs (``dismiss``). ``fields`` is what
    the caller knows about the run; otherwise its last record says it.
    """
    last = await _last_record(thread_id)
    if not dismiss and activity_manager.reason_of(last) == activity_manager.STEP_LIMIT:
        return "workflow_completed"
    if last.get("event_type") not in run_records.FINAL:
        await activity_manager.log_event(**{
            "workflow_id": last.get("workflow_id"), "workflow_name": last.get("workflow_name") or "",
            "thread_id": thread_id, "source": "workflow" if last else "agent_testing",
            "event_type": "workflow_terminated", "finished_at": datetime.now(UTC), **fields,
        })
    return last.get("event_type")
