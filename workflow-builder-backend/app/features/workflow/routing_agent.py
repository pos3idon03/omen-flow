"""RoutingAgent: dispatcher for global trigger channels via workflows liaison.

1. What waits for the sender: a question of a workflow (resume), or a pending route
   selection / attachment summary (liaison HITL). With more than one the sender says which.
2. Attachment summary gate when files are present.
3. Liaison LLM proposes one workflow; user confirms on-channel before execute.
4. Routing log entry.
"""

import asyncio
import uuid
from typing import Any

from app.dal import trigger_channel_dal, routing_log_dal, pending_interrupt_dal
from app.features.auth import owner_rights
from app.features.workflow import run_origin, sender_answers, workflow_executor
from app.features.workflow.agent_text import NOTHING_TO_SHOW
from app.features.workflow.channel_liaison_flow import (
    handle_pending_selection,
    propose_route_and_persist,
    refuse,
    show_pending,
    start_attachment_summary_gate,
)
from app.features.workflow.interrupt_notify import ask, show_action, store_and_notify_trigger_interrupt
from app.features.workflow.workflows_liaison_internal import needs_attachment_summary
from app.features.channels import channel_replier, pairing, telegram_mention
from app.utils.actions_begun import sentence_for_channel
from app.utils.answer_words import is_bare
from app.utils.errors import (
    ActionNotShownError,
    ActionTooLongError,
    ConversationRefusedError,
    QuestionNotReadError,
    ReviewerRequiredError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
)
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs

logger = get_logger(__name__)

NO_WORKFLOW_MESSAGE = "I couldn't find a workflow for that. Try describing it another way."
QUESTION_CLOSED_MESSAGE = "That question is no longer open. Mention me to start a new request."
TOO_OLD_MESSAGE = (
    f"That question is more than {sender_answers.KEEP.days} days old and is closed now. Please send your request again."
)
RESUME_FAILED_MESSAGE = "Something went wrong while continuing that request. Please check what was done before you ask again."
NO_MODEL_MESSAGE = (
    "This bot isn't ready to run workflows yet. "
    "Ask whoever set it up to choose a model for it."
)


async def route_incoming_message(
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    *,
    attachments: list[dict[str, Any]] | None = None,
    expects_pending: bool = False,
) -> dict[str, Any]:
    """Main routing pipeline: resume interrupts, liaison HITL, propose route, log.

    ``expects_pending`` means the message was accepted only because the
    sender had an open question; if that question is gone by now, nothing is
    routed or run.
    """

    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        logger.error("Routing agent: channel %s not found", channel_id)
        return {"status": "error", "detail": "channel not found"}

    if not pairing.may_write(channel, channel_type, event_payload):
        logger.warning("Message for a personal bot that is not its owner's, nothing is run: channel=%s", channel_id)
        return {"status": "ignored"}

    sender_key = channel_replier.extract_sender_key(channel_type, event_payload)
    if not sender_key:  # nobody could confirm the workflow
        logger.warning("Message without a sender, nothing is run: channel=%s", channel_id)
        return {"status": "no_sender"}

    ask_again = False
    if event_payload.get("has_mention"):
        cleaned = await telegram_mention.without_bot_name(channel, message)
        if cleaned is None:
            ask_again = telegram_mention.may_be_short_answer(message)
        elif not cleaned:
            return {"status": "ignored"}
        else:
            message = cleaned
        event_payload = {**{k: v for k, v in event_payload.items() if k != "has_mention"}, "text": message}

    answered = await _answer_what_waits(
        channel, channel_id, channel_type, sender_key, message, sender_info, event_payload, ask_again=ask_again,
    )
    if answered is not None:
        return answered

    if (ask_again or is_bare(message)) and await run_origin.waits_for_reviewer(channel_id, sender_key):
        # Meant for the reviewer's question, which nobody answers here. It is no request of its own either.
        await channel_replier.send_channel_message(
            channel, channel_type, run_origin.WAITS_MESSAGE, event_payload,
        )
        return {"status": "waiting_for_reviewer"}

    if expects_pending:
        # Accepted only for an open question, and neither check found one.
        await channel_replier.send_channel_message(
            channel, channel_type, QUESTION_CLOSED_MESSAGE, event_payload,
        )
        return {"status": "no_longer_open"}

    att = attachments or []
    if att and needs_attachment_summary(att, message).needs_context:
        gate = await start_attachment_summary_gate(
            channel, channel_id, channel_type, sender_key,
            message, event_payload, att,
        )
        await _create_log(
            channel_id, channel_type, message, sender_info, [], [],
        )
        return gate

    if not channel.get("llm_config_id"):
        logger.warning("Channel %s has no LLM config; cannot route", channel["id"])
        await _create_log(
            channel_id, channel_type, message, sender_info, [], [],
        )
        await channel_replier.send_channel_message(
            channel, channel_type, NO_MODEL_MESSAGE, event_payload,
        )
        return {"status": "no_match", "matched": [], "detail": "channel_llm_not_configured"}

    proposal = await propose_route_and_persist(
        channel=channel,
        channel_id=channel_id,
        channel_type=channel_type,
        sender_key=sender_key,
        message=message,
        event_payload=event_payload,
        attachments=attachments,
        attachment_summary=None,
        routing_context=None,
        rights=await owner_rights.of_channel(channel),
    )

    await _maybe_log_hitl(
        channel_id, channel_type, message, sender_info, proposal,
    )
    await _tell_no_route(channel, channel_type, event_payload, proposal)
    return proposal


async def _tell_no_route(
    channel: dict[str, Any],
    channel_type: str,
    event_payload: dict[str, Any],
    result: dict[str, Any],
) -> None:
    """Say so when no workflow matched, instead of staying silent."""
    if result.get("status") in {"no_match", "no_workflows"}:
        await channel_replier.send_channel_message(
            channel, channel_type, NO_WORKFLOW_MESSAGE, event_payload,
        )


async def _maybe_log_hitl(
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    result: dict[str, Any],
) -> None:
    status = result.get("status")
    if status == "routed":
        matched = result.get("matched") or []
        exec_part = result.get("execution") or {}
        await _create_log(
            channel_id, channel_type, message, sender_info,
            [{"workflow_id": mid, "name": ""} for mid in matched],
            [{
                "workflow_id": exec_part.get("workflow_id", matched[0] if matched else ""),
                "response": str(exec_part.get("response", ""))[:500],
                "status": "success" if exec_part.get("response") else "error",
            }],
        )
    elif status in {"no_match", "no_workflows"}:
        await _create_log(channel_id, channel_type, message, sender_info, [], [])


# ---------------------------------------------------------------------------
# Interrupt helpers
# ---------------------------------------------------------------------------


async def _answer_what_waits(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    *,
    ask_again: bool = False,
) -> dict[str, Any] | None:
    """Pass ``message`` on to what waits for the sender. When that could be more than one thing, ask which.

    With ``ask_again`` nobody can tell what ``message`` says, so it answers nothing.
    Returns None when nothing waits (caller continues to normal routing).
    """
    async def show_all(status: str, *, with_codes: bool) -> dict[str, Any]:
        """Without what the owner of the bot may not run any more: that is closed."""
        rights, shown = await owner_rights.of_channel(channel), False
        for one in waiting:
            code = one.code if with_codes else ""
            if not one.question:
                shown |= await show_pending(channel, channel_type, one.row, event_payload, rights, code)
            elif rights.can_run_workflow(one.row["workflow_id"]):
                await ask(channel, channel_type, one.row, one.question, event_payload, code)
                shown = True
            else:
                await pending_interrupt_dal.claim_interrupt(one.row["id"])
        return {"status": status} if shown else await refuse(channel, channel_type, event_payload)

    try:
        waiting = await sender_answers.waiting_for(channel_id, sender_key)
        asked_before = await sender_answers.ids_asked_before(message, channel_id, sender_key) if waiting else []
    except Exception as exc:
        # All stays open: the sender can answer again.
        logger.error("Question of the sender not checked: channel=%s error=%s", channel_id, type(exc).__name__)
        await channel_replier.send_channel_message(
            channel, channel_type, QuestionNotReadError().message, event_payload,
        )
        return {"status": "refused"}
    if not waiting:
        return None

    chosen, answer, by_code = None, "", False
    if not ask_again:
        chosen, answer, by_code = sender_answers.choose(message, waiting, asked_before)
    if (chosen is None or chosen.is_too_old) and any(one.is_too_old for one in waiting):
        for one in waiting:
            if one.is_too_old:
                await pending_interrupt_dal.claim_interrupt(one.row["id"])
        await channel_replier.send_channel_message(channel, channel_type, TOO_OLD_MESSAGE, event_payload)
        waiting = [one for one in waiting if not one.is_too_old]
        # This message may have been meant for the old one, so it answers none of the others.
        return await show_all("expired", with_codes=True) if waiting else {"status": "expired"}
    if ask_again:
        return await show_all("asked_again", with_codes=len(waiting) > 1)
    if chosen is None:
        return await show_all("asked_which", with_codes=True)

    if chosen.question:
        record = {**chosen.row, "code": chosen.code if len(waiting) > 1 else "", "by_code": by_code}
        return await _resume_interrupt(
            channel, channel_id, channel_type, sender_key, record, answer, sender_info, event_payload,
        )
    hitl = await handle_pending_selection(
        channel, channel_id, channel_type, sender_key, chosen.row, answer, event_payload, by_code=by_code,
    )
    if hitl is not None:
        if hitl.get("status") == "routed":
            await _maybe_log_hitl(channel_id, channel_type, message, sender_info, hitl)
        await _tell_no_route(channel, channel_type, event_payload, hitl)
    return hitl


async def _resume_interrupt(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    pending: dict[str, Any],
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
) -> dict[str, Any]:
    """Resume the workflow that asked the question of this record with the sender's answer, and return the result."""
    rights = await owner_rights.of_channel(channel)  # first: the question stays open when nobody can tell
    # Take the question before acting: a second reply that arrives during the
    # resume finds it already taken and resumes nothing.
    if not await pending_interrupt_dal.claim_interrupt(pending["id"]):
        return {"status": "already_handled"}
    if not rights.can_run_workflow(pending["workflow_id"]):
        return await refuse(channel, channel_type, event_payload)

    logger.info(
        "Resuming interrupted workflow %s (thread=%s) for sender=%s",
        pending["workflow_id"], pending["thread_id"], sender_key,
    )

    thread_id = pending["thread_id"]
    has_origin = await run_origin.begin_channel_answer(thread_id)
    try:
        result = await workflow_executor.resume_workflow(
            pending["workflow_id"], thread_id, message,
            requester_user_id=channel.get("user_id"), channel_question=pending,
        )
    except (ConversationRefusedError, RunStoppedError) as exc:
        if isinstance(exc, (ThreadBusyError, RunLockUnavailableError, ActionTooLongError, ActionNotShownError)):
            # The question was not answered: the sender can try again.
            await pending_interrupt_dal.reopen_interrupt(pending["id"])
        may_tell = await run_origin.flow_may_tell(thread_id) or not has_origin
        if may_tell and isinstance(exc, ActionNotShownError):
            await show_action(
                channel, channel_type, pending, exc.question, event_payload, pending["code"],
            )
        elif may_tell:
            await channel_replier.send_channel_message(
                channel, channel_type, exc.message, event_payload,
            )
        waiting = isinstance(exc, ReviewerRequiredError)
        return {"status": "waiting_for_reviewer" if waiting else "refused"}
    except Exception as exc:
        # Type only: the error text can echo what the user wrote. The question
        # stays closed, as before; the sender is told to ask again, but not
        # when the run had asked its reviewer: it goes on after that answer.
        logger.error(
            "Failed to resume workflow %s: %s", pending["workflow_id"], name_for_logs(exc),
        )
        may_tell = await run_origin.flow_may_tell(thread_id) or not has_origin
        if may_tell and not await run_origin.asks_reviewer(thread_id):
            await channel_replier.send_channel_message(
                channel, channel_type, sentence_for_channel(exc) or RESUME_FAILED_MESSAGE, event_payload,
            )
        return {"status": "resume_error", "detail": type(exc).__name__}
    except asyncio.CancelledError:
        await run_origin.flow_may_tell(thread_id)
        raise

    if result.get("interrupted"):
        await store_and_notify_trigger_interrupt(
            channel, channel_id, channel_type, sender_key,
            pending["workflow_id"], result, event_payload,
        )
    else:
        await run_origin.clear_origin(thread_id)
        await channel_replier.send_channel_message(
            channel, channel_type, run_origin.reply_of(result) or NOTHING_TO_SHOW, event_payload,
        )

    await _create_log(
        channel_id, channel_type, message, sender_info,
        [{"workflow_id": pending["workflow_id"], "name": "(resumed)"}],
        [{"workflow_id": pending["workflow_id"],
          "response": result.get("response", "")[:500],
          "status": "resumed"}],
    )

    return {
        "status": "resumed",
        "workflow_id": pending["workflow_id"],
        "thread_id": pending["thread_id"],
    }


async def _create_log(
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    matched_workflows: list[dict[str, Any]],
    results: list[dict[str, Any]],
) -> None:
    try:
        await routing_log_dal.create_log({
            "id": str(uuid.uuid4()),
            "channel_id": channel_id,
            "channel_type": channel_type,
            "incoming_message": message[:2000],
            "sender_info": sender_info,
            "matched_workflows": matched_workflows,
            "results": results,
        })
    except Exception as exc:
        logger.error("Failed to create routing log: %s", type(exc).__name__)
