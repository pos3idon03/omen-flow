"""Plan steps that wait for a reviewer, and plans that wait for the user.

A step is a run of a standalone agent on a thread of its own. When that agent
asks a reviewer, the plan's job ends and the approval is an ordinary one for the
agent. The agent's state says which plan waits for it (``waits_for``), so nothing
else has to remember it. After the answer the worker lets the agent finish, and a
new job goes on with the plan, on the stream of the same run.

An answer counts only for the step that the run has open, which is stored before
the step begins (``pause_gate.set_open_step``) and cleared when it is over without
a question, and when the run ends (``close_questions``). The approvals name the run
too (``marks``), so they are closed at the same time.

A step can also ask the user. Then the run is over, and the answer starts a new run
that does not say which one it goes on from. So the pause is stored under the plan,
its step and its conversation (``begin_pause``). One answer takes it over
(``take_pause``), in one step with the check that the run that asked was not stopped,
as a run does with a thread (``run_event_stream.claim_thread``).

A stop of a plan that waits is stored with the plan's run, not only as a flag in
Redis, because the answer may come after that has expired.
"""

import hashlib
import json
from functools import partial
from typing import Any

from app.dal import approval_dal, deep_agent_conversation_dal
from app.dtos.deep_agent_orchestrator_dto import DeepAgentPlanStep
from app.features.agents import deep_agent_orchestrator
from app.features.approvals import approval_manager, approval_resume
from app.features.auth.ownership import PLAN_THREAD
from app.features.queue import queue_manager
from app.features.workflow import pause_gate
from app.features.workflow.checkpoint_pool import is_store_down
from app.features.workflow.run_event_stream import (
    TERMINAL_EVENT_TYPES,
    adopt_thread,
    claim_thread,
    get_run_status,
    give_answer_back,
    give_thread_back,
    has_answer,
    is_cancellation_requested,
    owner_of,
    plan_runs,
    queued_for,
    queued_on,
    take_answer,
    was_stopped,
)
from app.features.workflow.run_publisher import publish_event
from app.utils.errors import ApprovalOutOfDateError, PlanNotWaitingError, QuestionNotReadError, QuestionStoppedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WAITING_TEXT = "This step is waiting for a reviewer's approval. It will continue once they answer."
NOT_IN_A_PLAN = (
    "This step asked a question that can only be answered in the agent's own chat, so the plan was "
    "stopped. Nothing was done without an answer. Choose a reviewer in the agent's approval settings."
)
NOT_ASKED = "This step needs a reviewer's approval, but the reviewer could not be asked. Please start the plan again."
NOT_KNOWN = (
    "I could not check whether this step needs a reviewer's approval, so the plan was stopped. "
    "Please start it again."
)
PLAN_ENDED = "This request is out of date: the plan that asked for it has ended, so nothing was approved."
WENT_ON = "This request is out of date: the plan went on without this step, so nothing was approved."
CLOSED_TEXT = "This plan has ended, so the action that waited for a reviewer was not run."
FAILED_TEXT = "This step failed after the reviewer's answer, so the plan was stopped."


def plan_thread(conversation_id: str) -> str:
    """The thread under which the activity log, and so Live Runs, has the plans of a conversation. No graph runs on it."""
    return f"{PLAN_THREAD}{conversation_id}"


def is_plan_thread(thread_id: str) -> bool:
    return thread_id.startswith(PLAN_THREAD)


async def runs_on(thread_id: str) -> list[str]:
    """The runs of plans that end with a stop of this thread: a conversation's, or the one that its agent works for."""
    if is_plan_thread(thread_id):
        return sorted(await plan_runs(thread_id) | await queued_for(thread_id))
    step = await step_of(thread_id)
    return [step["run_id"]] if step and await is_wanted(step) else []


async def step_of(thread_id: str) -> dict[str, Any] | None:
    """The plan step that the agent on this thread works for."""
    return (await pause_gate.state_of(thread_id)).get("waits_for")


async def marks(thread_id: str) -> dict[str, Any]:
    """What an approval stores about the plan step that waits for it. Empty when there is none."""
    step = await step_of(thread_id)
    return {"plan_run_id": step["run_id"], "plan_step": step["step_number"]} if step else {}


async def is_wanted(step: dict[str, Any]) -> bool:
    """Whether the run of this plan still waits at this step: it was not stopped, did not end and did not go on.

    Other plans of the same conversation do not matter. The run's stream can
    only say no. It stays for as long as the plan waits and is gone an hour after
    the end, so without one the plan has ended, also when nothing else could be
    stored about that.
    """
    if await pause_gate.open_step(step["run_id"]) != step["step_number"]:
        return False
    if await is_cancellation_requested(step["run_id"]):
        return False
    if not await deep_agent_conversation_dal.get_conversation(step["conversation_id"], step["user_id"]):
        return False
    last = await _last_event(step)
    return bool(last) and last.get("type") not in TERMINAL_EVENT_TYPES


async def _last_event(step: dict[str, Any]) -> dict[str, Any]:
    return ((await get_run_status(step["run_id"])) or {}).get("last_event") or {}


async def ended_long_ago(run_id: str) -> bool:
    """Whether a run whose stream does not show an end had one: the stream is gone, and so is its open step."""
    return await get_run_status(run_id) is None and await pause_gate.open_step(run_id) is None


async def goes_on(run_id: str) -> bool:
    """Whether this run of a plan is still at work or waits: its stream has no end, and it was not stopped."""
    last = await get_run_status(run_id)
    return bool(last) and last["status"] == "running" and not await is_cancellation_requested(run_id)


async def close_if_unwanted(approval: dict[str, Any]) -> bool:
    """Whether the plan still waits for this approval. If not, its run is told that it is closed."""
    step = await step_of(approval["thread_id"])
    if step is None or await is_wanted(step):
        return True
    await say_it_is_closed(step, approval["thread_id"])
    return False


async def say_it_is_closed(step: dict[str, Any], thread_id: str) -> None:
    """End the stream of a run that the app still shows as waiting here. One that ended or went on is left alone."""
    last = await _last_event(step)
    if (last.get("waits_for_reviewer") or {}).get("thread_id") == thread_id:
        await publish_event(step["run_id"], {"type": "error", "content": CLOSED_TEXT})


async def close_questions(run_id: str, closed_by: str = "plan_ended", reason: str = PLAN_ENDED) -> None:
    """Let no question of this run count any more: it has ended, or its step is over.

    Either half is enough to refuse an answer. A failure is only logged.
    """
    for close in (
        partial(pause_gate.set_open_step, run_id, None),
        partial(approval_manager.close_for_plan, run_id, closed_by, reason),
    ):
        try:
            await close()
        except Exception as exc:
            logger.error("Questions of a plan not closed: run=%s error=%s", run_id, type(exc).__name__)


async def begin_waiting(step: dict[str, Any], question: dict[str, Any]) -> str | None:
    """Tell the app that the plan waits. Returns why it cannot, when nobody can answer."""
    if pause_gate.channel_of(question) not in pause_gate.REVIEWER_CHANNELS:
        return NOT_IN_A_PLAN
    if not question.get("resume_run_id"):
        return NOT_ASKED
    await _say_it_waits(step, question["agent_id"], question["thread_id"])
    return None


async def _say_it_waits(step: dict[str, Any], agent_id: str, thread_id: str) -> None:
    """With an event that the app shows as a message. Only ``execution_paused`` would let the user type an answer."""
    await publish_event(step["run_id"], {
        "type": "step_clarification", "message": WAITING_TEXT, "questions": [],
        "step": step["step_number"], "agent_name": step["agent_name"],
        "waits_for_reviewer": {"agent_id": agent_id, "thread_id": thread_id},
    })


async def _is_asked(agent_id: str, thread_id: str) -> bool:
    return any(approval_resume.is_open(row) for row in await approval_dal.list_for_thread(agent_id, thread_id))


async def after_answer(
    agent_id: str, thread_id: str, run_id: str, approval_id: str, ended: dict[str, Any],
) -> None:
    """Go on with the plan, if there is one, after the agent was given an answer.

    ``run_id`` is the agent's run and ``ended`` the result of its job. Safe to
    repeat: the plan's job has the approval's id. ``QueueReplyLostError`` means
    that this job may have been stored, so it must be repeated.
    """
    from app.features.workflow import stop

    step = await step_of(thread_id)
    if step is None:
        return
    if not await is_wanted(step):
        await say_it_is_closed(step, thread_id)
        return
    if ended.get("status") == "already_finished":  # a restart came between the agent's end and this
        last = ((await get_run_status(run_id)) or {}).get("last_event") or {}
        if last.get("type") == "done":
            ended = {**last, "status": "completed"}
    status = ended.get("status")
    if status == "already_resumed":
        return
    if status == "completed":
        ran = deep_agent_orchestrator.tools_that_ran(
            step["step_number"], step["agent_name"], ended.get("acted") or [], check=bool(ended.get("unfinished")),
        )
        try:
            await queue_manager.enqueue_deep_agent_resume(
                **{k: step[k] for k in ("run_id", "plan", "conversation_id", "user_id", "original_intent", "origin")},
                resume_from_step=step["step_number"], user_answer="", prior_context=step["context"] + ran,
                step_response=ended.get("response") or "", completed_before=step["completed"],
                step_error=ended.get("unfinished"), job_id=f"plan_step:{approval_id}", rights=step.get("rights"),
            )
            return
        except queue_manager.QueueReplyLostError:
            raise
        except Exception as exc:
            logger.error("Plan not continued: run=%s error=%s", step["run_id"], type(exc).__name__)
            message = FAILED_TEXT
    elif await _is_asked(agent_id, thread_id):  # another action, or the same one again
        await _say_it_waits(step, agent_id, thread_id)
        if await was_stopped(step["run_id"]):  # before the app, and so the route, could see that it waits again
            await stop.stop_plan(step["run_id"])
        return
    else:
        message = ApprovalOutOfDateError().message if status == "out_of_date" else FAILED_TEXT
        if note := ended.get("cut_off"):
            message = f"{message} {note}"
    await deep_agent_orchestrator.record_interrupted_resume(
        step["run_id"], step["conversation_id"], step["user_id"], step["origin"], message,
    )


async def stop_if_waiting(run_id: str) -> str | None:
    """End a plan that waits for a reviewer, after the user pressed Stop: no job is there to do it.

    Returns the thread of the agent that waits or that was given the answer. None when there is none.
    """
    from app.features.workflow import stop

    waits = (((await get_run_status(run_id)) or {}).get("last_event") or {}).get("waits_for_reviewer")
    step = await step_of(waits["thread_id"]) if waits else None
    if step is None:
        return None
    cut_off = await stop.cut_off_action(await approval_dal.list_on_thread(waits["thread_id"]))
    await deep_agent_orchestrator.record_stopped_execution(
        run_id, step["conversation_id"], step["user_id"], step["origin"], cut_off[1] if cut_off else "",
    )
    return waits["thread_id"]


# ---------------------------------------------------------------------------
# Plans that wait for the user
# ---------------------------------------------------------------------------


# The fields that a step had when pauses were first stored. These always count.
_FIRST_FIELDS = frozenset({"step_number", "agent_id", "agent_name", "description", "expected_input"})


def _says_something(field: str, value: Any) -> bool:
    """Whether this field of a step is an old one, or has another value than a plan from before it would get."""
    known = DeepAgentPlanStep.model_fields.get(field)
    return field in _FIRST_FIELDS or known is None or value != known.get_default(call_default_factory=True)


def _pause_id(plan: dict[str, Any], conversation_id: str, step_number: int) -> str:
    """Plans that paused before steps had some field must still be found, or a stop would not count."""
    steps = [{k: v for k, v in step.items() if _says_something(k, v)} for step in plan.get("steps", [])]
    pause = json.dumps([conversation_id, step_number, steps], sort_keys=True, default=str)
    return hashlib.sha256(pause.encode()).hexdigest()


async def begin_pause(
    run_id: str, plan: dict[str, Any], conversation_id: str, user_id: str, origin: str | None, step_number: int,
    ran: list[str] | None = None,
) -> None:
    """Remember that this run waits for the user, before the app is told.

    A failure is only logged: the plan can go on without this, but ``stop_if_paused`` cannot stop it.
    The answer is checked by the record of the pause, so that comes first: a stop then never
    claims to have ended a pause that an answer would still find open. ``ran`` are the lines of ``tools_that_ran``: what
    the browser sends back with the answer is not relied on for them.
    """
    try:
        if ran:
            await pause_gate.set_plan_run(run_id, ran=ran)
        await pause_gate.set_pause_run(_pause_id(plan, conversation_id, step_number), run_id)
        await pause_gate.set_plan_run(
            run_id, paused={"conversation_id": conversation_id, "user_id": user_id, "origin": origin},
        )
    except Exception as exc:
        logger.error("Pause of a plan not stored: run=%s error=%s", run_id, type(exc).__name__)


async def asker_of(
    plan: dict[str, Any], conversation_id: str, step_number: int, named: str | None = None,
) -> str | None:
    """The run that asked the user this, or the last one that took the answer. ``QuestionStoppedError`` when it was stopped.

    ``named`` is the run that is known to have asked. Otherwise the record of the pause says it.
    ``QuestionNotReadError`` when the store is down, so that a stopped one could not be told apart.
    """
    if await is_store_down():
        raise QuestionNotReadError()
    run_id = named or await pause_gate.pause_run(_pause_id(plan, conversation_id, step_number))
    if run_id and (await pause_gate.plan_run(run_id)).get("stopped"):
        raise QuestionStoppedError()
    return run_id


async def still_waits(run_id: str) -> bool:
    """Whether the record of this run says that it waits for the user, and that nobody has gone on from there."""
    return bool((await pause_gate.plan_run(run_id)).get("paused"))


async def take_pause(run_id: str, plan: dict[str, Any], conversation_id: str, step_number: int) -> None:
    """Let this run go on with a plan that waits for the user. Nothing may begin when this raises.

    ``PlanNotWaitingError`` when another run has the pause, ``QuestionStoppedError`` when the plan was
    stopped. Safe to repeat for the same run.
    """
    asker = await asker_of(plan, conversation_id, step_number, (await queued_on(run_id))[1])
    if asker == run_id:  # this is a second try
        return
    if not await take_answer(asker or _pause_id(plan, conversation_id, step_number), run_id):
        raise PlanNotWaitingError()
    if asker is None:  # from before this was stored
        return
    if await owner_of(pause_gate.plan_run_thread(asker)) not in (None, asker, run_id):  # all that an older version leaves
        raise PlanNotWaitingError()
    stopped = await claim_thread(pause_gate.plan_run_thread(asker), run_id, answers=True)
    if stopped == asker:
        raise QuestionStoppedError()
    if stopped:  # this run itself, since it began to prepare: it does nothing, and says so
        await give_answer_back(asker, run_id)
        return
    if ran := (await pause_gate.plan_run(asker)).get("ran"):
        await pause_gate.set_plan_run(run_id, ran=ran)
    await pause_gate.set_plan_run(asker, paused={})
    await pause_gate.set_pause_run(_pause_id(plan, conversation_id, step_number), run_id)


async def give_pause_back(
    run_id: str, plan: dict[str, Any], conversation_id: str, user_id: str | None, origin: str | None,
) -> None:
    """Undo ``take_pause``, for a run that never begins: the question waits for an answer again. Safe to repeat."""
    asker = (await queued_on(run_id))[1]
    pauses = [_pause_id(plan, conversation_id, step.get("step_number", 0)) for step in plan.get("steps", [])]
    if asker and await has_answer(asker, run_id):
        for pause_id in pauses:
            if await pause_gate.pause_run(pause_id) == run_id:
                await pause_gate.set_pause_run(pause_id, asker)
        if not await still_waits(asker):
            await pause_gate.set_plan_run(
                asker, paused={"conversation_id": conversation_id, "user_id": user_id, "origin": origin},
            )
        await give_thread_back(pause_gate.plan_run_thread(asker), run_id, asker)
    for pause in filter(None, (asker, *pauses)):  # last: it says that the rest is still to do
        await give_answer_back(pause, run_id)


async def stop_if_paused(run_id: str) -> bool | None:
    """End a plan that waits for the user, whose run was flagged: no answer counts any more.

    False when another run has taken the answer. None when that is not known.
    """
    paused = (await pause_gate.plan_run(run_id)).get("paused")
    if paused is None:
        return None
    if not paused or await adopt_thread(pause_gate.plan_run_thread(run_id), run_id) != run_id:
        return False
    await pause_gate.set_plan_run(run_id, stopped=True)
    await deep_agent_orchestrator.record_stopped_execution(
        run_id, paused["conversation_id"], paused["user_id"], paused["origin"],
    )
    return True
