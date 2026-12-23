"""The conversation in Slack or Telegram that started a run, and how it learns the outcome.

The channel flow answers the sender itself for as long as it runs the workflow.
Once the run waits for an approval, the answer is given elsewhere and a job goes
on with the run, so the conversation is stored here under the run's thread, from
before the run starts until it is over.

Other people can use the thread in the app. A request of theirs clears the origin,
and an answer they type hands the conversation over to the app, which its sender is told.
An origin also names the run it was stored for, and the state of a thread names the
run it has now, so one that could not be cleared never gets the words of another run.

Whoever tells the outcome takes the origin first, in one database step, and only
the one who got it sends. So an outcome is told once at most, and lost when the
process ends in between.
"""

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import approval_dal, pending_interrupt_dal, run_origin_dal, trigger_channel_dal, video_job_dal
from app.features.approvals.approval_expiry import is_expired
from app.features.channels import answer_sender, channel_replier
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import answer_files, pause_gate, thread_lock
from app.features.workflow.agent_text import NO_RESPONSE, last_agent_text
from app.features.workflow.interrupt_notify import question_id, store_and_notify_trigger_interrupt
from app.utils.answer_words import comment_of_rejection
from app.utils.errors import QuestionNotReadError, QuestionUnknownError
from app.utils.logger import get_logger

logger = get_logger(__name__)

REJECTED_MESSAGE = "Your request was not approved."
STEP_REJECTED_MESSAGE = "One step was not approved. The run continues."
EXPIRED_MESSAGE = "Your request was not approved, because nobody answered it in time."
STEP_EXPIRED_MESSAGE = "One step was not approved, because nobody answered it in time. The run continues."
DONE_MESSAGE = "Your request was approved. There is no text to show."
FAILED_MESSAGE = "Your request was approved, but the workflow failed. Please check what was done before you ask again."
STOPPED_MESSAGE = "This run was stopped."
WAITS_MESSAGE = "This waits for a reviewer's approval. I will answer here once they have decided."
HANDED_OVER_MESSAGE = "This conversation was continued in the app."

THREAD_PREFIX = "trigger_"  # of the threads that a channel starts: no other one has an origin

KEEP = timedelta(days=30)
_REMOVED_KEY = "run_origins:removed"  # while it exists, nobody looks for old ones
_REMOVE_EVERY_SECONDS = 3600

# In the stored payload, next to what the channel needs for a reply:
_OWNER = "_channel_owner"  # whose channel it was
_RUN = "_run"  # the "run_id" in the state of the run it was stored for
_JOB = "_job"  # the last job of the channel that worked on that run
_TOLD = "_told_to_wait"  # set once the sender knows that a reviewer is asked

this_job: ContextVar[str] = ContextVar("this_job", default="")  # set by the worker for a job of a channel

_sending: set[asyncio.Task] = set()  # the event loop keeps no reference of its own


# ---------------------------------------------------------------------------
# Storing
# ---------------------------------------------------------------------------


async def record_origin(
    *,
    thread_id: str,
    run_id: str,
    workflow_id: str,
    channel_id: str,
    channel_type: str,
    sender_key: str,
    event_payload: dict[str, Any],
    channel_owner: str | None = None,
) -> None:
    """Store where to answer, without what the sender wrote. ``channel_owner`` is None for a shared channel."""
    await run_origin_dal.create_origin({
        "thread_id": thread_id,
        "workflow_id": workflow_id,
        "channel_id": channel_id,
        "channel_type": channel_type,
        "sender_key": sender_key,
        "event_payload": {
            **{k: v for k, v in event_payload.items() if k != "text"},
            _OWNER: channel_owner, _RUN: run_id, _JOB: this_job.get(),
        },
    })


async def clear_origin(thread_id: str) -> None:
    """A failure is only logged: the origin fits no later run, and ``remove_old_origins`` comes later."""
    try:
        await run_origin_dal.take_origin(thread_id)
    except Exception as exc:
        logger.warning("Origin not cleared: thread=%s error=%s", thread_id, type(exc).__name__)


async def remove_old_origins() -> None:
    """Remove those of runs whose approval was never answered, or whose end was lost, and the videos that were told
    as long ago. Looks once an hour."""
    if not await redis_manager.redis.set(_REMOVED_KEY, "1", nx=True, ex=_REMOVE_EVERY_SECONDS):
        return
    before = (datetime.now(UTC) - KEEP).isoformat()
    removed = await run_origin_dal.delete_older_than(before)
    if removed:
        logger.info("Old origins removed: count=%d", removed)
    if removed := await video_job_dal.delete_over_before(before):
        logger.info("Old videos forgotten, their files stay: count=%d", removed)


async def _goes_on(thread_id: str) -> bool:
    """Whether the run still works or waits, so that another job will tell its end. Raises when nobody can tell."""
    return bool(await thread_lock.holder_of(thread_id)) or await pause_gate.can_be_answered(thread_id)


async def _state_of_its_run(origin: dict[str, Any]) -> dict[str, Any] | None:
    """The state of the run that the origin was stored for.

    None when the thread has another run by now: the origin is cleared then.
    Raises when it cannot be read, so that nothing is told.
    """
    thread_id = origin["thread_id"]
    state = await pause_gate.state_of(thread_id)
    if not state.get("run_id"):
        raise QuestionUnknownError()
    if state["run_id"] == (origin.get("event_payload") or {}).get(_RUN):
        return state
    logger.warning("Nothing told, the thread has another run now: thread=%s", thread_id)
    await clear_origin(thread_id)
    return None


# ---------------------------------------------------------------------------
# For what people type in the app. Only for the holder of the thread
# ---------------------------------------------------------------------------


async def begin_app_request(thread_id: str) -> None:
    """A request from the app begins on this thread: what it says is not for a channel."""
    if thread_id.startswith(THREAD_PREFIX):
        await clear_origin(thread_id)
        await _close_questions(thread_id)


async def hand_over_to_app(thread_id: str) -> None:
    """An answer typed in the app is about to be used: what the run says from now on stays there.

    The sender is told so, once. Raises ``QuestionNotReadError``, with nothing
    changed, when the origin cannot be cleared: it would fit the rest of this run.
    """
    if not thread_id.startswith(THREAD_PREFIX):
        return
    try:
        origin = await run_origin_dal.take_origin(thread_id)
    except Exception as exc:
        logger.error("Answer not used, origin not cleared: thread=%s error=%s", thread_id, type(exc).__name__)
        raise QuestionNotReadError() from None
    await _close_questions(thread_id)
    if origin is None:
        return
    try:
        if await _state_of_its_run(origin) is not None:
            _send_later(origin, HANDED_OVER_MESSAGE)
    except Exception as exc:
        logger.warning("Sender not told that the app goes on: thread=%s error=%s", thread_id, type(exc).__name__)


async def _close_questions(thread_id: str) -> None:
    """One that stays open does no harm: ``question_of`` finds no pause for it."""
    try:
        await pending_interrupt_dal.resolve_for_thread(thread_id)
    except Exception as exc:
        logger.error("Old questions not closed: thread=%s error=%s", thread_id, type(exc).__name__)


# ---------------------------------------------------------------------------
# For the channel flow
# ---------------------------------------------------------------------------


async def question_of(record: dict[str, Any]) -> dict[str, Any] | None:
    """The question that this record was made for. None when the run waits with it no more. Raises when nobody can tell."""
    from app.features.workflow import reviewer_questions

    thread_id = record["thread_id"]
    for pause in await pause_gate.open_pauses(thread_id):
        if question_id(thread_id, pause.id) == record["id"]:
            return reviewer_questions.describe_pause(pause.id, pause.value)
    return None


async def begin_channel_answer(thread_id: str) -> bool:
    """Whether the thread has an origin. ``this_job`` is the one that works on its run from now on.

    False when the database cannot say it.
    """
    try:
        origin = await run_origin_dal.get_origin(thread_id)
        if origin is None:
            return False
        await run_origin_dal.set_payload(thread_id, {**(origin["event_payload"] or {}), _JOB: this_job.get()})
        return True
    except Exception as exc:
        logger.warning("Origin not read: thread=%s error=%s", thread_id, type(exc).__name__)
        return False


async def flow_may_tell(thread_id: str) -> bool:
    """For the channel flow, when a run whose origin is stored did not end well: whether it may tell the sender.

    False when a stop has told the sender already. The origin is cleared, unless the run still goes on.
    """
    try:
        goes_on = await _goes_on(thread_id)
    except Exception as exc:
        logger.warning("Run not checked, origin kept: thread=%s error=%s", thread_id, type(exc).__name__)
        goes_on = True
    try:
        find = run_origin_dal.get_origin if goes_on else run_origin_dal.take_origin
        return await find(thread_id) is not None
    except Exception as exc:
        logger.error("Sender may not have been told: thread=%s error=%s", thread_id, type(exc).__name__)
        return False


async def asks_reviewer(thread_id: str) -> bool:
    """Whether the run waits for a reviewer, so that the sender must not ask for it again. True when nobody can tell."""
    try:
        return any(pause_gate.needs_reviewer(pause) for pause in await pause_gate.open_pauses(thread_id))
    except Exception as exc:
        logger.error("Sender not told, run not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        return True


async def waits_for_reviewer(channel_id: str, sender: str) -> bool:
    """Whether a run that this sender started waits for a reviewer. ``sender`` as for ``list_for_sender``."""
    for origin in await run_origin_dal.list_for_sender(channel_id, sender):
        if await asks_reviewer(origin["thread_id"]):
            return True
    return False


async def run_of_job_goes_on(job_id: str) -> bool:
    """Whether the run that a job of the channel worked on goes on although that job was cut off or failed.

    Then the sender must not ask for it again: an action could be done twice. A
    question for the sender that was lost with the job is asked now. One whose
    answer was lost cannot be answered again, so that run is given up. True also
    when nobody can tell.
    """
    if not job_id:
        return False
    if await answer_sender.told_by(job_id):
        return True
    try:
        origin = await run_origin_dal.get_of_job(job_id)
        if origin is None:
            return False
        if not await _goes_on(origin["thread_id"]):
            await clear_origin(origin["thread_id"])
            return False
        if await _state_of_its_run(origin) is None:
            return False
        await _tell_pause(origin)
        question = await _question_for_sender(origin["thread_id"])
        if question and not await pending_interrupt_dal.is_open(
            question_id(origin["thread_id"], question["interrupt_id"]),
        ):
            await clear_origin(origin["thread_id"])
            return False
    except Exception as exc:
        logger.error("Sender not told, run not checked: job=%s error=%s", job_id, type(exc).__name__)
    return True


# ---------------------------------------------------------------------------
# Telling
# ---------------------------------------------------------------------------


async def _nobody_answered(approval_id: str | None) -> bool:
    """Whether the system rejected it because its time had passed. No when it cannot be read. Never raises."""
    try:
        return bool(approval_id) and is_expired(await approval_dal.get_approval(approval_id) or {})
    except Exception as exc:
        logger.warning("Approval not read for its outcome: approval=%s error=%s", approval_id, type(exc).__name__)
        return False


async def deliver_resumed_result(
    *, thread_id: str, human_input: str, result: dict[str, Any], approval_id: str | None = None,
) -> None:
    """Tell the conversation that started this thread what became of it after a reviewer's ``human_input``.

    Never raises. Only for a run that has let the thread go.
    """
    if not thread_id.startswith(THREAD_PREFIX):
        return
    try:
        origin, status = await run_origin_dal.get_origin(thread_id), result.get("status")
        if origin is None:
            told = result.get("cut_off")  # by ``tell_cut_off``
            if not told and (status in ("completed", "interrupted", "restarted") or _is_failure(result)):
                logger.warning(
                    "Outcome not told, its conversation is not known any more: thread=%s status=%s", thread_id, status,
                )
            return
        state = await _state_of_its_run(origin)
        if state is None:
            return
        rejected = comment_of_rejection(human_input) is not None
        expired = rejected and await _nobody_answered(approval_id)
        if status == "interrupted":
            said = STEP_EXPIRED_MESSAGE if expired else STEP_REJECTED_MESSAGE
            await _tell_pause(origin, said if rejected else "")
        elif status != "completed" and await _goes_on(thread_id):
            await _tell_pause(origin)  # a repeated job: the first one may not have asked
        else:
            await _tell_end(thread_id, _texts_of_end(human_input, result, state, expired), status)
    except Exception as exc:
        logger.error("Outcome not told: thread=%s error=%s", thread_id, type(exc).__name__)


async def tell_waits(thread_id: str) -> None:
    """Tell the conversation that its run waits for a reviewer, once for the whole run. Never raises."""
    try:
        origin = await run_origin_dal.get_origin(thread_id)
        if origin is None or await thread_lock.holder_of(thread_id):  # over, or somebody goes on with it
            return
        if not any(pause_gate.needs_reviewer(pause) for pause in await pause_gate.open_pauses(thread_id)):
            return
        if await run_origin_dal.claim_key(origin, _TOLD):
            await _send(origin, [WAITS_MESSAGE])
    except Exception as exc:
        logger.warning("Sender not told that a reviewer is asked: thread=%s error=%s", thread_id, type(exc).__name__)


async def tell_stopped(thread_id: str, note: str = "") -> None:
    """Tell the conversation that the user stopped its run. Returns before it is sent: the caller holds the thread."""
    origin = await run_origin_dal.get_origin(thread_id)
    if origin is None or await _state_of_its_run(origin) is None:
        return
    if origin := await run_origin_dal.take_origin(thread_id):
        _send_later(origin, f"{STOPPED_MESSAGE} {note}".strip())


async def tell_cut_off(thread_id: str, note: str) -> None:
    """``tell_stopped`` for a run that failed after an approved action, which ``note`` is about."""
    origin = await run_origin_dal.get_origin(thread_id) if thread_id.startswith(THREAD_PREFIX) else None
    if origin and await _state_of_its_run(origin) is not None and (origin := await run_origin_dal.take_origin(thread_id)):
        _send_later(origin, note)


def _send_later(origin: dict[str, Any], text: str) -> None:
    """Returns before it is sent. Only for an origin that was taken."""
    task = asyncio.create_task(_send(origin, [text]))
    _sending.add(task)
    task.add_done_callback(_sending.discard)


async def send_late(origin: dict[str, Any], text: str) -> None:
    """Send what became ready after the run had ended, with its files. ``origin`` as it was during the run. Never raises."""
    await _send(origin, [text], has_files=True)


async def _tell_pause(origin: dict[str, Any], rejection: str = "") -> None:
    """The origin stays. ``rejection`` is what to say about a step that was just rejected.

    Only the job with the result of a rejection says so; a question has a record that is made once.
    """
    thread_id = origin["thread_id"]
    question = await _question_for_sender(thread_id)
    if not rejection and not question:
        await tell_waits(thread_id)
        return
    channel = await _channel_of(origin)
    if channel is None:
        await run_origin_dal.take_origin(thread_id)
        return
    if rejection:
        await _send(origin, [rejection])
    if question:
        await store_and_notify_trigger_interrupt(
            channel, origin["channel_id"], origin["channel_type"], origin["sender_key"],
            origin["workflow_id"], {**question, "thread_id": thread_id}, origin["event_payload"],
        )
    else:
        await tell_waits(thread_id)


async def _question_for_sender(thread_id: str) -> dict[str, Any] | None:
    """What the run asks its sender now. None while somebody works on the thread: they go on with it."""
    from app.features.workflow import reviewer_questions

    if await thread_lock.holder_of(thread_id):
        return None
    for pause in await pause_gate.open_pauses(thread_id):
        if not pause_gate.needs_reviewer(pause):
            return reviewer_questions.describe_pause(pause.id, pause.value)
    return None


async def _tell_end(thread_id: str, texts: list[str], status: str | None) -> None:
    origin = await run_origin_dal.take_origin(thread_id)
    if origin is None:
        return
    if texts:
        await _send(origin, texts, has_files=status == "completed")
    else:
        logger.warning("Run ended, nothing to tell: thread=%s status=%s", thread_id, status)


def _is_failure(result: dict[str, Any]) -> bool:
    return result.get("status") == "error" and not result.get("refused")  # a refused answer has changed nothing


def reply_of(result: dict[str, Any]) -> str:
    """What the sender gets of the result of a run. Empty when there was no reply."""
    response = result.get("agent_response", result.get("response")) or ""
    return "" if response == NO_RESPONSE else response


async def send_result(
    channel: dict[str, Any], channel_type: str, result: dict[str, Any], event_payload: dict[str, Any],
) -> None:
    """For the channel flow: tell the sender how a run ended, with the files of its answer."""
    thread_id, text = result["thread_id"], reply_of(result)
    await _send_with_files(channel, channel_type, text, event_payload, thread_id, result.get("workflow_id") or "")


async def _send_with_files(
    channel: dict[str, Any], channel_type: str, text: str, event_payload: dict[str, Any], thread_id: str, workflow_id: str,
) -> bool:
    chosen = await answer_files.choose(thread_id, workflow_id, text)
    return await answer_sender.send_answer(
        channel, channel_type, text, event_payload, chosen.files, thread_id,
        held=chosen.held, note=chosen.note, job=this_job.get(),
    )


def _texts_of_end(human_input: str, result: dict[str, Any], state: dict[str, Any], expired: bool) -> list[str]:
    """Empty for an answer that was refused and for a repeated job: these are no outcome."""
    status, rejection = result.get("status"), ""
    if expired:
        rejection = EXPIRED_MESSAGE
    elif (reason := comment_of_rejection(human_input)) is not None:
        rejection = f"{REJECTED_MESSAGE} Reason: {reason}" if reason else REJECTED_MESSAGE
    if status == "completed":
        response = reply_of(result)
        if rejection:
            return [rejection, response] if response else [rejection]
        return [response or last_agent_text(state.get("messages") or []) or DONE_MESSAGE]
    if status == "terminated":
        return [STOPPED_MESSAGE]
    if status == "restarted" or _is_failure(result):
        return [rejection or FAILED_MESSAGE]
    return []


async def _channel_of(origin: dict[str, Any]) -> dict[str, Any] | None:
    """The channel, if it still is the one that the run was started in and may send."""
    channel = await trigger_channel_dal.get_channel(origin["channel_id"])
    owner = (origin.get("event_payload") or {}).get(_OWNER)
    if (
        channel and channel.get("is_active")
        and channel.get("channel_type") == origin["channel_type"]
        and channel.get("user_id") == owner
    ):
        return channel
    logger.warning(
        "Outcome not told, the channel is gone or has changed: thread=%s channel=%s",
        origin["thread_id"], origin["channel_id"],
    )
    return None


async def _send(origin: dict[str, Any], texts: list[str], *, has_files: bool = False) -> None:
    """With ``has_files`` the last text is the answer, and its files follow. Never raises, except when cancelled."""
    sent = False
    try:
        channel = await _channel_of(origin)
        if channel is None:
            return
        for text in texts:
            if has_files and text is texts[-1]:
                sent = await _send_with_files(
                    channel, origin["channel_type"], text, origin["event_payload"], origin["thread_id"], origin["workflow_id"],
                )
            else:
                sent = await channel_replier.send_channel_message(
                    channel, origin["channel_type"], text, origin["event_payload"],
                )
            if not sent:
                break
    except Exception as exc:
        logger.error("Outcome not sent: thread=%s error=%s", origin["thread_id"], type(exc).__name__)
    finally:
        if not sent:
            logger.warning("The sender was not told everything: thread=%s", origin["thread_id"])
