"""Persist and deliver workflow interrupts for trigger channel executions."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.dal import pending_interrupt_dal
from app.features.channels import channel_replier, sender_question
from app.features.workflow import pause_gate
from app.features.workflow.pause_gate import WaitingPause, needs_reviewer
from app.features.workflow.run_event_stream import was_thread_stopped
from app.utils.errors import ActionNotShownError, NoQuestionError, ReviewerRequiredError
from app.utils.logger import get_logger

logger = get_logger(__name__)

NO_PROMPT = "Please provide additional information."  # for a question without a text
# Stored in the place of an action that could not be delivered, so that the sender is told once.
NOT_DELIVERED = "An action waits for your answer. It could not be shown here, so it cannot be approved here."
# Stored before an action that was shown with a code: a yes without it may be meant for another one.
WITH_CODE = "Shown with a code.\n"
# Stored when an answer could not be used: the next message may be about something else, so the question is shown first.
SHOW_AGAIN = "To be shown again."


def question_id(thread_id: str, pause_id: str | None) -> str:
    """The id of a question's record: always the same for one pause, so that it is asked once."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, f"{thread_id}:{pause_id}") if pause_id else uuid.uuid4())


async def store_and_notify_trigger_interrupt(
    channel: dict[str, Any],
    channel_id: str,
    channel_type: str,
    sender_key: str,
    workflow_id: str,
    result: dict[str, Any],
    event_payload: dict[str, Any],
) -> None:
    """Persist a question for the sender and ask it, once. Approvals are not the sender's to answer: they are told so.

    Nor is the question of a run that the user stopped. The flag is read after the
    question is stored, so a stop from before is always seen.
    """
    from app.features.workflow import run_origin, sender_answers

    notification_channel = result.get("notification_channel", "")
    if notification_channel in pause_gate.REVIEWER_CHANNELS:  # the executor has asked them already
        await run_origin.tell_waits(result.get("thread_id", ""))
        return

    interrupt_prompt = result.get("interrupt_prompt") or NO_PROMPT
    thread_id = result.get("thread_id", "")
    stored = await pending_interrupt_dal.create_interrupt({
        "id": question_id(thread_id, result.get("interrupt_id")),
        "channel_id": channel_id,
        "channel_type": channel_type,
        "workflow_id": workflow_id,
        "thread_id": thread_id,
        "interrupt_prompt": interrupt_prompt,
        "interrupt_node": result.get("interrupt_node") or "",
        "sender_key": sender_key,
        "event_payload": event_payload,
        "resolved": False,
    })
    if stored is None:
        logger.info("Question was asked before: thread=%s", thread_id)
        return
    if await was_thread_stopped(thread_id):
        await pending_interrupt_dal.resolve_interrupt(stored["id"])
        logger.info("Question not asked, its run was stopped: thread=%s", thread_id)
        return
    code = await sender_answers.code_beside_others(channel_id, sender_key, stored["id"])
    delivered = await ask(channel, channel_type, stored, result, event_payload, code)
    if not delivered:
        logger.warning(
            "Question not delivered: channel=%s type=%s workflow=%s",
            channel_id, channel_type, workflow_id,
        )

    logger.info(
        "Stored pending interrupt: workflow=%s, thread=%s, sender=%s, channel=%s",
        workflow_id, thread_id, sender_key, notification_channel or channel_type,
    )


async def ask(
    channel: dict[str, Any],
    channel_type: str,
    record: dict[str, Any],
    question: dict[str, Any],
    event_payload: dict[str, Any],
    code: str = "",
) -> bool:
    """Send the question of ``record`` to the sender. ``code`` names it when more than one waits for them."""
    show_again = record.get("interrupt_prompt") == SHOW_AGAIN
    if sender_question.is_action(question):
        if show_again:
            await _remember(record["id"], "")  # not shown yet, so a yes does not count
        return await show_action(channel, channel_type, record, question, event_payload, code)
    parts = (
        question.get("interrupt_prompt") or NO_PROMPT, question.get("interrupt_content"),
        code and f'Reply "{code}" followed by your answer.',
    )
    delivered = await channel_replier.send_channel_message(
        channel, channel_type, "\n\n".join(part for part in parts if part), event_payload,
    )
    if delivered and show_again:
        await _remember(record["id"], parts[0])
    return delivered


async def show_action(
    channel: dict[str, Any],
    channel_type: str,
    record: dict[str, Any],
    question: dict[str, Any],
    event_payload: dict[str, Any],
    code: str = "",
) -> bool:
    """Show the sender which action they are asked about. Only once all of it was shown can they approve it.

    When it cannot be delivered they are told so once, without its details.
    """
    from app.features.workflow import reviewer_questions

    message = sender_question.render(channel_type, question, reviewer_questions.note_of(question), code)
    delivered = await channel_replier.send_channel_message(
        channel, channel_type, message.text, event_payload, blocks=message.blocks,
    )
    if delivered:
        if not message.refusal:
            await _remember(record["id"], f"{WITH_CODE}{message.action}" if code else message.action)
    elif record.get("interrupt_prompt") != NOT_DELIVERED:
        no = f"no {code}".strip()
        if await channel_replier.send_channel_message(
            channel, channel_type, f'{NOT_DELIVERED} Reply "{no}" to reject it.', event_payload,
        ):
            await _remember(record["id"], NOT_DELIVERED)
    return delivered


async def reopen(record_id: str) -> None:
    """Let the sender answer again, once they were shown the question again."""
    await pending_interrupt_dal.set_prompt(record_id, SHOW_AGAIN)
    await pending_interrupt_dal.reopen_interrupt(record_id)


async def _remember(record_id: str, told: str) -> None:
    """Store what the sender was told about a question."""
    try:
        await pending_interrupt_dal.set_prompt(record_id, told)
    except Exception as exc:  # a yes shows it again
        logger.error("Shown question not stored: question=%s error=%s", record_id, type(exc).__name__)


def answer_to(record: dict[str, Any], answer: str) -> Callable[[list[WaitingPause]], WaitingPause]:
    """Finds, among the pauses a run waits at, the one that the sender was asked about with ``record``.

    It refuses an ``answer`` that would approve an action that the sender was not shown, or not in full.
    The record has a ``code`` when more than one question waits for the sender, and says whether the
    answer is ``by_code``. Without one it does not approve an action that was shown with a code.
    """
    from app.features.workflow import reviewer_questions
    from app.graph.nodes.agent_node.reviewed_calls import is_approval

    def find(pauses: list[WaitingPause]) -> WaitingPause:
        pause = next((p for p in pauses if question_id(record["thread_id"], p.id) == record["id"]), None)
        if pause is None:
            raise ReviewerRequiredError() if any(map(needs_reviewer, pauses)) else NoQuestionError()
        question = reviewer_questions.describe_pause(pause.id, pause.value)
        if sender_question.is_action(question) and is_approval(answer):
            message = sender_question.render(
                record["channel_type"], question, reviewer_questions.note_of(question), record.get("code", ""),
            )
            if message.refusal:
                raise message.refusal
            shown = record["interrupt_prompt"]
            if record.get("by_code"):
                shown = shown.removeprefix(WITH_CODE)
            if shown != message.action:
                raise ActionNotShownError(question)
        return pause

    return find
