"""RoutingAgent: dispatcher for global trigger channels via workflows liaison.

1. Pending workflow interrupt resume (same sender).
2. Pending route selection / attachment summary (liaison HITL).
3. Attachment summary gate when files are present.
4. Liaison LLM proposes one workflow; user confirms on-channel before execute.
5. Routing log entry.
"""

import asyncio
import uuid
from typing import Any

from app.dal import trigger_channel_dal, routing_log_dal, pending_interrupt_dal
from app.features.workflow import run_origin, workflow_executor
from app.features.workflow.agent_text import NOTHING_TO_SHOW
from app.features.workflow.channel_liaison_flow import (
    _execute_selected,
    propose_route_and_persist,
    start_attachment_summary_gate,
    try_handle_pending_selection,
)
from app.features.workflow.interrupt_notify import show_action, store_and_notify_trigger_interrupt
from app.features.workflow.workflows_liaison_internal import (
    fetch_candidate_workflows,
    liaison_result_to_matches,
    needs_attachment_summary,
    route_with_liaison_llm,
    to_liaison_refs,
)
from app.features.channels import channel_replier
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

logger = get_logger(__name__)

NO_WORKFLOW_MESSAGE = "I couldn't find a workflow for that. Try describing it another way."
QUESTION_CLOSED_MESSAGE = "That question is no longer open. Mention me to start a new request."
RESUME_FAILED_MESSAGE = "Something went wrong while continuing that request. Please ask again."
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

    sender_key = channel_replier.extract_sender_key(channel_type, event_payload)

    if sender_key:
        resume_result = await _try_resume_interrupt(
            channel, channel_id, channel_type, sender_key,
            message, sender_info, event_payload,
        )
        if resume_result is not None:
            return resume_result

    if sender_key:
        hitl = await try_handle_pending_selection(
            channel, channel_id, channel_type, sender_key,
            message, sender_info, event_payload,
        )
        if hitl is not None:
            if hitl.get("status") == "routed":
                await _maybe_log_hitl(
                    channel_id, channel_type, message, sender_info, hitl,
                )
            await _tell_no_route(
                channel, channel_type, sender_key, event_payload, hitl,
            )
            return hitl

    if expects_pending:
        # Accepted only for an open question, and neither check found one.
        if sender_key:
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, QUESTION_CLOSED_MESSAGE, event_payload,
            )
        return {"status": "no_longer_open"}

    att = attachments or []
    if att and needs_attachment_summary(att, None).needs_context and sender_key:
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
        if sender_key:
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, NO_MODEL_MESSAGE, event_payload,
            )
        return {"status": "no_match", "matched": [], "detail": "channel_llm_not_configured"}

    if not sender_key:
        return await _route_without_sender_hitl(
            channel, channel_id, channel_type, message, sender_info,
            event_payload, attachments,
        )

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
    )

    await _maybe_log_hitl(
        channel_id, channel_type, message, sender_info, proposal,
    )
    await _tell_no_route(channel, channel_type, sender_key, event_payload, proposal)
    return proposal


async def _tell_no_route(
    channel: dict[str, Any],
    channel_type: str,
    sender_key: str,
    event_payload: dict[str, Any],
    result: dict[str, Any],
) -> None:
    """Say so when no workflow matched, instead of staying silent."""
    if result.get("status") in {"no_match", "no_workflows"}:
        await channel_replier.send_channel_message(
            channel, channel_type, sender_key, NO_WORKFLOW_MESSAGE, event_payload,
        )


async def _route_without_sender_hitl(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """When no stable sender key exists, pick one workflow and execute immediately."""
    workflows = await fetch_candidate_workflows(channel_type, None)
    if not workflows:
        await _create_log(channel_id, channel_type, message, sender_info, [], [])
        return {"status": "no_workflows", "matched": []}

    refs = to_liaison_refs(workflows)
    llm_cfg = channel.get("llm_config_id")
    result = await route_with_liaison_llm(
        channel=channel_type,
        user_message=message,
        workflows=refs,
        llm_config_id=str(llm_cfg) if llm_cfg else None,
        attachment_summaries=None,
        routing_context=None,
        activity_source="routing",
        activity_actor="routing_agent",
    )
    matched, _alts = liaison_result_to_matches(workflows, result)
    if not matched:
        await _create_log(channel_id, channel_type, message, sender_info, [], [])
        return {"status": "no_match", "matched": []}

    wf_id = matched["id"]
    exec_result = await _execute_selected(
        channel, channel_id, channel_type, "",
        wf_id, event_payload, attachments,
    )
    out = {
        "status": "routed",
        "matched": [wf_id],
        "results_count": 1,
        "execution": exec_result,
    }
    await _maybe_log_hitl(channel_id, channel_type, message, sender_info, out)
    return out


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


async def _open_question(channel_id: str, sender_key: str) -> dict[str, Any] | None:
    """The oldest question of the sender that its run still waits with.

    Any other one is closed here: it was answered or ended in another way, and
    the thread may wait for somebody else by now.
    """
    while pending := await pending_interrupt_dal.get_pending_for_sender(channel_id, sender_key):
        if await run_origin.still_asked(pending):
            return pending
        logger.info("Question is not open any more, closed: thread=%s", pending["thread_id"])
        if not await pending_interrupt_dal.claim_interrupt(pending["id"]):
            break  # another message of the sender is being worked on
    return None


async def _try_resume_interrupt(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
) -> dict[str, Any] | None:
    """If the sender has a pending interrupt, resume the workflow and return result.

    Returns None when there is no pending interrupt (caller continues to normal routing).
    """
    try:
        pending = await _open_question(channel_id, sender_key)
    except Exception as exc:
        # It stays open: the sender can answer again.
        logger.error("Question of the sender not checked: channel=%s error=%s", channel_id, type(exc).__name__)
        await channel_replier.send_channel_message(
            channel, channel_type, sender_key, QuestionNotReadError().message, event_payload,
        )
        return {"status": "refused"}
    if not pending:
        return None

    # Take the question before acting: a second reply that arrives during the
    # resume finds it already taken and resumes nothing.
    if not await pending_interrupt_dal.claim_interrupt(pending["id"]):
        return {"status": "already_handled"}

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
            await show_action(channel, channel_type, sender_key, pending["id"], exc.question, event_payload)
        elif may_tell:
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, exc.message, event_payload,
            )
        waiting = isinstance(exc, ReviewerRequiredError)
        return {"status": "waiting_for_reviewer" if waiting else "refused"}
    except Exception as exc:
        # Type only: the error text can echo what the user wrote. The question
        # stays closed, as before; the sender is told to ask again, but not
        # when the run had asked its reviewer: it goes on after that answer.
        logger.error(
            "Failed to resume workflow %s: %s", pending["workflow_id"], type(exc).__name__,
        )
        may_tell = await run_origin.flow_may_tell(thread_id) or not has_origin
        if may_tell and not await run_origin.asks_reviewer(thread_id):
            await channel_replier.send_channel_message(
                channel, channel_type, sender_key, RESUME_FAILED_MESSAGE, event_payload,
            )
        return {"status": "resume_error", "detail": type(exc).__name__}
    except asyncio.CancelledError:
        await run_origin.flow_may_tell(thread_id)
        raise

    if result.get("interrupted") and sender_key:
        await store_and_notify_trigger_interrupt(
            channel, channel_id, channel_type, sender_key,
            pending["workflow_id"], result, event_payload,
        )
    else:
        await run_origin.clear_origin(thread_id)
        await channel_replier.send_channel_message(
            channel, channel_type, sender_key, run_origin.reply_of(result) or NOTHING_TO_SHOW, event_payload,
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
