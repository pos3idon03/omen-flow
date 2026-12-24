"""One request for a video is one order, whatever happens to the run that made it.

The order is a row of ``video_jobs`` before it is sent. Whoever holds the lease of the row works on it, in a task that
belongs to no run: a stop or a time limit ends only the waiting. When the process ends too, the lease runs out and
``video_finisher`` in the worker goes on. The row is the key of the order, so sending it again never pays twice.
It also brings the result to whoever did not get it from the run.

A run that begins a step again asks for the same row, as its id is made of the run, the agent and the request.
"""

import asyncio
import json
import os
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import AIMessage

from app.dal import chat_dal, local_files, run_origin_dal, storage_dal, video_job_dal
from app.features.llm_vendor.openrouter_media import FRAMES
from app.features.queue.rate_limiter import limit_subject
from app.features.templates import for_media
from app.features.workflow import thread_lock
from app.features.workflow.live_status import tell
from app.features.workflow.run_event_stream import is_deleted
from app.utils.config import get_env_int
from app.utils.errors import (
    NO_VIDEO,
    PERHAPS_PAID,
    VIDEO_FAILED,
    VIDEO_LATE,
    VIDEO_LATER,
    VIDEO_NOT_IN_TEST,
    VIDEO_NOT_STORED,
    VIDEO_REFUSED,
    VIDEO_UNUSABLE,
    FileStorageError,
    VideoNotMadeError,
    VideoNotReadyError,
)
from app.utils.image_upload import VIDEO_FOLDER
from app.utils.llm_compat import openrouter_video as provider
from app.utils.llm_compat.openai_image import image_prompt
from app.utils.llm_compat.openrouter import for_logs, reason, why
from app.utils.logger import get_logger
from app.utils.model_calls import Caller as CallOf
from app.utils.model_calls import calls_of, count_call, current_caller
from app.utils.model_errors import SENTENCES
from app.utils.run_thread import FILES_OF, as_run, current_thread, thread_of_files

logger = get_logger(__name__)

LEASE = timedelta(seconds=90)
RENEW_SECONDS = 25
GRACE = timedelta(seconds=20)  # after a job is over, for its run to tell it
TELL_SECONDS = 30  # below every limit for an agent that does nothing
CHECK_SECONDS, CHECK_LATER_SECONDS = 10, 20  # the second after some minutes
ORDER_WAITS = (5, 10, 20, 30)  # the last again and again
FETCH_WAITS = (5, 30, 120, 600)
ORDER_AGAIN_FOR = timedelta(hours=23)  # the provider knows the key of an order for 24 h: after that it would be a new one
NO_ANSWER_FOR = timedelta(hours=1)  # when an order without any answer is given up
MAKING_FOR = timedelta(hours=24)
COUNTS_FOR = timedelta(hours=2)  # a stuck one is still followed, but keeps nobody from the next
_NOT_NOW = (402, 429)  # they say nothing about an order that may have arrived before
_REFUSALS = 5  # in a row, until the provider is believed that it has no such job
_TESTS = ("node_testing", "simulator")
_SIMULATED = "sim_v2_"  # how the threads of the simulator begin: in a workflow the source is "node"
_FILE_IS_OLD_SECONDS = 3600
FILE_PREFIX = "omen-video-"  # of the files on their way to the storage
_JOB = uuid.UUID("5b0f1a52-3c0b-4f5e-9d3c-0a4a5a0e7a95")

_NOT_SAVED = "The order could not be saved, so nothing was ordered. Please try again."
_TOO_MANY = "{} still being made. Please wait until one of them is ready, and then ask again."
_FOLLOW_UP_REFUSED = f"The AI provider took the order, but does not give the video. {PERHAPS_PAID}"

_for: ContextVar[dict[str, Any]] = ContextVar("video_asked_for", default={})
_tester: ContextVar[str | None] = ContextVar("video_tester", default=None)
_fetching = asyncio.Semaphore(3)  # files of videos on the disk at once
_tasks: set[asyncio.Task] = set()  # the event loop keeps no reference of its own


class Caller(TypedDict, total=False):
    """The column ``caller``: who asked, and where the result goes. What is not known is left out."""

    # as in logger_activity
    source: str
    actor_name: str
    node_name: str
    node_type: str
    workflow_name: str
    run_id: str  # the one that holds the thread
    graph_run_id: str  # the "run_id" in the state of the graph
    config_id: str  # of the LLM config, for its key
    files_of: str  # the thread whose folder gets the file
    chat_id: str  # with ``row_id``: the turn of the chat app
    row_id: str
    agent_id: str
    conversation_id: str  # of a plan, with ``plan_run_id``
    plan_run_id: str
    origin: dict[str, Any]  # the channel, as in ``run_origins``
    sender: str  # with their channel: who counts as the person where a shared bot has no user
    notes: str  # about the artifacts, for the end of the answer
    heard: bool  # the run got to know why there is no video, so it may have said it


class LeaseLostError(Exception):
    """Somebody else works on the job now."""


def now() -> datetime:
    return datetime.now(UTC)


def as_text(at: datetime) -> str:
    return at.isoformat(timespec="microseconds")


def age_of(job: dict[str, Any]) -> timedelta:
    return now() - datetime.fromisoformat(job["created_at"])


@contextmanager
def works_for(state: Mapping[str, Any]) -> Iterator[None]:
    """Around the work of an agent: what its videos have to know, beside the thread, to reach whoever asked."""
    plan = state.get("waits_for") or {}
    token = _for.set({
        "thread_id": state.get("thread_id"), "graph_run_id": state.get("run_id"), "user_id": state.get("requester_user_id"), "agent_id": state.get("agent_id"),
        "conversation_id": plan.get("conversation_id"), "plan_run_id": plan.get("run_id"),
    })
    try:
        yield
    finally:
        _for.reset(token)


@contextmanager
def tested_by(user_id: str | None) -> Iterator[None]:
    """Around the test of an agent or a workflow, whose videos count for this person. The state of a test names nobody, as
    whoever stands there gives the run their files and accounts. Never around a ``yield`` of an async generator."""
    token = _tester.set(user_id)
    try:
        yield
    finally:
        _tester.reset(token)


class OpenRouterVideoModel:
    """In the place of a chat model, as ``OpenRouterImageModel``. ``options`` says what to send next to the prompt, and
    ``with_image`` puts the image of the agent into an order."""

    only_draws = True

    def __init__(
        self, name: str, *, api_key: str | None, api_base: str | None, config_id: str,
        options: Callable[[], Awaitable[dict[str, Any]]],
        with_image: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self.name = name
        self._at = provider.place_of(api_key, api_base)
        self._api_base, self._config_id, self._options = api_base, config_id, options
        self._with_image = with_image

    def bind_tools(self, tools: Any, **_: Any) -> "OpenRouterVideoModel":
        return self

    def bind(self, **_: Any) -> "OpenRouterVideoModel":
        return self

    async def ainvoke(self, messages: list[Any], **_: Any) -> AIMessage:
        """``extract_and_upload_images`` makes the text out of the place of the video."""
        # The database takes neither of what is left out here.
        prompt = image_prompt(messages).encode("utf-8", "ignore").decode().replace("\0", "")
        body = {"model": self.name, "prompt": prompt, **await self._options()}
        job = await _new_job(body, self._at, self._api_base, self._config_id)
        job["request"] = for_media.with_colours(await self._with_image(body) if self._with_image else body)
        if notes := for_media.notes(of_a_video=True):
            job["caller"]["notes"] = notes
        made = await _result_of(job, self._at)  # with the notes of when it was ordered, which can be before this run of the step
        notes = made["caller"].get("notes")
        return AIMessage("", additional_kwargs={"video": made["storage_path"], **({"video_notes": notes} if notes else {})})


# -- for the run -------------------------------------------------------------------------


async def _new_job(body: dict[str, Any], at: provider.Place, api_base: str | None, config_id: str) -> dict[str, Any]:
    """The row to insert. What stands in ``caller`` beside the columns is for ``video_finisher``. The ``body`` has nothing
    of the artifacts yet: when they are read again and are not the same, it is still the same order."""
    from app.features.workflow import chat_turns

    asked, caller = _for.get(), current_caller()
    thread_id = current_thread() or asked.get("thread_id") or caller.thread_id
    try:
        run_id = thread_lock.current(thread_id).run_id
    except RuntimeError:  # a test: nobody can begin this work again
        run_id = asked.get("graph_run_id") or uuid.uuid4().hex
    chat_id = row_id = origin = None
    try:
        chat_id, row_id = await chat_turns.place_of(run_id)
        origin = await run_origin_dal.get_origin(thread_id)
    except Exception as exc:  # the run itself still tells its end
        logger.warning("Where a video belongs was not read: thread=%s error=%s", thread_id, type(exc).__name__)
    about: Caller = {
        "source": caller.source, "actor_name": caller.actor_name, "node_name": caller.node_name,
        "node_type": caller.node_type, "workflow_name": caller.workflow_name,
        "run_id": run_id, "config_id": config_id, "files_of": thread_of_files() or thread_id, "chat_id": chat_id, "row_id": row_id,
        "agent_id": asked.get("agent_id"), "conversation_id": asked.get("conversation_id"), "plan_run_id": asked.get("plan_run_id"),
        "graph_run_id": asked.get("graph_run_id"),
        "origin": origin and {
            key: origin.get(key) for key in ("thread_id", "workflow_id", "channel_id", "channel_type", "event_payload")
        },
        "sender": origin and _sender_of(origin),
    }
    created = now()
    return {
        "id": str(uuid.uuid5(_JOB, json.dumps([run_id, thread_id, caller.node_name, body], sort_keys=True))),
        "thread_id": thread_id, "workflow_id": caller.workflow_id or None, "user_id": asked.get("user_id") or _tester.get() or None,
        "caller": {key: value for key, value in about.items() if value}, "vendor_name": provider.VENDOR, "model_name": body["model"],
        "base_url": api_base, "key_fingerprint": at.fingerprint, "request": body, "status": "ordering",
        "cost_counted": False, "told": False, "created_at": as_text(created), "lease_until": as_text(created + LEASE),
    }


def _sender_of(origin: dict[str, Any]) -> str:
    """Whoever wrote to the bot, in any thread. The key of a sender names the thread too in Slack, and only there."""
    kind = origin["channel_type"]
    sender = limit_subject(kind, origin["event_payload"]) if kind == "slack" else origin["sender_key"]
    return f"{origin['channel_id']}:{sender}"


async def _count_others(new: dict[str, Any]) -> int:
    """How many videos of other runs are being made for the same person. The steps of one run or plan may work at once."""
    mine = new["caller"]
    column, value = next(
        (column, value) for column, value in (
            ("user_id", new["user_id"]), ("caller->>sender", mine.get("sender")), ("thread_id", new["thread_id"]),
        ) if value
    )
    others = await video_job_dal.callers_of_open(column, value, as_text(now() - COUNTS_FOR))
    return sum(not any(mine.get(key) and mine[key] == other.get(key) for key in ("run_id", "plan_run_id")) for other in others)


async def _result_of(new: dict[str, Any], at: provider.Place) -> dict[str, Any]:
    """The job with its stored video. It goes on when the waiting for it ends."""
    try:
        # The DAL does not give way, so that no other request of this process comes in between. One of another can.
        count = await _count_others(new)
        is_full = count >= max(1, get_env_int("VIDEO_OPEN_PER_USER", 3)) and not await video_job_dal.get(new["id"])
        job = None if is_full else await video_job_dal.insert(new)
    except Exception as exc:
        logger.error("A video was not ordered, its row was not stored: %s", type(exc).__name__)
        raise VideoNotMadeError(NO_VIDEO + _NOT_SAVED) from None
    if is_full:
        raise VideoNotMadeError(NO_VIDEO + _TOO_MANY.format(f"{count} videos are" if count > 1 else "A video is"))
    wanted = asyncio.Event()  # as long as somebody waits, or the order may be sent
    wanted.set()
    # No ``await`` between the row and its task: a stop cannot come between them.
    task = in_background(work_on(job, at, wanted) if job else _follow(new["id"], at))
    began, limit = time.monotonic(), max(1, get_env_int("VIDEO_WAIT_SECONDS", 1200))
    try:
        while not task.done() and (left := began + limit - time.monotonic()) > 0:
            tell("making_video", again=True)
            await asyncio.wait({task}, timeout=min(TELL_SECONDS, left))
    except asyncio.CancelledError:
        wanted.clear()
        raise
    if not task.done() or task.cancelled() or task.exception() or not (done := task.result()):
        raise VideoNotReadyError(VIDEO_NOT_IN_TEST if is_of_a_test(new) else VIDEO_LATER)
    if done["status"] != "stored":
        await _note_heard(done)
        raise VideoNotMadeError(done["reason"])
    return done


async def _note_heard(job: dict[str, Any]) -> None:
    """Two failures can have the same words. Without this one, the finisher tells it again."""
    try:
        await video_job_dal.set_caller(job["id"], {**job["caller"], "heard": True})
    except Exception as exc:
        logger.warning("A failure is not noted as heard: job=%s error=%s", job["id"], type(exc).__name__)


def is_of_a_test(job: dict[str, Any]) -> bool:
    """Nobody can look into its conversation afterwards."""
    return job["caller"].get("source") in _TESTS or job["thread_id"].startswith(_SIMULATED)


async def _follow(job_id: str, at: provider.Place) -> dict[str, Any] | None:
    """The same request of this run, which began before: its job when it is over, whoever works on it."""
    while job := await video_job_dal.get(job_id):
        if job["status"] in video_job_dal.OVER:
            return job
        if taken := await take(job_id):
            return await work_on(taken, at)
        await asyncio.sleep(CHECK_SECONDS)
    return None


# -- the work on a job --------------------------------------------------------------------


async def take(job_id: str) -> dict[str, Any] | None:
    """The job when nobody works on it. It is the caller's then, for as long as ``LEASE``."""
    at = now()
    return await video_job_dal.take(job_id, as_text(at), as_text(at + LEASE))


class Lease:
    """The right to change a job. It is renewed with each change.

    A call of the DAL never gives way to another task, so the renewal and a change do not mix.
    """

    def __init__(self, job: dict[str, Any]) -> None:
        self.job_id = job["id"]
        self._until = job["lease_until"]

    async def change(self, keep: timedelta = LEASE, **data: Any) -> dict[str, Any]:
        until = as_text(now() + keep)
        job = await video_job_dal.change(self.job_id, self._until, {**data, "lease_until": until})
        if job is None:
            raise LeaseLostError
        self._until = job["lease_until"]
        return job

    async def renewing(self) -> None:
        """Until it is lost."""
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            try:
                await self.change()
            except LeaseLostError:
                return
            except Exception as exc:
                logger.warning("Lease of a video not renewed: job=%s error=%s", self.job_id, type(exc).__name__)
                if datetime.fromisoformat(self._until) < now() + timedelta(seconds=RENEW_SECONDS):
                    return


async def work_on(
    job: dict[str, Any], at: provider.Place, wanted: asyncio.Event | None = None,
) -> dict[str, Any] | None:
    """Bring a job that the caller holds to its end. None when it was given up, or its conversation is deleted.

    ``wanted`` is given for a new one, of which nothing was sent yet: when it is cleared before that, nothing is ordered.
    """
    lease = Lease(job)
    work, renewing = asyncio.create_task(_to_the_end(job, lease, at, wanted)), asyncio.create_task(lease.renewing())
    try:
        await asyncio.wait({work, renewing}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        raise LeaseLostError
    finally:
        work.cancel()
        renewing.cancel()
        await asyncio.gather(work, renewing, return_exceptions=True)


async def _to_the_end(
    job: dict[str, Any], lease: Lease, at: provider.Place, wanted: asyncio.Event | None,
) -> dict[str, Any] | None:
    if job["status"] == "ordering":
        job = await _order(job, lease, at, wanted)
    if job and job["status"] == "making":
        job = await _made(job, lease, at)
    return job


async def _end(lease: Lease, status: str, text: str) -> dict[str, Any]:
    logger.warning("No video: job=%s status=%s", lease.job_id, status)
    return await lease.change(GRACE, status=status, request=None, reason=text)


async def _order(
    job: dict[str, Any], lease: Lease, at: provider.Place, wanted: asyncio.Event | None,
) -> dict[str, Any] | None:
    sent = wanted is None  # whether an order may have arrived
    if sent and job["key_fingerprint"] != at.fingerprint:  # the provider would take it for a new order
        return await _end(lease, "lost", NO_VIDEO + VIDEO_LATE)
    tries, trouble = 0, ""
    while True:
        if not sent and wanted and not wanted.is_set():
            await video_job_dal.delete(job["id"])
            return None
        if age_of(job) > ORDER_AGAIN_FOR:
            return await _end(lease, "lost", NO_VIDEO + VIDEO_LATE)
        try:
            job_id, address = await provider.order(at, job["id"], job["request"])
            order = {key: value for key, value in job["request"].items() if key != FRAMES}  # nobody needs the image again
            return await lease.change(status="making", provider_job_id=job_id, polling_url=address, request=order)
        except provider.RefusedError as exc:
            seen = str(exc)
            if not (sent and exc.status in _NOT_NOW):
                refusal = reason(exc.status, VIDEO_REFUSED, exc.body)
                logger.warning("A video was refused: job=%s status=%d, %s", job["id"], exc.status, for_logs(refusal))
                return await _end(lease, "failed", f"{NO_VIDEO}{refusal} {PERHAPS_PAID}" if sent else NO_VIDEO + refusal)
        except provider.UnansweredError as exc:
            seen, sent = str(exc), sent or exc.sent
        if seen != trouble:
            logger.warning("An order for a video got no answer: job=%s error=%s", job["id"], seen)
        trouble = seen
        tries += 1
        if not sent and tries >= len(ORDER_WAITS):
            return await _end(lease, "failed", NO_VIDEO + SENTENCES["unreachable"])
        if age_of(job) > NO_ANSWER_FOR:
            return await _end(lease, "lost", NO_VIDEO + VIDEO_LATE)
        await asyncio.sleep(ORDER_WAITS[min(tries, len(ORDER_WAITS)) - 1])


async def _made(job: dict[str, Any], lease: Lease, at: provider.Place) -> dict[str, Any] | None:
    """Wait until the provider is done, record what it has cost, and store the video."""
    refusals, trouble = 0, ""
    while True:
        if age_of(job) > MAKING_FOR:
            return await _end(lease, "lost", NO_VIDEO + VIDEO_LATE)
        await asyncio.sleep(CHECK_SECONDS if age_of(job) < timedelta(minutes=3) else CHECK_LATER_SECONDS)
        try:
            seen = await provider.check(at, job["provider_job_id"], job["polling_url"])
            refusals, trouble = 0, ""
            if seen.state != "making":
                break
        except provider.RefusedError as exc:
            logger.warning("A video cannot be asked about: job=%s status=%d", job["id"], exc.status)
            refusals += 1
            if refusals >= _REFUSALS:
                return await _end(lease, "failed", NO_VIDEO + _FOLLOW_UP_REFUSED)
        except provider.UnansweredError as exc:
            if str(exc) != trouble:  # not each time, while the provider is down
                logger.info("No answer about a video yet: job=%s error=%s", job["id"], exc)
            trouble = str(exc)

    if seen.cost is not None:
        job = await lease.change(cost_usd=seen.cost)
    await _count(job, seen)
    if seen.state == "ended":
        failure = why(seen.error, VIDEO_FAILED)
        logger.warning("A video was not made: job=%s, %s", job["id"], for_logs(failure))
        # Without a word about the cost it is usually free, but nobody knows.
        return await _end(lease, "failed", NO_VIDEO + failure + ("" if seen.cost == 0 else f" {PERHAPS_PAID}"))
    if await is_of_a_deleted_conversation(job):
        await video_job_dal.delete(job["id"])
        return None
    return await _store(job, lease, at)


async def _count(job: dict[str, Any], seen: provider.Progress) -> None:
    """Record the cost in the activity log, once. For a video without a cost its price and its seconds decide."""
    if seen.state != "completed" and not seen.cost or not await video_job_dal.claim_cost(job["id"]):
        return
    seconds = job["request"].get("duration") if seen.state == "completed" else None
    reply = AIMessage(
        "", response_metadata={"token_usage": {"cost": seen.cost}}, additional_kwargs={"seconds": seconds} if seconds else {},
    )
    caller = job["caller"]
    names = {key: caller.get(key) or "" for key in ("source", "actor_name", "node_name", "node_type", "workflow_name")}
    with calls_of(CallOf(**names, thread_id=job["thread_id"], workflow_id=job["workflow_id"])):
        await count_call(reply, f"{job['vendor_name']}/{job['model_name']}", datetime.fromisoformat(job["created_at"]))


async def _store(job: dict[str, Any], lease: Lease, at: provider.Place) -> dict[str, Any]:
    for wait in (*FETCH_WAITS, None):
        try:
            async with _fetching:
                path = await _fetched(job, at)
        except provider.NoVideoError:
            return await _end(lease, "failed", NO_VIDEO + VIDEO_UNUSABLE)
        except (provider.RefusedError, provider.UnansweredError, FileStorageError, OSError) as exc:
            logger.error("A video was not fetched or stored: job=%s error=%s", job["id"], type(exc).__name__)
            if wait is not None:
                await asyncio.sleep(wait)
            continue
        try:
            return await lease.change(GRACE, status="stored", request=None, storage_path=path)
        except LeaseLostError:  # whoever has it now fetches it again
            await storage_dal.delete_file(path)
            raise
    return await _end(lease, "failed", VIDEO_NOT_STORED)


async def _fetched(job: dict[str, Any], at: provider.Place) -> str:
    """Fetch the video over a file on the disk: it is never whole in memory."""
    handle, name = tempfile.mkstemp(prefix=FILE_PREFIX, suffix=".mp4")
    os.close(handle)
    file = Path(name)
    try:
        await provider.fetch(at, job["provider_job_id"], job["polling_url"], file, lambda: local_files.check_room(file.parent))
        config = {"configurable": {"thread_id": job["thread_id"], FILES_OF: job["caller"].get("files_of") or job["thread_id"]}}
        kept = await as_run(config, storage_dal.upload_file(file, "generated_video.mp4", "video/mp4", folder=VIDEO_FOLDER))
        return kept["path"]
    finally:
        file.unlink(missing_ok=True)


def remove_old_files() -> None:
    """Those that a process which was killed left on its way to the storage. A younger one can be of another process."""
    for file in Path(tempfile.gettempdir()).glob(f"{FILE_PREFIX}*"):
        try:
            if time.time() - file.stat().st_mtime > _FILE_IS_OLD_SECONDS:
                file.unlink()
        except OSError as exc:
            logger.warning("An old file of a video was not removed: error=%s", type(exc).__name__)


# -- when a conversation is deleted ---------------------------------------------------------


async def is_of_a_deleted_conversation(job: dict[str, Any]) -> bool:
    """Also when only its turn is gone. Raises when nobody can tell."""
    from app.features.agents.waiting_steps import plan_thread

    caller: Caller = job["caller"]
    plan, row_id = caller.get("conversation_id"), caller.get("row_id")
    if await is_deleted(job["thread_id"]) or plan and await is_deleted(plan_thread(plan)):
        return True
    return bool(row_id) and await chat_dal.get_message(row_id, caller["chat_id"]) is None


async def forget(thread_id: str) -> None:
    """Delete the jobs of a deleted conversation. One that is still being made goes when its cost is known."""
    await video_job_dal.delete_over("thread_id", thread_id)


async def forget_plan(conversation_id: str) -> None:
    """``forget`` for the steps of a plan, each of which has a thread of its own."""
    await video_job_dal.delete_over("caller->>conversation_id", conversation_id)


# -- the tasks of this process ----------------------------------------------------------------


def in_background(work: Any) -> asyncio.Task:
    """Do this in a task that belongs to nobody. Its failure is logged, by its type."""
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_ended)
    return task


def _ended(task: asyncio.Task) -> None:
    _tasks.discard(task)
    if not task.cancelled() and (exc := task.exception()):
        logger.warning("Work on a video ended early, the finisher goes on: error=%s", type(exc).__name__)


async def stop() -> None:
    """End what this process does for videos. The leases run out, and the next worker goes on."""
    tasks = list(_tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
