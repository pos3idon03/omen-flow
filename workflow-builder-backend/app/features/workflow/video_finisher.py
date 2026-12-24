"""Finishes the videos that nobody works on, and brings each to whoever asked, unless its run did. Only in the worker.

It is no job of the queue, so a slow video takes no place of one. Every job comes here once more after its end: only the
conversation itself says whether the person has got the result, as a run can end between getting and telling it.
Each place gets the result in a way that can be repeated, so a restart in between does not tell it twice. Only a channel
cannot be asked what it has: it is told last, once at most, as in ``run_origin``.
"""

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from langchain_core.messages import HumanMessage

from app.dal import agent_chat_dal, chat_dal, deep_agent_conversation_dal, storage_dal, video_job_dal
from app.features.workflow import chat_turns, deleted_conversations, pause_gate, run_origin, thread_lock, video_jobs
from app.features.workflow.agent_text import last_agent_text, said_by_agent
from app.features.workflow.turn_results import with_late
from app.utils.errors import KeyForAnotherAddressError, RunLockUnavailableError, ThreadBusyError
from app.utils.image_upload import video_link
from app.utils.llm_compat import openrouter_video as provider
from app.utils.logger import get_logger

logger = get_logger(__name__)

LOOK_SECONDS = 15
_AT_ONCE = 20  # videos that are being made
_SOON, _LATER = timedelta(seconds=20), timedelta(minutes=5)  # for a run at work, and for a question to a person
_TRY_FOR = timedelta(days=2)
_READY = "The video is ready now."

_CUT_OFF = ("error", "terminated")  # the turns of runs that did not come to their end

_at_work: dict[str, asyncio.Task] = {}


class _NotYet(Exception):
    """The conversation cannot take the result now."""

    def __init__(self, wait: timedelta) -> None:
        self.wait = wait


def start() -> None:
    video_jobs.remove_old_files()
    video_jobs.in_background(_look_again_and_again())


async def _look_again_and_again() -> None:
    while True:
        try:
            await take_what_is_due()
        except Exception as exc:
            logger.error("Videos not looked at: error=%s", type(exc).__name__)
        await asyncio.sleep(LOOK_SECONDS)


async def take_what_is_due() -> list[asyncio.Task]:
    """Begin to work on the jobs whose lease is over, each in a task of its own."""
    now, begun = video_jobs.as_text(video_jobs.now()), []
    for due in await video_job_dal.list_due(now, video_job_dal.OVER, _AT_ONCE):  # quick, so they take no place of a slow one
        if job := await video_jobs.take(due["id"]):
            begun.append(video_jobs.in_background(_finish(job)))
    if (free := _AT_ONCE - len(_at_work)) <= 0:
        return begun
    for due in await video_job_dal.list_due(now, video_job_dal.OPEN, free):
        if job := await video_jobs.take(due["id"]):
            _at_work[job["id"]] = task = video_jobs.in_background(_finish(job))
            task.add_done_callback(lambda _, job_id=job["id"]: _at_work.pop(job_id, None))
            begun.append(task)
    return begun


async def _finish(job: dict[str, Any]) -> None:
    try:
        if job["status"] in video_job_dal.OVER:
            await _bring(job)
        else:  # it comes back here when it is over
            await video_jobs.work_on(job, await _place(job))
    except video_jobs.LeaseLostError:
        logger.info("Somebody else goes on with a video: job=%s", job["id"])


async def _place(job: dict[str, Any]) -> provider.Place:
    """Where the job was ordered, with the key that the app has for that now. One for another address never goes there."""
    from app.features.workflow.llm_provider import NO_KEY, key_fits, key_for, resolve_llm_config

    vendor, base_url = job["vendor_name"], job["base_url"]
    try:
        config = await resolve_llm_config({
            "config_id": job["caller"].get("config_id"), "base_url": base_url,
            "llm": {"vendor_name": vendor, "name": job["model_name"]},
        })
    except KeyForAnotherAddressError:
        config = {}
    is_same = key_fits({"vendor_name": (config.get("llm") or {}).get("vendor_name"), "base_url": config.get("base_url")}, vendor, base_url)
    return provider.place_of(key_for(base_url, config.get("api_key") if is_same else NO_KEY), base_url)


# -- telling --------------------------------------------------------------------------------------


async def _bring(job: dict[str, Any]) -> None:
    """Let the conversation have the result of a job that is over, if it does not have it yet."""
    if await video_jobs.is_of_a_deleted_conversation(job):
        await video_job_dal.delete(job["id"])
        return
    lease = video_jobs.Lease(job)
    if video_jobs.is_of_a_test(job):
        await lease.change(told=True)
        return
    try:
        text = await _write_unless_there(job)
    except _NotYet as later:
        await lease.change(later.wait)
        return
    except (ThreadBusyError, RunLockUnavailableError):
        await lease.change(_SOON)
        return
    except Exception as exc:
        logger.error("Result of a video not told yet: job=%s error=%s", job["id"], type(exc).__name__)
        if video_jobs.age_of(job) < _TRY_FOR:
            await lease.change(_LATER)
            return
        text = ""  # as of an agent that is deleted: there is no place for it any more
    await lease.change(told=True)
    if text and (origin := job["caller"].get("origin")):
        await run_origin.send_late(origin, text)


async def _write_unless_there(job: dict[str, Any]) -> str:
    """The text that the conversation got here. Empty when it had the result."""
    caller = job["caller"]
    plan_run = caller.get("plan_run_id")
    if plan_run and await thread_lock.holder_of(pause_gate.plan_run_thread(plan_run)):
        raise _NotYet(_SOON)
    try:
        async with thread_lock.hold(job["thread_id"]):  # it raises while a run has the thread
            if caller.get("conversation_id"):
                return await _to_plan(job, caller["conversation_id"])
            row = await _row_of_chat(caller)
            if caller.get("agent_id"):
                return await _to_agent(job, caller["agent_id"], row)
            return await _to_workflow(job, row)
    finally:  # what was written while somebody deleted the conversation goes too
        await deleted_conversations.finish(job["thread_id"])


def _is_said_in(text: str, job: dict[str, Any]) -> bool:
    """Whether the run has said the result itself. A failure has the words of others, so only when it knew of this one."""
    if job["status"] == "stored":
        return job["storage_path"] in text
    return bool(job["caller"].get("heard")) and job["reason"] in text


def _is_in_row(row: dict[str, Any] | None, job: dict[str, Any]) -> bool:
    return bool(row) and (
        _message_id(job) in (row.get("metadata") or {}).get("late_results", []) or _is_said_in(row["response"], job)
    )


async def _text_for(job: dict[str, Any]) -> str:
    if job["status"] != "stored":
        return job["reason"]
    if not (link := await storage_dal.get_signed_url(job["storage_path"])):
        raise RuntimeError("no link")
    return "\n\n".join(filter(None, [_READY, video_link(link), job["caller"].get("notes")]))


async def _to_plan(job: dict[str, Any], conversation_id: str) -> str:
    said = await deep_agent_conversation_dal.list_messages(conversation_id)
    # The text of a step can be a summary. Then the whole is beside it.
    if _is_among(said, job, lambda m: f"{m['content']} {m.get('metadata') or ''}"):
        return ""
    text = await _text_for(job)
    await deep_agent_conversation_dal.save_message({
        "id": _message_id(job), "conversation_id": conversation_id, "role": "assistant", "content": text, "message_type": "message",
    })
    return text


async def _to_agent(job: dict[str, Any], agent_id: str, row: dict[str, Any] | None) -> str:
    said = [m for m in await agent_chat_dal.get_thread_messages(agent_id, job["thread_id"]) if m["role"] == "assistant"]
    is_there, is_in_row = _is_among(said, job, lambda m: m["content"]), _is_in_row(row, job)
    if is_there and (is_in_row or not row):
        return ""
    text = await _text_for(job)
    if not is_there:
        await agent_chat_dal.save_message(agent_id, job["thread_id"], "assistant", text, message_id=_message_id(job))
    if not is_in_row:
        await _to_row(row, job, text)
    return text


async def _to_workflow(job: dict[str, Any], row: dict[str, Any] | None) -> str:
    if _is_in_row(row, job):
        return ""
    thread_id = job["thread_id"]
    if await pause_gate.waits(thread_id):
        raise _NotYet(_LATER)
    state = await pause_gate.state_of(thread_id)
    messages = state.get("messages") or []
    last = next((i for i in reversed(range(len(messages))) if isinstance(messages[i], HumanMessage)), -1)
    is_of_its_run = state.get("run_id") == job["caller"].get("graph_run_id")
    was_put_in = any(m.id == _message_id(job) for m in messages)
    if not was_put_in and any(_is_said_in(said_by_agent(m), job) for m in messages):
        # What the state has of a run that did not come to its end, nobody was told. The first late result makes an answer
        # of the turn, which then no longer says how its run ended.
        # shortcut: when the next message in a channel starts a run before the finisher has looked, a video of the failed
        # run before it is not sent.
        was_cut_off = (
            row["message_type"] in _CUT_OFF or bool((row.get("metadata") or {}).get("late_results")) if row
            else is_of_its_run and await pause_gate.has_steps_left(thread_id)
        )
        if not was_cut_off:
            return ""
        text = await _text_for(job)
    else:
        text = await _text_for(job)
        if messages and not was_put_in:
            # The history shows the last text after each request: what a later run has said there stays in it.
            await pause_gate.add_answer(thread_id, with_late(last_agent_text(messages[last + 1:]), text), _message_id(job))
    await _to_row(row, job, text)
    return text


async def _row_of_chat(caller: dict[str, Any]) -> dict[str, Any] | None:
    """The turn that the run was for. It is only there in the chat app."""
    if not caller.get("row_id") or not (row := await chat_dal.get_message(caller["row_id"], caller["chat_id"])):
        return None
    row = await chat_turns.settled(row)
    if row["message_type"] == "pending":
        raise _NotYet(_SOON)
    return row


async def _to_row(row: dict[str, Any] | None, job: dict[str, Any], text: str) -> None:
    """The result stands with the question that it is for, as a later turn can be about something else."""
    if row and not await chat_turns.write_late(row, _message_id(job), text):
        raise _NotYet(_SOON)


def _is_among(said: list[dict[str, Any]], job: dict[str, Any], text_of: Callable[[dict[str, Any]], str]) -> bool:
    """Whether these stored messages have the result: from here, or from the run, which was not before the job."""
    begun = datetime.fromisoformat(job["created_at"])
    return any(
        m["id"] == _message_id(job) or datetime.fromisoformat(m["created_at"]) >= begun and _is_said_in(text_of(m), job)
        for m in said
    )


def _message_id(job: dict[str, Any]) -> str:
    return str(uuid.uuid5(uuid.UUID(job["id"]), "result"))
