"""The turns of a chat whose runs the server keeps: the question, the run and its result, whoever is connected.

A turn is one row of ``chat_messages``. It is "pending" from before the run is queued
(``kept``) until the run ends. ``publish_event`` has the result written here before it
tells the last event, so it does not matter where a run ended. The row names the run
that works for it (``run_id``) and the one that goes on after a reviewer's answer
(``resume_run_id``). No other run writes to it, but a video that is
ready after its run is written in later (``write_late``). What somebody types to answer
a question is a turn of its own. ``turn_results`` says what a row becomes.

Which row a run belongs to is kept in Redis, where only the server writes. The chat of an
agent without a conversation, as in the builder, has only ``agent_chat_history``: there
the run writes its answer, and how it ended without one is written here.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from app.dal import agent_dal, chat_dal, video_job_dal, workflow_dal
from app.features.auth.ownership import PLAN_THREAD
from app.features.queue.queue_manager import is_job_waiting
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import agent_history, thread_lock
from app.features.workflow.run_event_stream import (
    BEGUN_TTL_SECONDS,
    RUN_OWNER_TTL_SECONDS,
    TERMINAL_EVENT_TYPES,
    begun_at,
    begun_thread,
    events_of,
    get_run_status,
    owner_of,
    queued_for,
    queued_or_held,
    was_stopped,
)
from app.features.workflow.turn_results import (
    FAILED,
    STOPPED,
    VIDEO_COMES,
    as_read,
    closed,
    is_kept,
    is_open_question,
    role_of,
    row_after,
    run_summary,
    told_again,
    with_late,
)
from app.utils.errors import (
    NO_QUESTION_WAITING,
    ConversationNotFoundError,
    MessageAnsweredError,
    NotAQuestionError,
    ThreadBusyError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

TURN_PREFIX = "run_turn:"
CHATS_PREFIX = "user_chats:"
LET_GO_PREFIX = "run_let_go:"
_HISTORY = "history:"  # in the place of a conversation: the run is of an agent's chat without one
ON_ITS_WAY = timedelta(minutes=1)  # between the row and the job in the queue
WRITES_ITS_END = timedelta(seconds=30)  # between letting the thread go and the last event
NAMES_ITS_RUN = timedelta(minutes=5)  # for the pages of an older app, which wrote the row themselves

UNKNOWN_END = (
    "The server does not know any more how this ended. It may be done, in part or not at all. "
    "Please check what was done before you ask again."
)


# ---------------------------------------------------------------------------
# Beginning a turn
# ---------------------------------------------------------------------------


@asynccontextmanager
async def kept(
    run_id: str, user_id: str, conversation_id: str | None, message_id: str | None, *,
    thread_id: str, query: str, attachments: list[dict[str, Any]] | None, target_type: str, target_id: str | None,
    about: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any] | None]:
    """Keep the turn that this run is for, and queue the run inside. Yields its row.

    ``message_id`` is the row to go on in, which only an open proposal of a workflow can be. It
    keeps its first question. When the run is not queued, everything is as it was.
    ``about`` is kept with the row until the run ends. Without a conversation there is no row.
    """
    if not conversation_id:
        if target_type == "agent":
            await _set_turn(run_id, f"{_HISTORY}{target_id}", thread_id)
        try:
            yield None
        except Exception:
            await agent_history.take_back(run_id)
            raise
        return
    conversation = await chat_dal.get_conversation(conversation_id, user_id)
    before = await chat_dal.get_message(message_id, conversation_id) if conversation and message_id else None
    if not conversation or (message_id and not before):
        raise ConversationNotFoundError()
    if before:
        before = await settled(before)
        if before["message_type"] == "pending" and before["metadata"].get("run_id"):
            raise ThreadBusyError()
        if before["message_type"] != "route_proposal":  # what a run began in may have acted, also when it failed
            raise MessageAnsweredError()

    target = await (agent_dal.get_agent if target_type == "agent" else workflow_dal.get_workflow)(target_id) if target_id else None
    turn = {
        "message_type": "pending",
        "response": "",
        "workflow_name": (target or {}).get("name"),
        "metadata": {
            "query_attachments": attachments or ((before or {}).get("metadata") or {}).get("query_attachments") or [],
            "run_id": run_id,
            "started_at": datetime.now(UTC).isoformat(),
            **({f"{target_type}_id": target_id} if target_id else {}),
            **{key: value for key, value in (about or {}).items() if value},
        },
    }
    if before:
        row = await chat_dal.update_message(message_id, conversation_id, turn, only=as_read(before))
        if not row:  # another request has begun a run in it since
            raise ThreadBusyError()
    else:
        number = await chat_dal.get_next_order_number(conversation_id)
        row = await chat_dal.create_message({"chat_id": conversation_id, "query": query, "order_number": number, **turn})
    try:
        if conversation.get("thread_id") != thread_id:
            if not await chat_dal.update_conversation(conversation_id, user_id, {"thread_id": thread_id}):
                raise ConversationNotFoundError()  # deleted meanwhile, without this thread
        await _set_turn(run_id, row["chat_id"], row["id"])
        await redis_manager.redis.sadd(f"{CHATS_PREFIX}{user_id}", conversation_id)
        await redis_manager.redis.expire(f"{CHATS_PREFIX}{user_id}", RUN_OWNER_TTL_SECONDS)
        yield row
    except Exception:  # after a cancellation the job may be queued, so the row stays and is repaired when read
        await _undo(run_id, conversation, before, row)
        raise


async def _undo(
    run_id: str, conversation: dict[str, Any], before: dict[str, Any] | None, row: dict[str, Any],
) -> None:
    """A failure is only logged: ``settled`` ends the row then."""
    try:
        if before:
            was = {key: before.get(key) for key in ("message_type", "response", "workflow_name", "metadata")}
            await chat_dal.update_message(row["id"], conversation["id"], was, only=as_read(row))
        else:
            await chat_dal.delete_message(row["id"], conversation["id"])
        await chat_dal.update_conversation(
            conversation["id"], conversation["user_id"], {"thread_id": conversation.get("thread_id")},
        )
    except Exception as error:
        logger.error("Turn that was not queued not taken back: run=%s error=%s", run_id, type(error).__name__)


# ---------------------------------------------------------------------------
# The row of a run
# ---------------------------------------------------------------------------


async def _set_turn(run_id: str, where: str, which: str) -> None:
    await redis_manager.redis.set(f"{TURN_PREFIX}{run_id}", f"{where}|{which}", ex=RUN_OWNER_TTL_SECONDS)


_at_work: dict[str, tuple[str, str]] = {}  # the ``_turn_of`` each run of this process, for when Redis is away


@asynccontextmanager
async def remembered(run_id: str) -> AsyncIterator[None]:
    """Know where the result of this run belongs for as long as its job works, also without Redis."""
    try:
        if turn := await _turn_of(run_id):
            _at_work[run_id] = turn
    except Exception as exc:
        logger.warning("Turn of a run not read: run=%s error=%s", run_id, type(exc).__name__)
    try:
        yield
    finally:
        _at_work.pop(run_id, None)


async def _turn_of(run_id: str) -> tuple[str, str] | None:
    """The conversation and the row of this run, or ``_HISTORY`` with its agent, and the thread. None for other runs."""
    try:
        where, _, which = (await redis_manager.redis.get(f"{TURN_PREFIX}{run_id}") or "").partition("|")
    except Exception:
        if turn := _at_work.get(run_id):
            return turn
        raise
    return (where, which) if which else None


async def place_of(run_id: str) -> tuple[str | None, str | None]:
    """The ids of the conversation and of the row that keep this run, if any do."""
    turn = await _turn_of(run_id)
    return turn if turn and not turn[0].startswith(_HISTORY) else (None, None)


async def row_of(run_id: str) -> dict[str, Any] | None:
    """The row that waits for this run."""
    turn = await _turn_of(run_id)
    row = await chat_dal.get_message(turn[1], turn[0]) if turn and not turn[0].startswith(_HISTORY) else None
    return row if row and role_of(run_id, row) else None


async def choose_workflow(run_id: str, workflow: dict[str, Any]) -> None:
    """Name in the row of this run the workflow that was found for its message, which it now runs."""
    if row := await row_of(run_id):
        about = {"workflow_name": workflow["name"], "metadata": {**row["metadata"], "workflow_id": workflow["id"]}}
        await chat_dal.update_message(row["id"], row["chat_id"], about, only={"metadata->>run_id": run_id})


async def runs_of(chat_id: str) -> list[str]:
    """The runs that rows of this conversation wait for."""
    found = []
    for row in await chat_dal.list_unfinished([chat_id]):
        run_id = (row.get("metadata") or {}).get("run_id")
        if row["message_type"] == "pending" and run_id and await _turn_of(run_id) == (chat_id, row["id"]):
            found.append(run_id)
    return found


async def expect(thread_id: str, run_id: str) -> None:
    """Let the run that follows a reviewer's answer write to the row of the run that asked. A failure is only logged."""
    try:
        asker = await owner_of(thread_id)
        turn = await _turn_of(asker) if asker else None
        if turn and turn[0].startswith(_HISTORY):
            await _set_turn(run_id, *turn)
        elif turn and (row := await row_of(asker)):
            await _set_turn(run_id, *turn)
            await chat_dal.update_message(
                row["id"], row["chat_id"], {"metadata": {**row["metadata"], "resume_run_id": run_id}},
                only={f"metadata->>{role_of(asker, row)}": asker},
            )
    except Exception as exc:
        logger.error("Answer of a reviewer not expected in its chat: run=%s error=%s", run_id, type(exc).__name__)


async def _write(row: dict[str, Any], run_id: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    """The row with what came of this run, if it still waits for it. An answer that is there stays."""
    for _ in range(3):
        role = role_of(run_id, row)
        changed = row_after(row, run_id, events) if role and not is_kept(row, events[-1]) else None
        if changed is None:
            break
        only = {"message_type": row["message_type"], f"metadata->>{role}": run_id}
        if saved := await chat_dal.update_message(row["id"], row["chat_id"], changed, only=only):
            return saved
        now = await chat_dal.get_message(row["id"], row["chat_id"])  # somebody has written to it, or deleted it
        if now is None:
            break
        row = now
    return row


async def write_late(row: dict[str, Any], result_id: str, text: str) -> bool:
    """Write what became ready after its run into its turn, in the place of the sentence that announced it. The row keeps
    ``result_id``, so that it is not written twice. False when the row was changed meanwhile."""
    before, saved = row["response"], row.get("metadata") or {}
    change = {
        "response": with_late(before, text),
        "message_type": "exchange" if row["message_type"] in ("error", "terminated") else row["message_type"],
        "metadata": {**saved, "late_results": [*saved.get("late_results", []), result_id]},
    }
    return bool(await chat_dal.update_message(row["id"], row["chat_id"], change, only=as_read(row)))


async def _with_ordered_video(run_id: str, last: dict[str, Any]) -> dict[str, Any]:
    """The end of a run that was stopped, which says so when its video still comes."""
    try:
        is_said = VIDEO_COMES in (last.get("message") or "")  # by the try before
        if last["type"] != "terminated" or is_said or not await video_job_dal.is_ordered(run_id):
            return last
    except Exception as exc:  # its end is saved all the same
        logger.warning("Videos of a run not looked for: run=%s error=%s", run_id, type(exc).__name__)
        return last
    return {**last, "message": f"{last.get('message') or STOPPED} {VIDEO_COMES}"}


async def save_result(run_id: str, last: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Write what came of a run to its conversation, before its ``last`` event is told. Never raises.

    Returns the event as it is to be told: with the summary of the run, and the answer again when that was
    there already. False: it could not be written, so ``settled`` still needs the events.
    """
    for _ in range(2):  # a connection that was idle for long fails once
        try:
            turn = await _turn_of(run_id)
            row = await row_of(run_id)
            events, summary = await _told_before(run_id, row) if last["type"] == "done" else ([], None)
            if summary:
                last = {**last, "run_summary": summary}
            last = await _with_files(run_id, turn, row, last)
            if turn:
                last = await _with_ordered_video(run_id, last)
            if row:
                last = await _save_in_row(row, run_id, [*events, last])
            elif turn and turn[0].startswith(_HISTORY) and last["type"] in ("error", "terminated"):
                if last.get("refused"):
                    await agent_history.take_back(run_id)
                    return last, True
                said = last.get("message") or (STOPPED if last["type"] == "terminated" else FAILED)
                await agent_history.save_end(turn[0].removeprefix(_HISTORY), turn[1], said)
            return last, True
        except Exception as exc:
            logger.error("Result not saved in its conversation: run=%s error=%s", run_id, type(exc).__name__)
    return last, False


async def _with_files(
    run_id: str, turn: tuple[str, str] | None, row: dict[str, Any] | None, last: dict[str, Any],
) -> dict[str, Any]:
    """The end of an agent's run without an answer, with the files that the run has made. Nothing of an earlier turn."""
    if last["type"] not in ("error", "terminated") or last.get("refused"):
        return last
    in_history = turn and turn[0].startswith(_HISTORY)
    agent_id = turn[0].removeprefix(_HISTORY) if in_history else ((row or {}).get("metadata") or {}).get("agent_id")
    # One that never began has not saved its message, so the files there are of the turn before.
    try:
        thread_id = await begun_thread(run_id)
    except Exception as exc:  # its end is saved all the same
        logger.warning("Files of a run not looked for: run=%s error=%s", run_id, type(exc).__name__)
        return last
    files = await agent_history.files_of_turn(thread_id, agent_id) if thread_id else []
    return {**last, "attachments": files} if files else last


async def _told_before(run_id: str, row: dict[str, Any] | None) -> tuple[list[dict[str, Any]], str | None]:
    """The events of a run that has answered, and one line about it. Nothing without Redis: the answer is enough."""
    try:
        events = await events_of(run_id)
        return events, await _summary(run_id, row, events) if events else None
    except Exception as exc:
        logger.warning("Events of a run not read: run=%s error=%s", run_id, type(exc).__name__)
        return [], None


async def _summary(run_id: str, row: dict[str, Any] | None, events: list[dict[str, Any]]) -> str | None:
    """Of an agent or a workflow. The run of a plan has none."""
    if (await begun_thread(run_id) or "").startswith(PLAN_THREAD):
        return None
    began = _started_at(row["metadata"]) if row and role_of(run_id, row) == "run_id" else await begun_at(run_id)
    return run_summary(events, (datetime.now(UTC) - began).total_seconds() if began else 0)


async def _save_in_row(row: dict[str, Any], run_id: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Returns the last of these events, or the answer that the row had before."""
    last, waited = events[-1], row["message_type"] == "pending"
    if follows := last.get("resume_run_id") if last["type"] == "interrupt" else None:
        try:
            await _set_turn(follows, row["chat_id"], row["id"])
        except Exception as exc:  # ``expect`` does it again when the reviewer has answered
            logger.warning("Row not noted for an answer: run=%s error=%s", follows, type(exc).__name__)
    after = await _write(row, run_id, events)
    if waited and last.get("refused") and last.get("code") == NO_QUESTION_WAITING:
        await _close_asked(row["chat_id"], row["metadata"].get("answers"), last.get("message") or FAILED)
    return told_again(after) if role_of(run_id, after) and is_kept(after, last) else last


# ---------------------------------------------------------------------------
# Questions that nobody can answer any more
# ---------------------------------------------------------------------------


async def close_question(chat_id: str, message_id: str, reason: str) -> dict[str, Any]:
    """Close the question in this row, once. ``NotAQuestionError`` when it asks none."""
    row = await chat_dal.get_message(message_id, chat_id)
    while row:
        row = await settled(row)
        if row["message_type"] != "clarifier":
            raise NotAQuestionError()
        if not is_open_question(row):
            return row
        saved = await chat_dal.update_message(
            message_id, chat_id, {"metadata": closed(row, reason)}, only={"message_type": "clarifier"},
        )
        if saved:
            return saved
        row = await chat_dal.get_message(message_id, chat_id)
    raise ConversationNotFoundError()


async def _close_asked(chat_id: str, interrupt_id: str | None, reason: str) -> None:
    """Close the question with this id. Without one the thread asks nothing any more, so whichever is open."""
    for row in await chat_dal.list_questions(chat_id):
        if is_open_question(row) and interrupt_id in (None, row["metadata"].get("interrupt_id")):
            await close_question(chat_id, row["id"], reason)


async def close_asked(user_id: str, chat_id: str, interrupt_id: str | None, reason: str) -> None:
    """After an answer that was refused because its question is out of date. A failure is only logged."""
    try:
        if await chat_dal.get_conversation(chat_id, user_id):
            await _close_asked(chat_id, interrupt_id, reason)
    except Exception as exc:
        logger.error("Question not closed: conversation=%s error=%s", chat_id, type(exc).__name__)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


async def settled(row: dict[str, Any]) -> dict[str, Any]:
    """This row as it is now: a run may have ended without having written its result, or be lost. Never raises."""
    try:
        return await _settle(row)
    except Exception as exc:
        logger.error("Turn not checked: row=%s error=%s", row["id"], type(exc).__name__)
        return row


async def _running_in(rows: list[dict[str, Any]]) -> dict[str, str]:
    """By conversation, the run that is queued or at work for one of these rows."""
    running: dict[str, str] = {}
    for row in rows:
        try:
            if run_id := await _running_run(row):
                running[row["chat_id"]] = run_id
        except Exception as exc:
            logger.error("Turn not checked: row=%s error=%s", row["id"], type(exc).__name__)
    return running


async def with_running(conversations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each with ``running_run_id``, the run that is queued or at work for it. None when there is none, or nobody can tell."""
    running = await _running_in(await chat_dal.list_unfinished([c["id"] for c in conversations]))
    return [{**c, "running_run_id": running.get(c["id"])} for c in conversations]


async def others_at_work(user_id: str, but: set[str]) -> list[dict[str, Any]]:
    """The other conversations of this person that have a run at work, with it. None when nobody can tell."""
    try:
        key = f"{CHATS_PREFIX}{user_id}"
        if not (ids := list(await redis_manager.redis.smembers(key) - but)):
            return []
        rows = await chat_dal.list_unfinished(ids)
        if over := set(ids) - {row["chat_id"] for row in rows}:
            await redis_manager.redis.srem(key, *over)
        running = await _running_in(rows)
        found = await chat_dal.get_conversations(list(running), user_id) if running else []
        return [{**c, "running_run_id": running[c["id"]]} for c in found]
    except Exception as exc:
        logger.error("Other conversations at work not read: error=%s", type(exc).__name__)
        return []


async def running_on(thread_ids: list[str]) -> dict[str, str]:
    """The run that holds each thread, or is queued on it. Without one, or when nobody can tell, the thread is left out."""
    running: dict[str, str] = {}
    try:
        for thread_id, (queued, token) in (await queued_or_held(thread_ids)).items():
            if holder := thread_lock.run_of(token):
                running[thread_id] = holder
            for run_id in await queued_for(thread_id) if queued and not holder else ():
                if await is_job_waiting(run_id):
                    running[thread_id] = run_id
    except Exception as exc:
        logger.error("Runs at work not read: error=%s", type(exc).__name__)
    return running


async def _running_run(row: dict[str, Any]) -> str | None:
    row = await _settle(row)
    saved = row.get("metadata") or {}
    if row["message_type"] == "pending":
        return saved.get("run_id")
    follows = saved.get("resume_run_id")  # it is at work from the answer of the reviewer on
    return follows if follows and await thread_lock.holder_of(saved["thread_id"]) == follows else None


async def _settle(row: dict[str, Any]) -> dict[str, Any]:
    saved = row.get("metadata") or {}
    run_id = saved.get("run_id") if row["message_type"] == "pending" else None
    for one in (saved.get("resume_run_id"), run_id):
        if one and (events := await _ended(one, row)):
            return await _write(row, one, events)
    if row["message_type"] == "pending" and not run_id:
        return await _end_without_a_run(row)
    if not run_id or is_on_its_way(saved.get("started_at")):
        return row
    is_known = await _turn_of(run_id) == (row["chat_id"], row["id"])
    if is_known and await _is_at_work(run_id):
        return row
    if events := await _ended(run_id, row):  # since the first look
        return await _write(row, run_id, events)
    logger.warning("The end of a run is not known: run=%s", run_id)
    end = {"type": "terminated"} if is_known and await was_stopped(run_id) else {"type": "error", "message": UNKNOWN_END}
    return await _write(row, run_id, [await _with_ordered_video(run_id, end)])


async def _end_without_a_run(row: dict[str, Any]) -> dict[str, Any]:
    """A page of an older app wrote that it waits, and nothing here knows for what. A row that names a plan is the plan's."""
    saved, written = row.get("metadata") or {}, datetime.fromisoformat(row["created_at"])
    if saved.get("plan_id") or datetime.now(UTC) - written < NAMES_ITS_RUN:
        return row
    end = {"message_type": "error", "response": f"Error: {UNKNOWN_END}", "metadata": {**saved, "error": UNKNOWN_END}}
    return await chat_dal.update_message(row["id"], row["chat_id"], end, only=as_read(row)) or row


async def _is_at_work(run_id: str) -> bool:
    """Whether a run that has told no end will tell one. Its job says it until the run begins, and then its thread.

    The job of a worker that was killed is taken for being at work for hours. What it tells after all still counts.
    """
    thread_id = await begun_thread(run_id)
    if thread_id is None:
        return await is_job_waiting(run_id)
    if await thread_lock.holder_of(thread_id) == run_id:
        return True
    key, now = f"{LET_GO_PREFIX}{run_id}", datetime.now(UTC)
    await redis_manager.redis.set(key, now.isoformat(), nx=True, ex=BEGUN_TTL_SECONDS)
    seen = await redis_manager.redis.get(key)
    return not seen or now - datetime.fromisoformat(seen) < WRITES_ITS_END


async def _ended(run_id: str, row: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The events of a run of this row that has ended."""
    if await _turn_of(run_id) != (row["chat_id"], row["id"]):
        return None
    last = await get_run_status(run_id)
    return await events_of(run_id) if last and last["last_event"].get("type") in TERMINAL_EVENT_TYPES else None


def is_on_its_way(since: Any) -> bool:
    """Whether the job of something that was stored at this time may not be queued yet. A time far ahead is not trusted."""
    started = _started_at({"started_at": since})
    return started is not None and abs(datetime.now(UTC) - started) < ON_ITS_WAY


def _started_at(saved: dict[str, Any]) -> datetime | None:
    """None when it is not a time with a zone: a client can write it too."""
    try:
        started = datetime.fromisoformat(saved["started_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return started if started.tzinfo else None
