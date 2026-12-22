"""RoutingAgent: dispatcher for global trigger channels via workflows liaison.

1. What waits for the sender: a question of a workflow (resume), or a pending route
   selection / attachment summary (liaison HITL). With more than one the sender says which.
2. A bot with no workflow to run here, or none that fits the message, answers with the General Assistant.
3. Attachment summary gate when files are present.
4. The decision model (else the liaison LLM) proposes one workflow; user confirms on-channel before execute.
5. Routing log entry.
"""

import asyncio
import uuid
from contextlib import aclosing
from typing import Any

from app.dal import trigger_channel_dal, routing_log_dal, pending_interrupt_dal
from app.features.agents import general_agent
from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.approvals.approval_formatter import TOOL_FAILURE
from app.features.auth import owner_rights, ownership
from app.features.workflow import (
    agent_history, agent_tester, answer_files, channel_liaison_flow, made_files, pause_gate, run_origin, sender_answers, thread_lock,
    workflow_executor,
)
from app.features.workflow.agent_text import CUT_OFF, NO_ANSWER
from app.features.workflow.channel_liaison_flow import (
    handle_pending_selection,
    propose_route_and_persist,
    refuse,
    show_pending,
    start_attachment_summary_gate,
)
from app.features.workflow.interrupt_notify import SHOW_AGAIN, ask, reopen, show_action, store_and_notify_trigger_interrupt
from app.features.workflow.workflows_liaison_internal import needs_attachment_summary
from app.features.channels import answer_sender, channel_replier, pairing, telegram_mention
from app.utils.actions_begun import sentence_for_channel
from app.utils.answer_words import is_bare
from app.utils.config import get_llm_idle_seconds
from app.utils.encryption import keyed_hash
from app.utils.errors import (
    ActionNotShownError,
    ActionTooLongError,
    CodeNotApprovedError,
    ConversationRefusedError,
    QuestionNotReadError,
    ReviewerRequiredError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
    code_of,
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
NOT_USED_MESSAGE = "Your answer was not used. The question stays open: I will ask it again when you write next."
NO_MODEL_MESSAGE = (
    "This bot isn't ready to run workflows yet. "
    "Ask whoever set it up to choose a model for it."
)
ASSISTANT_FAILED_MESSAGE = "Sorry, I couldn't answer that just now. Please try again in a moment."
APPROVAL_MESSAGE = "That needs an approval, which can't be given here. Please ask for it in the app."
QUESTION_MESSAGE = "I can't finish that here: it needs an answer in the app."
TOOL_FAILED_MESSAGE = "A tool failed while answering. Please try again later or ask in the app."
BLOCKED_MESSAGE = "That message can't be sent on because it holds personal data."
# What the sender reads when the General Assistant stops for an interrupt of this type. Any other one is a question.
_INTERRUPT_MESSAGES = {"guard": APPROVAL_MESSAGE, TOOL_FAILURE: TOOL_FAILED_MESSAGE}
# Why no workflow is proposed, when the General Assistant cannot answer either.
_NO_ROUTE_MESSAGES = {"no_model": NO_MODEL_MESSAGE, "blocked": BLOCKED_MESSAGE}
ASSISTANT_BUSY_MESSAGE = "I'm still answering your previous message. Please wait for that answer, then write again."
CUT_OFF_NOTE = "(This answer was cut off before its end.)"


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

    rights = await owner_rights.of_channel(channel)
    workflows = await channel_liaison_flow.fetch_candidate_workflows(channel_type, rights.runnable_workflow_ids())
    if not workflows:
        await _create_log(channel_id, channel_type, message, sender_info, [], [])
        return await _answer_with_general_assistant(
            channel, channel_type, sender_key, message, event_payload, attachments,
        )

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
        rights=rights,
        workflows=workflows,
    )

    return await _after_proposal(channel, channel_type, sender_key, message, sender_info, event_payload, proposal)


async def _after_proposal(
    channel: dict[str, Any],
    channel_type: str,
    sender_key: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    """Log what ``message`` led to. Without a workflow for it the General Assistant answers, or the sender reads why not.

    A message that the guard blocks stays out of the log.
    """
    await _maybe_log_hitl(channel["id"], channel_type, message, sender_info, result)
    status = result.get("status")
    if status in {"no_match", "no_workflows"}:
        return await _answer_with_general_assistant(
            channel, channel_type, sender_key, result["message"], event_payload, result["attachments"],
        )
    if status in _NO_ROUTE_MESSAGES:
        await channel_replier.send_channel_message(channel, channel_type, _NO_ROUTE_MESSAGES[status], event_payload)
        return {"status": status, "matched": []}
    return result


async def _answer_with_general_assistant(
    channel: dict[str, Any],
    channel_type: str,
    sender_key: str,
    message: str,
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Answer as the General Assistant, in one conversation per sender and channel.

    It works for the owner of the bot, for nobody on a shared one, and reads the files sent to this bot.

    A personal bot answers only its owner, so there it runs with all its tools and skills.
    A shared bot runs it only with the tools it was seeded with: else the sender is told that there is no workflow.
    Without an answer (an error, a run that went idle) the sender reads ``ASSISTANT_FAILED_MESSAGE``.
    A question, an approval or a failed tool is closed, so that the next message is answered: nobody can answer it here.
    The sender reads that it needs the app, not to try again, which would only ask again. A failed tool may work later.
    The files that it has made follow, also after a run that did not end well. The log holds only the kind of error.
    """
    thread_id = channel_thread_id(channel["id"], sender_key)

    async def tell(text: str, files: list[dict[str, Any]] | None = None) -> None:
        chosen = await answer_files.choose_for_agent(GENERAL_AGENT_ID, thread_id, text, files or [])
        await answer_sender.send_answer(
            channel, channel_type, text, event_payload, chosen.files, thread_id,
            held=chosen.held, note=chosen.note, job=run_origin.this_job.get(),
        )

    async def made_now() -> list[dict[str, Any]]:
        """What the chat has kept of a run without an answer. It may have failed before its message was there."""
        made = await agent_history.files_of_turn(thread_id, GENERAL_AGENT_ID)
        return [file for file in made if file.get("storage_path") not in before]

    owner = channel.get("user_id")  # nobody for a shared bot
    # Only the owner reaches a personal bot: ``pairing.may_write`` lets nobody else write to it.
    if not owner and not await general_agent.reaches_only_its_tools():
        logger.warning("General Assistant not used: it has more than its own tools now: channel=%s", channel["id"])
        await tell(NO_WORKFLOW_MESSAGE)
        return {"status": "no_workflows", "matched": []}

    await ownership.record(thread_id, owner)
    if await ownership.owner_of(thread_id) != (owner or ownership.NOBODY):
        # Not the conversation of this bot: nothing of it is shown or continued.
        logger.warning("General Assistant not run, its conversation has another owner: channel=%s", channel["id"])
        await tell(ASSISTANT_FAILED_MESSAGE)
        return {"status": "general_assistant_failed", "matched": []}
    before = {file.get("storage_path") for file in await agent_history.files_of_turn(thread_id, GENERAL_AGENT_ID)}
    last: dict[str, Any] = {}  # the event that ended the run
    try:
        async with aclosing(agent_tester.run_standalone_agent_stream(
            agent_id=GENERAL_AGENT_ID,
            message=message,
            thread_id=thread_id,
            attachments=attachments or None,
            requester_user_id=owner,
            idle_seconds=get_llm_idle_seconds(),
            source_override="channel_general_assistant",
            channel_id=None if owner else channel["id"],  # a personal bot keeps its files in the folder of its owner
        )) as events:
            async for event in events:
                if event.get("type") in ("done", "error", "interrupt", "terminated"):
                    last = event
    except Exception as exc:
        last = {"type": "exception"}
        code = code_of(exc).get("code", "")
        logger.error(
            "General Assistant failed: channel=%s error=%s code=%s", channel["id"], name_for_logs(exc), code,
        )

    kind, unfinished = last.get("type"), last.get("unfinished", "")
    if kind == "error" and last.get("code") == ThreadBusyError.code:
        await tell(ASSISTANT_BUSY_MESSAGE)
        return {"status": "general_assistant_busy", "matched": []}
    if kind == "done" and unfinished != NO_ANSWER:
        note = CUT_OFF_NOTE if unfinished == CUT_OFF else unfinished
        await tell("\n\n".join(text for text in (last.get("response", ""), note) if text), last.get("attachments"))
        return {"status": "general_assistant", "matched": []}
    if kind == "interrupt":
        await _close_question(thread_id)
        await tell(_INTERRUPT_MESSAGES.get(last.get("interrupt_type"), QUESTION_MESSAGE), await made_now())
        return {"status": "general_assistant_interrupted", "matched": []}
    logger.warning("General Assistant gave no answer: channel=%s end=%s", channel["id"], kind or "none")
    await tell(ASSISTANT_FAILED_MESSAGE, await made_now())
    return {"status": "general_assistant_failed", "matched": []}


def channel_thread_id(channel_id: str, sender_key: str) -> str:
    """The conversation of this sender with the General Assistant on this bot.

    Keyed, so that nobody who knows the ids of the channel and the chat can work it out.
    The sender's id stays out of it.
    """
    conversation = keyed_hash(f"{channel_id}:{sender_key}")[:24]
    return agent_tester.thread_id_for(GENERAL_AGENT_ID, f"{ownership.BOT_THREAD.strip('-')}-{conversation}")


async def _close_question(thread_id: str) -> None:
    """Let the conversation wait for no answer: nobody on a channel can give it. Its chat keeps the files made before."""
    try:
        async with thread_lock.hold(thread_id):
            await made_files.keep(GENERAL_AGENT_ID, thread_id, await made_files.before_the_question(thread_id))
            await pause_gate.end_questions(thread_id)
    except Exception as exc:
        logger.error("Question of the General Assistant not closed: thread=%s error=%s", thread_id, type(exc).__name__)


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
    elif status in {"no_match", "no_workflows", "no_model"}:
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
    if chosen.question and chosen.row.get("interrupt_prompt") == SHOW_AGAIN and not by_code:
        return await show_all("asked_again", with_codes=False)  # nothing else waits, or a code would be needed

    if chosen.question:
        record = {**chosen.row, "code": chosen.code if len(waiting) > 1 else "", "by_code": by_code}
        return await _resume_interrupt(
            channel, channel_id, channel_type, sender_key, record, answer, sender_info, event_payload,
        )
    hitl = await handle_pending_selection(
        channel, channel_id, channel_type, sender_key, chosen.row, answer, event_payload, by_code=by_code,
    )
    if hitl is None:
        return None
    return await _after_proposal(channel, channel_type, sender_key, message, sender_info, event_payload, hitl)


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
        reason = sentence_for_channel(exc) or RESUME_FAILED_MESSAGE
        if isinstance(exc, CodeNotApprovedError):  # nothing ran
            await reopen(pending["id"])
            reason = f"{reason} {NOT_USED_MESSAGE}"
        may_tell = await run_origin.flow_may_tell(thread_id) or not has_origin
        if may_tell and not await run_origin.asks_reviewer(thread_id):
            await channel_replier.send_channel_message(
                channel, channel_type, reason, event_payload,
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
        await run_origin.send_result(channel, channel_type, {**result, "thread_id": thread_id}, event_payload)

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
