"""What the server keeps of a conversation of plans: what the person said, the plans, their approvals and their runs.

Every row has a shape that the screens read (chat-frontend/src/utils/storedPlan.ts and loadConversation), also
in conversations from when the browser saved them. New in the metadata are ``run_id`` of a message and of what
came of it, and ``taken_by`` / ``taken_at`` of a plan or a question: the run that has its only answer.
"""

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from pydantic import ValidationError

from app.dal import chat_dal
from app.dal import deep_agent_conversation_dal as dal
from app.dal.agent_planner_dal import agent_planner, workflow_planner
from app.dtos.deep_agent_orchestrator_dto import DeepAgentPlan
from app.features.agents import agent_planner_turns, planning_runs, waiting_steps
from app.features.agents.plan_attachments import ATTACHMENTS_NOTE
from app.features.agents.planning_runs import meta
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import pause_gate
from app.features.workflow.chat_turns import UNKNOWN_END, is_on_its_way
from app.features.workflow.checkpoint_pool import is_store_down
from app.features.workflow.run_event_stream import (
    RUN_OWNER_TTL_SECONDS,
    get_run_status,
    is_cancellation_requested,
    run_owner,
    terminal_status,
)
from app.features.workflow.run_publisher import publish_event
from app.utils.errors import ConversationNotFoundError, PlanNotWaitingError, RequestBeingStartedError, ThreadBusyError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The types in the metadata of messages that are only for the page. Their twins: NOTE in storedPlan.ts
RUN_NOTE, APPROVED_NOTE, DISMISSED_NOTE = "run_id", "plan_approved", "plan_dismissed"
_NOTES = (RUN_NOTE, APPROVED_NOTE, DISMISSED_NOTE, ATTACHMENTS_NOTE)
# The types of what came of a planning that made nothing. They are shown, and no part of what the planner reads.
PLAN_ERROR, PLAN_STOPPED = "plan_error", "plan_stopped"

ENDED_PREFIX = "plan_lost:"  # + a run: somebody records its end
_PLANNINGS = (dal, agent_planner, workflow_planner)  # where the conversation of a planning can be

IN_CHAT_PREFIX = "plan_in_chat:"  # + a planning: "<chat>|<message>" of ``in_chat``


# ---------------------------------------------------------------------------
# Reading the messages
# ---------------------------------------------------------------------------


def _kind(message: dict[str, Any]) -> Any:
    return meta(message).get("type")


def _json_in(message: dict[str, Any]) -> dict[str, Any]:
    try:
        said = json.loads(message["content"])
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _said(message: dict[str, Any]) -> str:
    """A message as the page shows it."""
    if message["message_type"] == "plan":
        return str(_json_in(message).get("reasoning") or "Here is the execution plan:")
    asked = _json_in(message) if message["role"] == "assistant" and message["message_type"] == "message" else {}
    questions = asked.get("questions")
    if not isinstance(questions, list):
        return message["content"]
    texts = [str(q.get("question", "")) if isinstance(q, dict) else str(q) for q in questions]
    return "\n".join([str(asked.get("message") or ""), *(f"{n}. {text}" for n, text in enumerate(texts, 1))])


def history(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """What was said so far, for the planner."""
    return [
        {"role": m["role"], "content": _said(m)} for m in messages if _kind(m) not in (*_NOTES, PLAN_ERROR, PLAN_STOPPED)
    ]


def first_request(messages: list[dict[str, Any]]) -> str:
    """What the conversation is about: the first thing that the person asked for."""
    return next((m["content"] for m in messages if m["role"] == "user"), "")


def _newest(messages: list[dict[str, Any]], is_it: Any) -> dict[str, Any] | None:
    return next((m for m in reversed(messages) if is_it(m)), None)


def _newest_request(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    return _newest(messages, lambda m: m["role"] == "user")


def _after(messages: list[dict[str, Any]], row: dict[str, Any]) -> list[dict[str, Any]]:
    return messages[messages.index(row) + 1:]


def _waiting_plan(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest plan, if it still waits for an approval. The same rule: approvalOf in storedPlan.ts"""
    plan = _newest(messages, lambda m: m["message_type"] == "plan")
    if not plan or not meta(plan).get("saves_approval") or meta(plan).get("taken_by"):
        return None
    is_over = any(m["role"] == "user" or _kind(m) in (RUN_NOTE, APPROVED_NOTE, DISMISSED_NOTE) for m in _after(messages, plan))
    return None if is_over else plan


def _is_same(stored: dict[str, Any], plan: DeepAgentPlan) -> bool:
    try:
        return DeepAgentPlan.model_validate(_json_in(stored)) == plan
    except ValidationError:
        return False


def _as_sent(stored: dict[str, Any]) -> dict[str, Any]:
    """A plan as its runs get it. Without steps when it is none."""
    try:
        return DeepAgentPlan.model_validate(_json_in(stored)).model_dump()
    except ValidationError:
        return {}


# ---------------------------------------------------------------------------
# Making a plan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def asked(
    run_id: str, conversation_id: str, owner: str, text: str, message_type: str, attachments: list[dict[str, Any]],
) -> AsyncIterator[None]:
    """Keep what the person said, and queue the planning inside. When that is not queued, it is taken back."""
    conversation = await dal.get_conversation(conversation_id, owner)
    if not conversation:
        raise ConversationNotFoundError()
    before = _newest_request(await dal.list_messages(conversation_id))
    if before and (planning := meta(before).get("run_id")) and await planning_runs.belongs_to(planning, conversation_id):
        if await planning_runs.is_at_work(planning):
            raise ThreadBusyError()
    await planning_runs.expect(conversation_id, run_id)
    row = await dal.save_message({
        "conversation_id": conversation_id, "role": "user", "content": text, "message_type": message_type,
        "metadata": {"run_id": run_id, **({"query_attachments": attachments} if attachments else {})},
    })
    try:
        yield
    except RequestBeingStartedError:  # nobody knows whether it was queued. ``settled`` ends it if it was not
        raise
    except Exception:
        await _undo(run_id, conversation_id, [row])
        raise
    if not conversation.get("initial_query"):
        await note_first_query(conversation_id, owner, text)


@asynccontextmanager
async def in_chat(
    run_id: str, chat_id: str | None, user_id: str, text: str, attachments: list[dict[str, Any]], plan_id: str,
) -> AsyncIterator[str | None]:
    """Keep the message in the chat that it was written in, with its plan, and queue inside. Yields the id of that row.

    When the planning is certainly not queued, the row goes again. ``ConversationNotFoundError`` when the
    chat is not of this person.
    """
    if not chat_id:
        yield None
        return
    if not await chat_dal.get_conversation(chat_id, user_id):
        raise ConversationNotFoundError()
    message_id = str(uuid.uuid4())
    await redis_manager.redis.set(f"{IN_CHAT_PREFIX}{run_id}", f"{chat_id}|{message_id}", ex=RUN_OWNER_TTL_SECONDS)
    await chat_dal.create_message({
        "id": message_id, "chat_id": chat_id, "query": text, "response": "", "message_type": "message",
        "order_number": await chat_dal.get_next_order_number(chat_id),
        "metadata": {"query_attachments": attachments, "plan_id": plan_id},
    })
    try:
        yield message_id
    except RequestBeingStartedError:  # nobody knows whether it was queued
        raise
    except Exception:
        try:
            await chat_dal.delete_message(message_id, chat_id)
        except Exception as exc:
            logger.error("Message of a plan not taken back: chat=%s error=%s", chat_id, type(exc).__name__)
        raise


async def note_first_query(conversation_id: str, owner: str, text: str) -> None:
    """The preview in the list. A failure is only logged."""
    try:
        await dal.update_conversation(conversation_id, user_id=owner, data={"initial_query": text[:120]})
    except Exception as exc:
        logger.warning("Preview of a plan not saved: %s", type(exc).__name__)


async def request_of(run_id: str, conversation_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """The message that this planning is for, with all up to it. None when it was taken back or deleted."""
    messages = await dal.list_messages(conversation_id)
    row = _newest(messages, lambda m: m["role"] == "user" and meta(m).get("run_id") == run_id)
    return (row, messages[:messages.index(row) + 1]) if row else None


async def save_result(run_id: str, conversation_id: str, origin: str | None, event: dict[str, Any]) -> bool:
    """Save what an event of a planning says, if it is a result. False when there is another one already."""
    save = partial(planning_runs.save_result, dal, conversation_id, run_id)
    kind = event.get("type")
    if kind == "plan":
        return await save(
            role="assistant", message_type="plan", content=json.dumps(event["plan"], ensure_ascii=False),
            metadata={"saves_approval": True, "run_id": run_id, **({"origin": origin} if origin else {})},
        )
    if kind == "clarification":
        return await save(
            role="assistant", message_type="message", metadata={"run_id": run_id},
            content=json.dumps({"message": event.get("message"), "questions": event["questions"]}, ensure_ascii=False),
        )
    if kind in ("error", "terminated"):
        messages = await dal.list_messages(conversation_id)
        if planning_runs.result_of(messages, conversation_id, run_id):
            return False
        newest = _newest_request(messages)
        if not newest or meta(newest).get("run_id") != run_id:  # the person has gone on, and nothing waits for this
            return True
        return await save(
            role="system", message_type="message", content=event.get("content") or event.get("message") or "",
            metadata={"type": PLAN_STOPPED if kind == "terminated" else PLAN_ERROR, "run_id": run_id},
        )
    return True


# ---------------------------------------------------------------------------
# Running a plan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def approved(run_id: str, conversation_id: str, plan: DeepAgentPlan) -> AsyncIterator[None]:
    """Approve the plan that waits, and queue its run inside. When that is not queued, the plan waits as before.

    ``PlanNotWaitingError`` when it is not the newest one, or has an approval: of two at once one gets through.
    """
    row = _waiting_plan(await dal.list_messages(conversation_id))
    if not row or not _is_same(row, plan):
        raise PlanNotWaitingError()
    async with _taken(run_id, conversation_id, row, [
        {"role": "system", "content": "Plan approved.", "metadata": {"type": APPROVED_NOTE}},
    ]):
        yield


@asynccontextmanager
async def answered(
    run_id: str, conversation_id: str, plan: DeepAgentPlan, step: int, text: str, asked_by: str | None,
) -> AsyncIterator[str | None]:
    """Keep the person's answer to the question of this step, and queue what goes on inside. Yields the run that asked.

    ``PlanNotWaitingError`` unless the question is open, of the newest plan, and the one of ``asked_by`` if that
    is given. Two answers to one that could not be saved are told apart in the worker (``waiting_steps.take_pause``).
    """
    messages = await dal.list_messages(conversation_id)
    newest = _newest(messages, lambda m: m["message_type"] == "plan")
    if newest and not _is_same(newest, plan):
        raise PlanNotWaitingError()
    question = _newest(
        _after(messages, newest) if newest else messages,
        lambda m: m["role"] == "assistant" and m["message_type"] == "message" and meta(m).get("step") == step,
    )  # none when it could not be saved, which the step did not wait for
    named = meta(question).get("run_id") if question and newest else None
    if not isinstance(named, str) or not await planning_runs.belongs_to(named, conversation_id):  # a client can write it too
        named = None
    asker = await waiting_steps.asker_of(plan.model_dump(), conversation_id, step, named)
    if question and (meta(question).get("taken_by") or any(_kind(m) == RUN_NOTE for m in _after(messages, question))):
        raise PlanNotWaitingError()
    # A question from before it named its run has the record of the pause, and the oldest have none.
    is_open = (named or await waiting_steps.still_waits(asker)) if asker else (question and newest)
    if not is_open or (asked_by and asker and asked_by != asker):
        raise PlanNotWaitingError()
    async with _taken(run_id, conversation_id, question, [{"role": "user", "content": text}]):
        yield asker


@asynccontextmanager
async def _taken(
    run_id: str, conversation_id: str, row: dict[str, Any] | None, said: list[dict[str, Any]],
) -> AsyncIterator[None]:
    """The run note comes last, so without one nothing was queued: see ``_give_back_unused``."""
    await planning_runs.expect(conversation_id, run_id)
    if row and not await planning_runs.take(dal, row, run_id):
        raise PlanNotWaitingError()
    saved: list[dict[str, Any]] = []
    try:
        for message in said:
            message["metadata"] = {**meta(message), planning_runs.FOR_RUN: run_id}
        for message in [*said, {"role": "system", "content": run_id, "metadata": {"type": RUN_NOTE, "run_id": run_id}}]:
            saved.append(await dal.save_message({"conversation_id": conversation_id, "message_type": "message", **message}))
        yield
    except RequestBeingStartedError:  # nobody knows whether it was queued. ``settled`` ends it if it was not
        raise
    except Exception:
        await _undo(run_id, conversation_id, saved, row)
        raise


async def _undo(
    run_id: str, conversation_id: str, saved: list[dict[str, Any]], taken: dict[str, Any] | None = None,
) -> None:
    """A failure is only logged: ``settled`` ends what is left then."""
    try:
        for row in reversed(saved):
            await dal.delete_message(row["id"], conversation_id)
        if taken:
            await planning_runs.give_back(dal, taken, run_id)
    except Exception as exc:
        logger.error("What was not queued not taken back: run=%s error=%s", run_id, type(exc).__name__)


async def made_in(run_id: str) -> str | None:
    """The conversation that has what this planning made, also when its events are long gone."""
    if conversation_id := await planning_runs.conversation_of(run_id):
        for table in _PLANNINGS:  # the conversation is in one of them
            row = await table.get_message(planning_runs.result_id(conversation_id, run_id), conversation_id)
            if row and _kind(row) not in (PLAN_STOPPED, agent_planner_turns.STOPPED):
                return conversation_id
    return None


async def take_back(run_id: str) -> None:
    """Let the conversation be as before this run, which was withdrawn and never begins: it can be asked for again.

    For a planning, an approval, an answer, and a request to the agent planner or the workflow planner. Any other run is
    left alone. The end is told first, so that its job says nothing more (``deep_agent_orchestrator.is_withdrawn``). Safe to repeat after it
    raised: until it is done, the conversation refuses to be asked again.
    """
    for is_last in (False, True):  # a connection that was idle for long fails once
        try:
            if not (conversation_id := await planning_runs.conversation_of(run_id)):
                return
            if not await terminal_status(run_id):
                await publish_event(run_id, {"type": "terminated", "message": planning_runs.STOPPED, "withdrawn": True})
            if plan := _newest(await dal.list_messages(conversation_id), lambda m: m["message_type"] == "plan"):
                await waiting_steps.give_pause_back(
                    run_id, _as_sent(plan), conversation_id, await run_owner(run_id), meta(plan).get("origin"),
                )
            for table in _PLANNINGS:  # the conversation is in one of them
                await planning_runs.take_back(table, conversation_id, run_id)
            chat_id, _, message_id = (await redis_manager.redis.get(f"{IN_CHAT_PREFIX}{run_id}") or "").partition("|")
            if chat_id:
                await chat_dal.delete_message(message_id, chat_id)
            return
        except Exception as exc:
            logger.error("What was withdrawn not taken back: run=%s error=%s", run_id, type(exc).__name__)
            if is_last:
                raise


# ---------------------------------------------------------------------------
# What nobody has ended
# ---------------------------------------------------------------------------


async def settled(conversation_id: str, owner: str) -> list[dict[str, Any]]:
    """The messages, after what is lost has got its end. Never raises for that."""
    messages = await dal.list_messages(conversation_id)
    try:
        has_changed = [
            await _end_lost_planning(conversation_id, messages),
            await _give_back_unused(conversation_id, messages),
            await _end_lost_run(conversation_id, owner, messages),
        ]
    except Exception as exc:
        logger.error("Plans not checked: conversation=%s error=%s", conversation_id, type(exc).__name__)
        return messages
    return await dal.list_messages(conversation_id) if any(has_changed) else messages


async def _end_lost_planning(conversation_id: str, messages: list[dict[str, Any]]) -> bool:
    request = _newest_request(messages)
    run_id = meta(request).get("run_id") if request else None
    if not isinstance(run_id, str) or planning_runs.result_of(messages, conversation_id, run_id):
        return False
    return await planning_runs.end_lost(
        dal, conversation_id, run_id, request.get("created_at"), partial(save_result, run_id, conversation_id, None),
    )


async def _give_back_unused(conversation_id: str, messages: list[dict[str, Any]]) -> bool:
    """A plan or a question that a request had taken whose server crashed before it could queue the run."""
    row = _newest(messages, lambda m: meta(m).get("taken_by"))
    if not row or is_on_its_way(meta(row).get("taken_at")):
        return False
    if any(_kind(m) == RUN_NOTE for m in _after(messages, row)):
        return False
    await planning_runs.take_back(dal, conversation_id, meta(row)["taken_by"])
    return True


async def _end_lost_run(conversation_id: str, owner: str, messages: list[dict[str, Any]]) -> bool:
    """The newest run of a plan, when neither it nor the worker has said how it ended."""
    from app.features.agents import deep_agent_orchestrator

    note = _newest(messages, lambda m: _kind(m) == RUN_NOTE)
    run_id = meta(note).get("run_id") if note else None
    if not isinstance(run_id, str) or is_on_its_way(note.get("created_at")):
        return False
    if any(m["message_type"] == "execution_done" and meta(m).get("run_id") == run_id for m in _after(messages, note)):
        return False
    if not await planning_runs.belongs_to(run_id, conversation_id) or await planning_runs.is_at_work(run_id):
        return False
    origin = meta(_newest(messages, lambda m: m["message_type"] == "plan") or {}).get("origin")
    status, said = await terminal_status(run_id), UNKNOWN_END
    if not status and await is_cancellation_requested(run_id):
        await deep_agent_orchestrator.record_stopped_execution(run_id, conversation_id, owner, origin)
        return True
    if status == "error":  # its events end sooner than the conversation, which has to know it too
        last = ((await get_run_status(run_id)) or {}).get("last_event") or {}
        said = last.get("content") or last.get("message") or UNKNOWN_END
    elif status or await is_store_down() or (await pause_gate.plan_run(run_id)).get("paused") is not None:
        return False  # it waits for somebody, or its answer has started another run
    mark = f"{ENDED_PREFIX}{run_id}"
    if not await redis_manager.redis.set(mark, "1", nx=True, ex=RUN_OWNER_TTL_SECONDS):
        return False
    logger.warning("The end of a plan is not known: run=%s", run_id)
    is_saved = await deep_agent_orchestrator.record_interrupted_resume(run_id, conversation_id, owner, origin, said)
    if not is_saved:  # whoever reads the conversation next tries again
        await redis_manager.redis.delete(mark)
    return is_saved
