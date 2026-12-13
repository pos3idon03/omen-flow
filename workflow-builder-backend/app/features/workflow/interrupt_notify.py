"""Persist and deliver workflow interrupts for trigger channel executions."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.dal import pending_interrupt_dal
from app.features.channels import channel_replier, sender_question
from app.features.workflow.pause_gate import WaitingPause, needs_reviewer
from app.features.workflow.run_event_stream import was_thread_stopped
from app.utils.errors import ActionNotShownError, NoQuestionError, ReviewerRequiredError
from app.utils.logger import get_logger

logger = get_logger(__name__)


# The executor has already created these approvals and sent the Slack message.
_APPROVAL_CHANNELS = {"slack", "approvals_page"}


NO_PROMPT = "Please provide additional information."  # for a question without a text
# Stored in the place of an action that could not be delivered, so that the sender is told once.
NOT_DELIVERED = "An action waits for your answer. It could not be shown here, so it cannot be approved here."
# Stored before an action that was shown with a code: a yes without it may be meant for another one.
WITH_CODE = "Shown with a code.\n"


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
    """Persist a question for the sender and ask it, once. Approvals are not the sender's to answer.

    Nor is the question of a run that the user stopped. The flag is read after the
    question is stored, so a stop from before is always seen.
    """
    from app.features.workflow import sender_answers

    notification_channel = result.get("notification_channel", "")
    if notification_channel in _APPROVAL_CHANNELS:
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
    delivered = await ask(channel, channel_type, sender_key, stored, result, event_payload, code)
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
    sender_key: str,
    record: dict[str, Any],
    question: dict[str, Any],
    event_payload: dict[str, Any],
    code: str = "",
) -> bool:
    """Send the question of ``record`` to the sender. ``code`` names it when more than one waits for them."""
    if sender_question.is_action(question):
        return await show_action(channel, channel_type, sender_key, record, question, event_payload, code)
    parts = (
        question.get("interrupt_prompt") or NO_PROMPT, question.get("interrupt_content"),
        code and f'Reply "{code}" followed by your answer.',
    )
    return await channel_replier.send_channel_message(
        channel, channel_type, sender_key, "\n\n".join(part for part in parts if part), event_payload,
    )


async def show_action(
    channel: dict[str, Any],
    channel_type: str,
    sender_key: str,
    record: dict[str, Any],
    question: dict[str, Any],
    event_payload: dict[str, Any],
    code: str = "",
) -> bool:
    """Show the sender which action they are asked about. Only once all of it was shown can they approve it.

    When it cannot be delivered they are told so once, without its details.
    """
    from app.features.workflow import workflow_executor

    message = sender_question.render(channel_type, question, workflow_executor.note_of(question), code)
    delivered = await channel_replier.send_channel_message(
        channel, channel_type, sender_key, message.text, event_payload, blocks=message.blocks,
    )
    if delivered:
        if not message.refusal:
            await _remember(record["id"], f"{WITH_CODE}{message.action}" if code else message.action)
    elif record.get("interrupt_prompt") != NOT_DELIVERED:
        no = f"no {code}".strip()
        if await channel_replier.send_channel_message(
            channel, channel_type, sender_key, f'{NOT_DELIVERED} Reply "{no}" to reject it.', event_payload,
        ):
            await _remember(record["id"], NOT_DELIVERED)
    return delivered


async def _remember(record_id: str, told: str) -> None:
    """Store what the sender was told about an action."""
    try:
        await pending_interrupt_dal.set_prompt(record_id, told)
    except Exception as exc:  # a yes shows it again
        logger.error("Shown action not stored: question=%s error=%s", record_id, type(exc).__name__)


def answer_to(record: dict[str, Any], answer: str) -> Callable[[list[WaitingPause]], WaitingPause]:
    """Finds, among the pauses a run waits at, the one that the sender was asked about with ``record``.

    It refuses an ``answer`` that would approve an action that the sender was not shown, or not in full.
    The record has a ``code`` when more than one question waits for the sender, and says whether the
    answer is ``by_code``. Without one it does not approve an action that was shown with a code.
    """
    from app.features.workflow import workflow_executor
    from app.graph.nodes.agent_node.reviewed_calls import is_approval

    def find(pauses: list[WaitingPause]) -> WaitingPause:
        pause = next((p for p in pauses if question_id(record["thread_id"], p.id) == record["id"]), None)
        if pause is None:
            raise ReviewerRequiredError() if any(map(needs_reviewer, pauses)) else NoQuestionError()
        question = workflow_executor.describe_pause(pause.id, pause.value)
        if sender_question.is_action(question) and is_approval(answer):
            message = sender_question.render(
                record["channel_type"], question, workflow_executor.note_of(question), record.get("code", ""),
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
