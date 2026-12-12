"""The conversation in Slack or Telegram that started a run, and how it learns the outcome.

The channel flow answers the sender itself for as long as it runs the workflow.
Once the run waits for an approval, the answer is given elsewhere and a job goes
on with the run, so the conversation is stored here under the run's thread, from
before the run starts until it is over.

Whoever tells the outcome takes the origin first, in one database step, and only
the one who got it sends. So an outcome is told once at most, and lost when the
process ends in between.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import run_origin_dal, trigger_channel_dal
from app.features.channels import channel_replier
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.interrupt_notify import store_and_notify_trigger_interrupt
from app.utils.logger import get_logger

logger = get_logger(__name__)

REJECTED_MESSAGE = "Your request was not approved."
FAILED_MESSAGE = "Your request was approved, but the workflow failed. Please try again."
TYPED_FAILED_MESSAGE = "Something went wrong while continuing that request. Please ask again."
STOPPED_MESSAGE = "This run was stopped."
NO_RESPONSE = "No response generated"

KEEP = timedelta(days=30)

_OWNER = "_channel_owner"  # in the stored payload: whose channel it was

_sending: set[asyncio.Task] = set()  # the event loop keeps no reference of its own


# ---------------------------------------------------------------------------
# Storing
# ---------------------------------------------------------------------------


async def record_origin(
    *,
    thread_id: str,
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
        "event_payload": {**{k: v for k, v in event_payload.items() if k != "text"}, _OWNER: channel_owner},
    })


async def clear_origin(thread_id: str) -> None:
    """A failure is only logged: ``remove_old_origins`` comes later."""
    try:
        await run_origin_dal.take_origin(thread_id)
    except Exception as exc:
        logger.warning("Origin not cleared: thread=%s error=%s", thread_id, type(exc).__name__)


async def is_known(thread_id: str) -> bool:
    """Whether the thread has an origin. False when the database cannot say it."""
    try:
        return await run_origin_dal.get_origin(thread_id) is not None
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


async def remove_old_origins() -> None:
    """Remove those of runs whose approval was never answered, or whose end was lost."""
    removed = await run_origin_dal.delete_older_than((datetime.now(UTC) - KEEP).isoformat())
    if removed:
        logger.info("Old origins removed: count=%d", removed)


async def _goes_on(thread_id: str) -> bool:
    """Whether the run still works or waits, so that another job will tell its end. Raises when nobody can tell."""
    return bool(await thread_lock.holder_of(thread_id)) or await pause_gate.can_be_answered(thread_id)


# ---------------------------------------------------------------------------
# Telling
# ---------------------------------------------------------------------------


async def deliver_resumed_result(
    *, thread_id: str, workflow_id: str, human_input: str, result: dict[str, Any],
) -> None:
    """Tell the conversation that started this thread what became of it after ``human_input``.

    Does nothing for a thread without an origin, and never raises. Only for a run that has let the thread go.
    """
    try:
        origin = await run_origin_dal.get_origin(thread_id)
        if origin is None:
            return
        if result.get("status") == "interrupted":
            await _deliver_pause(origin, workflow_id, human_input, result)
        elif result.get("status") == "completed" or not await _goes_on(thread_id):
            await _deliver_end(thread_id, human_input, result)
    except Exception as exc:
        logger.error("Outcome not told: thread=%s error=%s", thread_id, type(exc).__name__)


async def tell_stopped(thread_id: str, note: str = "") -> None:
    """Tell the conversation that the user stopped its run. Returns before it is sent: the caller holds the thread."""
    origin = await run_origin_dal.take_origin(thread_id)
    if origin:
        task = asyncio.create_task(_send(origin, [f"{STOPPED_MESSAGE} {note}".strip()]))
        _sending.add(task)
        task.add_done_callback(_sending.discard)


async def _deliver_pause(
    origin: dict[str, Any], workflow_id: str, human_input: str, result: dict[str, Any],
) -> None:
    """The origin stays. No other job has this result, so nothing is sent twice."""
    rejection = _rejection(human_input)
    asks_sender = pause_gate.channel_of(result) not in pause_gate.REVIEWER_CHANNELS
    if not rejection and not asks_sender:
        return
    thread_id = origin["thread_id"]
    channel = await _channel_of(origin)
    if channel is None:
        await run_origin_dal.take_origin(thread_id)
        return
    if rejection:
        await _send(origin, [rejection])
    if asks_sender:
        await store_and_notify_trigger_interrupt(
            channel, origin["channel_id"], origin["channel_type"], origin["sender_key"],
            workflow_id, {**result, "thread_id": thread_id}, origin["event_payload"],
        )


async def _deliver_end(thread_id: str, human_input: str, result: dict[str, Any]) -> None:
    texts = _texts_of_end(human_input, result)
    origin = await run_origin_dal.take_origin(thread_id)
    if origin is None:
        return
    if texts:
        await _send(origin, texts)
    else:
        logger.warning("Run ended, nothing to tell: thread=%s status=%s", thread_id, result.get("status"))


def _rejection(human_input: str) -> str:
    """What to say about a rejection, in the words of ``approval_resume``. Empty for any other answer."""
    decision, _, feedback = human_input.partition(": ")
    if decision != "rejected":
        return ""
    return f"{REJECTED_MESSAGE} Reason: {feedback}" if feedback else REJECTED_MESSAGE


def _texts_of_end(human_input: str, result: dict[str, Any]) -> list[str]:
    """Empty for an answer that was refused and for a repeated job: these are no outcome."""
    status, rejection = result.get("status"), _rejection(human_input)
    if status == "completed":
        response = result.get("agent_response", result.get("response"))  # the first one has no evaluator's words
        return [text for text in (rejection, response) if text and text != NO_RESPONSE]
    if status == "terminated":
        return [STOPPED_MESSAGE]
    if status == "restarted" or (status == "error" and not result.get("refused")):
        return [rejection or (FAILED_MESSAGE if human_input == "approved" else TYPED_FAILED_MESSAGE)]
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


async def _send(origin: dict[str, Any], texts: list[str]) -> None:
    """Never raises, except when cancelled."""
    sent = False
    try:
        channel = await _channel_of(origin)
        if channel is None:
            return
        for text in texts:
            sent = await channel_replier.send_channel_message(
                channel, origin["channel_type"], origin["sender_key"], text, origin["event_payload"],
            )
            if not sent:
                break
    except Exception as exc:
        logger.error("Outcome not sent: thread=%s error=%s", origin["thread_id"], type(exc).__name__)
    finally:
        if not sent:
            logger.warning("The sender was not told everything: thread=%s", origin["thread_id"])
