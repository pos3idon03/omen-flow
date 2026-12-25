"""arq worker: dequeues trigger jobs and executes workflows.

Started via:  python -m arq app.features.queue.worker.WorkerSettings
"""

import asyncio
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any, Coroutine

from arq import Retry, func
from arq.connections import ArqRedis, RedisSettings
from arq.constants import expires_extra_ms, in_progress_key_prefix

from app.utils.actions_begun import sentence_for_channel
from app.utils.errors import (
    NO_QUESTION_WAITING,
    AgentNotLoadedError,
    ApprovalOutOfDateError,
    CodeNotApprovedError,
    ConversationRefusedError,
    RightsNotCheckedError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
    WorkflowBuilderError,
    code_of,
    text_for_people,
)
from app.utils import run_records
from app.utils.logger import get_logger
from app.utils.model_errors import name_for_logs
from app.utils.url_validator import guard_redirects

logger = get_logger(__name__)
guard_redirects()


def _redis_settings() -> RedisSettings:
    from app.features.queue.redis_pool import worker_redis_settings

    return worker_redis_settings()


# ---------------------------------------------------------------------------
# Lifecycle hooks
# ---------------------------------------------------------------------------

async def _free_jobs_of_a_killed_worker(pool: ArqRedis) -> None:
    """Remove the marks of jobs at work. Else they count as that for hours, and arq does not try them again before.

    The threads of their runs are freed too: a run would find its thread busy with itself.

    shortcut: one worker only, as compose starts it. With several, each needs marks of its own.
    """
    from app.features.workflow import thread_lock

    await thread_lock.free_those_of_runs()
    if left := [key async for key in pool.scan_iter(f"{in_progress_key_prefix}*", count=1000)]:
        await pool.delete(*left)
        logger.warning("Jobs of a worker that was killed are tried again: %d", len(left))


async def _load_tools_ahead() -> None:
    """Those of the General Assistant, which most people chat with. A failure is no harm: the first message loads them."""
    from app.dal import agent_dal
    from app.features.agents.general_agent import GENERAL_AGENT_ID
    from app.features.tools import tool_manager

    try:
        agent = await agent_dal.get_agent(GENERAL_AGENT_ID) or {}
        await tool_manager.load_ahead((agent.get("config") or {}).get("skills") or [])
    except Exception as exc:
        logger.warning("The tools of the General Assistant were not loaded ahead: %s", type(exc).__name__)


async def startup(ctx: dict) -> None:
    """Initialise shared resources once when the worker process starts. arq takes the first job only after this."""
    from app.dal.database import db_manager
    from app.features.tracing.tracing_integration import init_tracing
    from app.features.queue.redis_pool import outlive_lost_connections, redis_manager
    from app.features.workflow import pause_gate, video_finisher

    await pause_gate.check_library()
    init_tracing()
    hide_trigger_arguments()
    await db_manager.connect()
    logger.info("Worker startup: database connected")
    await redis_manager.connect()
    logger.info("Worker startup: Redis connected")
    outlive_lost_connections(ctx["redis"])
    await _free_jobs_of_a_killed_worker(ctx["redis"])
    video_finisher.start()
    ctx["loading_ahead"] = asyncio.create_task(_load_tools_ahead())


async def shutdown(ctx: dict) -> None:
    from app.dal.database import db_manager
    from app.features.queue.redis_pool import redis_manager
    from app.features.tools import kept_tools
    from app.features.workflow import video_jobs
    from app.features.workflow.checkpoint_pool import close_checkpoint_pool
    from app.utils.model_calls import finish_lines

    if ahead := ctx.get("loading_ahead"):
        ahead.cancel()
        await asyncio.wait({ahead})
    await kept_tools.stop()
    await video_jobs.stop()
    await close_checkpoint_pool()
    await redis_manager.disconnect()
    await finish_lines()
    await db_manager.disconnect()
    logger.info("Worker shutdown: all connections closed")


# ---------------------------------------------------------------------------
# Task functions
# ---------------------------------------------------------------------------

RESTARTED_MESSAGE = (
    "I was restarted while working on this, so it may not have finished. Please check what was done before you ask again."
)
GENERIC_FAILURE_MESSAGE = "Something went wrong while working on that request. Please check what was done before you ask again."
TOO_LONG_MESSAGE = (
    "That took too long, so I stopped. Please check what was done before you ask again, or ask for something smaller."
)


RECORD_RETRY_SECONDS = 30


class RunTooLongError(WorkflowBuilderError):
    """A run reached our own time limit. The text is for the user."""


async def _within(seconds: float, run: Coroutine[Any, Any, dict[str, Any]]) -> dict[str, Any]:
    """The result of ``run``, or ``RunTooLongError``.

    arq has a limit too, but ends such a job without a word and without a retry.
    """
    limit = asyncio.timeout(seconds)
    try:
        async with limit:
            return await run
    except TimeoutError:
        if limit.expired():
            raise RunTooLongError(TOO_LONG_MESSAGE) from None
        raise


async def _ended_before(exc: Exception, run_id: str) -> dict[str, Any] | None:
    """The result of a run that had told its end, or its question, when our time limit came."""
    from app.features.workflow.run_event_stream import terminal_status

    status = await terminal_status(run_id) if isinstance(exc, RunTooLongError) else None
    return {"status": status} if status else None


async def _tell_sender(
    channel_id: str, channel_type: str, event_payload: dict[str, Any], text: str,
) -> None:
    """Reply to the sender of a trigger job. Never raises (a failure is logged by type)."""
    from app.dal import trigger_channel_dal
    from app.features.channels import channel_replier

    try:
        channel = await trigger_channel_dal.get_channel(channel_id)
        if channel:
            await channel_replier.send_channel_message(channel, channel_type, text, event_payload)
    except Exception as exc:
        logger.error("Trigger notice not sent: channel=%s error=%s", channel_id, type(exc).__name__)


class _HideTriggerArguments(logging.Filter):
    """arq logs a job's arguments, result and error text; for these jobs they hold people's words.

    Covers every job but those that are given only ids (document extraction and memory consolidation).

    Formats in arq/worker.py (``args`` = ``(seconds, ref, ...)``):
      start     '%6.2fs → %s(%s)%s'          (t, ref, arguments, " try=N delayed=Ns")
      finished  '%6.2fs ← %s ● %s'           (t, ref, repr(result))
      failed    '%6.2fs ! %s failed, %s: %s' (t, ref, exception class, exception text)
    The argument count is kept. Only the argument string, the result and the
    exception text are replaced (``try=`` and ``delayed=`` are numbers), and the
    traceback, which repeats the exception text, is dropped. Lines with only
    numbers after the job name ("max retries %d exceeded", "retrying job in
    %0.2fs") carry no content and stay as they are.
    """

    _HIDDEN = "<hidden>"
    _JOBS = (
        ":run_routed_trigger", ":run_scheduled_workflow", ":run_user_workflow", ":run_user_resume", ":run_chat_route",
        ":run_deep_agent_execute", ":run_deep_agent_resume", ":run_evaluation", ":run_deep_agent_plan", ":run_agent_planner",
        ":run_workflow_planner",
        ":run_memory_extraction", ":run_playground_memory_extraction",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        args, fmt = record.args, str(record.msg)
        if not (
            isinstance(args, tuple) and len(args) >= 3
            and isinstance(args[1], str) and args[1].endswith(self._JOBS)
        ):
            return True
        hide = {"→": 2, "←": 2, "failed": 3}
        for marker, index in hide.items():
            if marker in fmt and index < len(args):
                record.args = tuple(self._HIDDEN if i == index else a for i, a in enumerate(args))
                break
        else:
            record.args = (
                *args[:2],
                *(a if isinstance(a, (int, float)) else self._HIDDEN for a in args[2:]),
            )
        record.exc_info = record.exc_text = record.stack_info = None
        return True


def hide_trigger_arguments() -> None:
    """Install the filter on arq's worker logger (once)."""
    arq_logger = logging.getLogger("arq.worker")
    if not any(isinstance(f, _HideTriggerArguments) for f in arq_logger.filters):
        arq_logger.addFilter(_HideTriggerArguments())


async def run_routed_trigger(
    ctx: dict,
    channel_id: str,
    channel_type: str,
    message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None = None,
    expects_pending: bool = False,
) -> dict[str, Any]:
    """Execute a trigger via the routing agent (channel-based flow).

    arq runs a job again (``job_try`` > 1) after a worker shutdown cancelled
    it. By then the question it answered is resolved and the run may have
    started, so a retry runs nothing and only tells the sender. Nobody is told to
    ask again while the run goes on, for example because it waits for a reviewer.
    Nothing the user wrote (message text, error text, the reply) is logged or returned.
    """
    from app.features.workflow import routing_agent, run_origin

    job_id = ctx.get("job_id", "")
    run_origin.this_job.set(job_id)

    async def tell_to_ask_again(text: str) -> None:
        if await run_origin.run_of_job_goes_on(job_id):
            logger.warning("Sender not told to ask again, the run goes on: channel=%s", channel_id)
        else:
            await _tell_sender(channel_id, channel_type, event_payload, text)

    if ctx.get("job_try", 1) > 1:
        logger.warning("Routed trigger retried, not run: channel=%s type=%s", channel_id, channel_type)
        await tell_to_ask_again(RESTARTED_MESSAGE)
        return {"status": "restarted"}

    try:
        async with asyncio.timeout(_RUN_LIMIT) as limit:
            result = await routing_agent.route_incoming_message(
                channel_id, channel_type, message, sender_info, event_payload,
                attachments=attachments, expects_pending=expects_pending,
            )
        logger.info("Routed trigger complete: channel=%s type=%s", channel_id, channel_type)
        if result.get("status") == "error":
            # e.g. a confirmed row without a workflow. (resume_error and
            # timeouts were already told something more specific.)
            await tell_to_ask_again(GENERIC_FAILURE_MESSAGE)
        return {"status": result.get("status"), "matched": result.get("matched")}
    except asyncio.CancelledError:
        raise
    except RightsNotCheckedError as exc:  # before anything was started or answered
        await _tell_sender(channel_id, channel_type, event_payload, exc.message)
        return {"status": "refused"}
    except RunStoppedError as exc:
        if not exc.sender_told:
            await _tell_sender(channel_id, channel_type, event_payload, exc.message)
        return {"status": "terminated"}
    except TimeoutError as exc:
        if not limit.expired():
            logger.error(
                "Routed trigger failed: channel=%s type=%s error=%s",
                channel_id, channel_type, type(exc).__name__,
            )
            await tell_to_ask_again(GENERIC_FAILURE_MESSAGE)
            return {"status": "error", "detail": type(exc).__name__}
        logger.error("Routed trigger timed out: channel=%s type=%s", channel_id, channel_type)
        await tell_to_ask_again(TOO_LONG_MESSAGE)
        return {"status": "timeout"}
    except Exception as exc:
        logger.error(
            "Routed trigger failed: channel=%s type=%s error=%s",
            channel_id, channel_type, name_for_logs(exc),
        )
        await tell_to_ask_again(sentence_for_channel(exc) or GENERIC_FAILURE_MESSAGE)
        return {"status": "error", "detail": type(exc).__name__}


def _scheduled_ids(secret: uuid.UUID) -> tuple[str, str]:
    """The run id and the thread id of a scheduled run. Neither tells the other, or ``secret``."""
    return uuid.uuid5(secret, "run").hex, f"thread_{uuid.uuid5(secret, 'thread').hex}"


async def run_scheduled_workflow(
    ctx: dict,
    workflow_id: str,
    schedule_id: str,
    prompt: str = "Scheduled run",
    created_by: str = "",
) -> dict[str, Any]:
    """Execute a workflow as a scheduled run.

    Retries are as in ``run_user_workflow``. The id of the job stands for one due
    time of the schedule, and every try of it has the same run and conversation.
    It can be queued anew an hour after the job ended, when arq forgets the
    result, so the first try looks for the mark too.
    """
    from app.features.auth import ownership
    from app.features.scheduler import scheduler
    from app.features.workflow import workflow_executor
    from app.features.workflow.run_event_stream import begun_thread, secret_of_job

    run_id, thread_id = _scheduled_ids(uuid.uuid4())  # only to record that Redis could not give the job's own
    try:
        run_id, thread_id = _scheduled_ids(await secret_of_job(ctx["job_id"]))
        begun = await begun_thread(run_id)
    except Exception as exc:
        logger.error("Scheduled run not started, no Redis: schedule=%s error=%s", schedule_id, type(exc).__name__)
        await _record_failed_start(run_id, workflow_id, thread_id)
        return {"status": "error", "detail": type(exc).__name__}
    if begun or ctx.get("job_try", 1) > RUN_TRIES:
        logger.warning("Scheduled run repeated, not run: workflow=%s schedule=%s", workflow_id, schedule_id)
        return {"status": await _record_cut_off(ctx, run_id, workflow_id, thread_id)}

    try:
        if why := await scheduler.why_not_run(workflow_id, created_by):
            logger.warning("Scheduled run not started, schedule not saved for it: workflow=%s schedule=%s", workflow_id, schedule_id)
            await _record_failed_start(run_id, workflow_id, thread_id, why)
            return {"status": "error", "detail": why}
        await ownership.record(thread_id, None)
        result = await _within(_RUN_LIMIT, workflow_executor.execute_workflow(
            workflow_id,
            prompt or "Scheduled run",
            thread_id=thread_id,
            requester_user_id=created_by or None,
            run_id=run_id,
        ))
        logger.info("Scheduled run complete: workflow=%s schedule=%s", workflow_id, schedule_id)
        return result
    except RunStoppedError:
        logger.info("Scheduled run stopped: workflow=%s schedule=%s", workflow_id, schedule_id)
        return {"status": "terminated"}
    except RunTooLongError as exc:
        if ended := await _ended_before(exc, run_id):
            return ended
        logger.error("Scheduled run took too long: workflow=%s schedule=%s", workflow_id, schedule_id)
        await _record_failed_start(run_id, workflow_id, thread_id, str(exc))
        return {"status": "error", "detail": str(exc)}
    except Exception as exc:
        logger.error(
            "Scheduled run failed: workflow=%s schedule=%s error=%s",
            workflow_id, schedule_id, type(exc).__name__,
        )
        why = exc.message if isinstance(exc, CodeNotApprovedError) else GENERIC_FAILURE_MESSAGE
        await _record_failed_start(run_id, workflow_id, thread_id, why)
        return {"status": "error", "detail": text_for_people(exc)}


async def _record_failed_start(
    run_id: str, workflow_id: str, thread_id: str, message: str = GENERIC_FAILURE_MESSAGE,
) -> None:
    """Record a scheduled run that failed, unless the run has recorded its end, as it does once it has begun."""
    from app.dal import logger_activity_dal
    from app.features.workflow import cut_off_runs

    try:
        if not await logger_activity_dal.list_activities(
            thread_id=thread_id, limit=1, event_types=list(run_records.ENDS),
        ):
            await cut_off_runs.record_interrupted_resume(
                run_id, workflow_id, thread_id, message,
            )
    except Exception as exc:
        logger.error("Scheduled run's failure not fully recorded: run=%s error=%s", run_id, type(exc).__name__)


async def _with_last_note(text: str, thread_id: str | None) -> str:
    """``text``, for a run that did not end by itself, with what must be known about its approved action."""
    from app.features.workflow import pause_gate

    try:
        note = await pause_gate.last_note(thread_id) if thread_id else ""
    except Exception as exc:
        logger.error("Last note not read: thread=%s error=%s", thread_id, type(exc).__name__)
        note = ""
    return f"{text} {note}".strip()


async def _text_of(exc: Exception, thread_id: str | None) -> str:
    """What the user reads about a run that failed. Only our own time limit cuts one off at work."""
    text = text_for_people(exc)
    return await _with_last_note(text, thread_id) if isinstance(exc, RunTooLongError) else text


async def _record_cut_off(
    ctx: dict, run_id: str, workflow_id: str, thread_id: str, target_type: str = "workflow",
) -> str:
    """Tell the user that a worker shutdown cut the run off, unless it had told its end before.

    After a crash arq tries again only hours later. What has happened on the
    thread since is not overwritten. When the user has stopped the run
    meanwhile, what it waits for is ended. Raises ``Retry`` when it cannot be
    found out what happened.
    """
    from app.features.workflow import cut_off_runs, stop
    from app.features.workflow.run_event_stream import begun_at, terminal_status, was_stopped

    if await terminal_status(run_id):
        return "already_finished"
    stopped = await was_stopped(run_id)
    try:
        end = await cut_off_runs.end_of_cut_off_run(
            thread_id, await begun_at(run_id) or ctx.get("enqueue_time"), stopped,
        )
    except cut_off_runs.RecordsUnreadableError:
        raise _record_later(ctx) from None
    if end == "workflow_terminated":
        outcome = await stop.stop_run(run_id)
        if outcome in (stop.Outcome.NOT_YET, stop.Outcome.FAILED):
            raise _record_later(ctx)
        if outcome not in (stop.Outcome.NOT_BEGUN, stop.Outcome.UNKNOWN):
            end = None  # recorded, or the thread is another run's now
    if not await terminal_status(run_id):
        await cut_off_runs.record_interrupted_resume(
            run_id, workflow_id, thread_id, await _with_last_note(RESTARTED_MESSAGE, thread_id), target_type,
            event_type=end, stopped=stopped,
        )
    return "terminated" if stopped else "restarted"


def _record_later(ctx: dict) -> Retry:
    """Longer each time, so that the tries left last for more than an hour."""
    logger.warning("End of a cut off run not recorded yet: job=%s", ctx.get("job_id"))
    return Retry(defer=RECORD_RETRY_SECONDS * ctx.get("job_try", 1))


async def run_user_workflow(
    ctx: dict,
    run_id: str,
    workflow_id: str,
    message: str,
    thread_id: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    interrupt_id: str | None = None,
    is_admin: bool = False,
    target_type: str = "workflow",
    may_use_all: bool | None = None,
) -> dict[str, Any]:
    """Execute a user-initiated workflow via the Redis Streams event bus.

    With ``target_type`` "agent" it is the standalone agent with the id ``workflow_id``.

    A retry (``job_try`` > 1, after a worker shutdown) runs only when the graph
    had not begun and the user had not stopped the run. Otherwise, and after
    ``RUN_TRIES``, it tells the user, who can ask again. ``interrupt_id`` and
    ``is_admin`` are as in ``pause_gate.AppAnswer``, and ``may_use_all`` as in
    ``owner_rights.ensure_may_still_run``.
    """
    from app.features.workflow import chat_turns, deleted_conversations

    async with chat_turns.remembered(run_id):
        result = await _run_user_workflow(
            ctx, run_id, workflow_id, message, thread_id, attachments, user_id, interrupt_id, is_admin, target_type, may_use_all,
        )
    await deleted_conversations.finish(thread_id)
    return result


async def _run_user_workflow(
    ctx: dict,
    run_id: str,
    workflow_id: str,
    message: str,
    thread_id: str | None,
    attachments: list[dict[str, Any]] | None,
    user_id: str | None,
    interrupt_id: str | None,
    is_admin: bool,
    target_type: str,
    may_use_all: bool | None,
) -> dict[str, Any]:
    from app.features.auth import owner_rights
    from app.features.workflow import agent_tester, deleted_conversations, pause_gate, workflow_executor
    from app.features.workflow.run_event_stream import begun_thread, terminal_status

    run = (
        partial(agent_tester.run_agent_to_stream, agent_id=workflow_id) if target_type == "agent"
        else partial(workflow_executor.execute_workflow_to_stream, workflow_id=workflow_id)
    )
    job_try = ctx.get("job_try", 1)
    if job_try > 1:
        begun = await begun_thread(run_id)
        if begun or job_try > RUN_TRIES or await terminal_status(run_id):
            logger.warning("User workflow retried, not run: run=%s thread=%s", run_id, begun)
            return {"status": await _record_cut_off(ctx, run_id, workflow_id, begun or thread_id or "", target_type)}

    try:
        await deleted_conversations.stop_if_deleted(run_id, thread_id)
        now = await owner_rights.ensure_may_still_run(user_id, target_type, workflow_id, may_use_all)
        result = await _within(_RUN_LIMIT, run(
            run_id=run_id,
            message=message,
            thread_id=thread_id,
            attachments=attachments,
            requester_user_id=user_id,
            app=pause_gate.AppAnswer(interrupt_id, now.can_manage_roles() if now else is_admin),
        ))
        logger.info("User workflow complete: run=%s %s=%s", run_id, target_type, workflow_id)
        return result
    except Exception as exc:
        if ended := await _ended_before(exc, run_id):
            return ended
        logger.error("User workflow failed: run=%s %s=%s error=%s", run_id, target_type, workflow_id, type(exc).__name__)
        from app.features.workflow.run_publisher import publish_event

        said = await _text_of(exc, thread_id)
        await publish_event(run_id, {"type": "error", "message": said, **code_of(exc)})
        return {"status": "error", "detail": said}


async def run_chat_route(
    ctx: dict,
    run_id: str,
    workflow_id: None,
    message: str,
    thread_id: str,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    *,
    route: dict[str, Any],
    target_type: str = "workflow",
    **more: Any,
) -> dict[str, Any]:
    """Find the workflow that a chat message is for and propose it, or run it at once (``route``) as this same run.

    A retry looks again, unless the workflow was chosen: then it is one of ``run_user_workflow``.
    """
    from app.features.workflow import chat_route, chat_turns, deleted_conversations
    from app.features.workflow.run_event_stream import begun_thread, terminal_status
    from app.features.workflow.run_publisher import publish_event

    job_try = ctx.get("job_try", 1)
    async with chat_turns.remembered(run_id):
        try:
            chosen = await chat_route.chosen_before(run_id, **route) if job_try > 1 else None
            if not chosen and job_try > 1 and await terminal_status(run_id):
                return {"status": "already_finished"}
            if not chosen and (job_try > RUN_TRIES or (job_try > 1 and await begun_thread(run_id))):
                await publish_event(run_id, {"type": "error", "message": RESTARTED_MESSAGE})
                return {"status": "restarted"}
            if not chosen:
                await deleted_conversations.stop_if_deleted(run_id, thread_id)
                result = await _within(_RUN_LIMIT, chat_route.find(run_id, thread_id, message, attachments, **route))
                if not (chosen := result.get("workflow_id")):
                    return result
        except Exception as exc:
            logger.error("Workflow for a message not found out: run=%s error=%s", run_id, name_for_logs(exc))
            said = text_for_people(exc)
            await publish_event(run_id, {"type": "error", "message": said, **code_of(exc)})
            return {"status": "error", "detail": said}
    return await run_user_workflow(ctx, run_id, chosen, message, thread_id, attachments, user_id, **more)


async def run_evaluation(
    ctx: dict,
    eval_id: str,
    trace_id: str | None,
    thread_id: str,
    workflow_id: str,
    path_taken: list[str],
    user_message: str = "",
    final_response: str = "",
    workflow_name: str = "",
    phoenix_project: str = "",
    node_outputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the LLM-as-Judge evaluation for a completed workflow."""
    from app.features.evaluation import evaluation_manager

    try:
        result = await evaluation_manager.run_evaluation_inline(
            eval_id, trace_id, thread_id, workflow_id, path_taken,
            user_message=user_message,
            final_response=final_response,
            workflow_name=workflow_name,
            phoenix_project=phoenix_project,
            node_outputs=node_outputs,
        )
        logger.info("Evaluation complete: eval_id=%s thread=%s", eval_id, thread_id)
        return result
    except Exception as exc:
        logger.error("Evaluation failed: eval_id=%s error=%s", eval_id, type(exc).__name__)
        return {"status": "error", "detail": text_for_people(exc)}


# An approved resume waits for the thread or the database by trying again. It may
# do so for as long as another run can last.
RESUME_RETRY_SECONDS = 15


def _resume_later(approval_id: str, exc: Exception) -> Retry:
    logger.info("Approval resume waits: approval=%s reason=%s", approval_id, type(exc).__name__)
    return Retry(defer=RESUME_RETRY_SECONDS)


async def _answer_out_of_date(
    run_id: str, approval_id: str | None, message: str,
) -> dict[str, Any]:
    """Tell everyone who thinks the answer counted. Only a repeated job says nothing."""
    from app.features.approvals import approval_resume
    from app.features.channels.slack_approval import send_out_of_date_notice
    from app.features.workflow.run_publisher import publish_event

    approval = None
    if approval_id:
        try:
            approval = await approval_resume.mark_out_of_date(approval_id, message)
        except Exception as exc:
            logger.error("Approval not closed: approval=%s error=%s", approval_id, type(exc).__name__)
            approval = {}
        if approval is None:
            logger.info("Approval was already passed on: approval=%s", approval_id)
            return {"status": "already_resumed"}
    logger.warning("Answer out of date, nothing resumed: run=%s approval=%s", run_id, approval_id)
    await publish_event(run_id, {"type": "error", "message": message, "code": NO_QUESTION_WAITING})
    if approval and (approval.get("metadata") or {}).get("resolved_via") == "slack":
        await send_out_of_date_notice(approval, message)
    return {"status": "out_of_date"}


async def after_answer(
    agent_id: str, thread_id: str, run_id: str, approval_id: str, ended: dict[str, Any],
) -> None:
    """``waiting_steps.after_answer``. Raises ``Retry`` when it fails: the retry runs no agent, only this."""
    from app.features.agents import waiting_steps

    try:
        await waiting_steps.after_answer(agent_id, thread_id, run_id, approval_id, ended)
    except Exception as exc:
        logger.error("Plan not told about its step, trying again: run=%s error=%s", run_id, type(exc).__name__)
        raise Retry(defer=RESUME_RETRY_SECONDS) from None


async def run_user_resume(
    ctx: dict,
    run_id: str,
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
    approval_id: str | None = None,
    interrupt_id: str | None = None,
    target_type: str = "workflow",
    is_admin: bool = False,
    may_use_all: bool | None = None,
) -> dict[str, Any]:
    """Resume an interrupted workflow via the Redis Streams event bus.

    With ``target_type`` "agent" it is the standalone agent with the id
    ``workflow_id``. A plan that waits for that agent goes on in a job of its
    own after an approval.

    ``approval_id`` and ``interrupt_id`` name the approval this answers and the
    only pause it may answer. Without an approval the answer was typed, and
    ``interrupt_id`` and ``is_admin`` are as in ``pause_gate.AppAnswer``, and
    ``may_use_all`` as in ``owner_rights.ensure_may_still_run``.

    A retry (``job_try`` > 1, after a worker shutdown) resumes nothing, because
    the first try may already have acted on the answer, unless the approval shows
    that it never began and the user had not stopped it. A resume for an approval
    that cannot begin yet raises ``Retry``: the answer is not lost.

    A workflow that was started in a channel tells the outcome of an approval there.
    """
    from app.features.workflow import chat_turns, deleted_conversations, run_origin

    async with chat_turns.remembered(run_id):
        result = await _run_user_resume(
            ctx, run_id, workflow_id, thread_id, human_input, attachments, user_id,
            approval_id, interrupt_id, target_type, is_admin, may_use_all,
        )
    await deleted_conversations.finish(thread_id)
    if target_type == "agent" and approval_id:
        await after_answer(workflow_id, thread_id, run_id, approval_id, result)
    elif approval_id:  # what a typed answer leads to stays in the app
        await run_origin.deliver_resumed_result(
            thread_id=thread_id, human_input=human_input, result=result, approval_id=approval_id,
        )
    return result


async def _run_user_resume(
    ctx: dict,
    run_id: str,
    workflow_id: str,
    thread_id: str,
    human_input: str,
    attachments: list[dict[str, Any]] | None,
    user_id: str | None,
    approval_id: str | None,
    interrupt_id: str | None,
    target_type: str,
    is_admin: bool,
    may_use_all: bool | None,
) -> dict[str, Any]:
    from app.features.approvals import approval_resume
    from app.features.auth import owner_rights
    from app.features.workflow import agent_tester, deleted_conversations, reviewer_questions, workflow_executor
    from app.features.workflow.run_event_stream import terminal_status, was_stopped

    resume = (
        partial(agent_tester.resume_agent_to_stream, agent_id=workflow_id) if target_type == "agent"
        else partial(workflow_executor.resume_workflow_to_stream, workflow_id=workflow_id)
    )
    try:
        if approval_id and not await was_stopped(run_id):  # a stopped run says so itself, below
            await approval_resume.ensure_not_closed(approval_id)
        run_again = ctx.get("job_try", 1) == 1 or bool(
            approval_id
            and await approval_resume.may_still_start(approval_id)
            and not await terminal_status(run_id)
        )
    except approval_resume.ProgressUnknownError as exc:
        raise _resume_later(approval_id, exc) from None
    except ApprovalOutOfDateError as exc:
        return await _answer_out_of_date(run_id, approval_id, exc.message)
    if not run_again:
        logger.warning("User resume retried, not run: run=%s thread=%s", run_id, thread_id)
        status = await _record_cut_off(ctx, run_id, workflow_id, thread_id, target_type)
        if approval_id:
            await approval_resume.give_up_unstarted(approval_id)
            await reviewer_questions.ask_reviewer_again(approval_id)
        return {"status": status}

    try:
        if not approval_id:
            await deleted_conversations.stop_if_deleted(run_id, thread_id)
            if now := await owner_rights.ensure_may_still_run(user_id, target_type, workflow_id, may_use_all):
                is_admin = now.can_manage_roles()
        result = await _within(_RUN_LIMIT, resume(
            run_id=run_id,
            thread_id=thread_id,
            human_input=human_input,
            attachments=attachments,
            requester_user_id=user_id,
            approval_id=approval_id,
            interrupt_id=interrupt_id,
            is_admin=is_admin,
        ))
        if approval_id and result.get("status") == "terminated":
            await approval_resume.give_up_unstarted(approval_id)
        if approval_id and result.get("status") in ("error", "terminated"):
            await reviewer_questions.ask_reviewer_again(approval_id)
        logger.info("User resume complete: run=%s %s=%s thread=%s", run_id, target_type, workflow_id, thread_id)
        return result
    except ApprovalOutOfDateError as exc:
        return await _answer_out_of_date(run_id, approval_id, exc.message)
    except Exception as exc:
        if approval_id and isinstance(
            exc, (ThreadBusyError, RunLockUnavailableError, approval_resume.ProgressUnknownError),
        ):
            raise _resume_later(approval_id, exc) from None
        if approval_id:
            await reviewer_questions.ask_reviewer_again(
                approval_id,
                why_not_run=exc.message if isinstance(exc, (AgentNotLoadedError, CodeNotApprovedError)) else "",
            )
        if ended := await _ended_before(exc, run_id):
            return ended
        logger.error(
            "User resume failed: run=%s thread=%s error=%s", run_id, thread_id, type(exc).__name__,
        )
        from app.features.workflow.run_publisher import publish_event

        said = await _text_of(exc, thread_id)
        await publish_event(run_id, {"type": "error", "message": said, **code_of(exc)})
        refused = {"refused": True} if isinstance(exc, ConversationRefusedError) else {}  # nothing has changed
        return {"status": "error", "detail": said, **refused}


async def run_rag_extraction(ctx: dict, store_id: str) -> dict[str, Any]:
    """RAG document extraction with progress streaming to Redis."""
    from app.features.queue.tasks.rag_extraction_task import (
        run_rag_extraction as _run,
    )

    return await _run(ctx, store_id)


async def run_memory_extraction(
    ctx: dict,
    workflow_id: str,
    thread_id: str,
    node_outputs: list[dict[str, Any]],
    user_message: str = "",
    tool_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Extract and store long-term memories from a completed workflow run."""
    from app.features.workflow.memory_extractor import extract_and_store_memories
    from app.features.workflow.pdf_policy import guard_of_workflow

    try:
        messages_raw: list[dict[str, Any]] = []
        actions: list[str] = []

        if user_message:
            messages_raw.append({"role": "human", "content": user_message})

        for output in node_outputs:
            node_name = output.get("node", "")
            if node_name:
                actions.append(f"node:{node_name}")
            if "response" in output:
                messages_raw.append({
                    "role": "ai",
                    "content": output["response"],
                    "node": node_name,
                })

        stored = await extract_and_store_memories(
            workflow_id=workflow_id,
            org_id="default",
            thread_id=thread_id,
            messages=messages_raw,
            actions=actions,
            plan=[],
            agent_feedback={},
            tool_map=tool_map or {},
            pii_guard_config=await guard_of_workflow(workflow_id),
        )
        logger.info("Memory extraction complete: workflow=%s stored=%d", workflow_id, stored)
        return {"status": "completed", "memories_stored": stored}
    except Exception as exc:
        logger.error("Memory extraction failed: workflow=%s error=%s", workflow_id, type(exc).__name__)
        return {"status": "error", "detail": text_for_people(exc)}


async def run_playground_memory_extraction(
    ctx: dict,
    tool_id: str,
    thread_id: str,
    serialized_messages: list[dict[str, Any]],
    tool_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Extract and store tool memories from a playground session.

    Unlike workflow memory extraction, playground sessions have no workflow_id.
    The extractor will produce only tool-scoped memories.
    """
    from app.features.workflow.memory_extractor import extract_and_store_memories

    try:
        actions = []
        for msg in serialized_messages:
            if msg.get("role") == "tool":
                name = msg.get("name", "")
                content = str(msg.get("content", ""))[:100]
                is_error = "error" in content.lower() or "failed" in content.lower()
                actions.append(f"tool:{name}({'FAILED' if is_error else 'ok'})")

        stored = await extract_and_store_memories(
            workflow_id="",
            org_id="default",
            thread_id=thread_id,
            messages=serialized_messages,
            actions=actions,
            plan=[],
            agent_feedback={},
            tool_map=tool_map or {},
        )
        logger.info(
            "Playground memory extraction complete: tool=%s stored=%d",
            tool_id, stored,
        )
        return {"status": "completed", "memories_stored": stored}
    except Exception as exc:
        logger.error(
            "Playground memory extraction failed: tool=%s error=%s",
            tool_id, type(exc).__name__,
        )
        return {"status": "error", "detail": text_for_people(exc)}


async def run_memory_consolidation(
    ctx: dict,
    workflow_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Consolidate accumulated memories for a workflow."""
    from app.features.queue.tasks.memory_consolidation_task import (
        consolidate_memories,
    )

    try:
        result = await consolidate_memories(workflow_id, org_id)
        logger.info("Memory consolidation complete: workflow=%s result=%s", workflow_id, result)
        return result
    except Exception as exc:
        logger.error("Memory consolidation failed: workflow=%s error=%s", workflow_id, type(exc).__name__)
        return {"status": "error", "detail": text_for_people(exc)}


async def run_tool_memory_consolidation(
    ctx: dict,
    tool_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Consolidate accumulated memories for a specific tool."""
    from app.features.queue.tasks.memory_consolidation_task import (
        consolidate_tool_memories,
    )

    try:
        result = await consolidate_tool_memories(tool_id, org_id)
        logger.info("Tool memory consolidation complete: tool=%s result=%s", tool_id, result)
        return result
    except Exception as exc:
        logger.error("Tool memory consolidation failed: tool=%s error=%s", tool_id, type(exc).__name__)
        return {"status": "error", "detail": text_for_people(exc)}


async def _plan_status(run_id: str, answered_step: int | None) -> str | None:
    """``terminal_status`` for the job that goes on with a plan after ``answered_step``, or that began it.

    That job ended too when a later step waited for a reviewer: another one has
    the plan since. That ``answered_step`` waited says nothing about it.
    """
    from app.features.workflow.run_event_stream import steps_that_waited, terminal_status

    if any(answered_step is None or step > answered_step for step in await steps_that_waited(run_id)):
        return await terminal_status(run_id) or "waiting"
    status = await terminal_status(run_id)
    return None if status == "waiting" else status


def _plan_job_id(run_id: str, answered_step: int | None) -> str:
    """Under which a job of a plan stores that it began: the run's first one, or the one after this answer."""
    return run_id if answered_step is None else f"{run_id}:step-{answered_step}"


async def _end_if_stopped(run_id: str, status: str) -> str:
    """The ``status`` of a plan's run whose job was cut off, maybe just after the plan had begun to wait.

    The job looks at the flag only after that, so a stop from before would be lost.
    """
    from app.features.workflow import stop
    from app.features.workflow.run_event_stream import terminal_status, was_stopped

    if status in ("waiting", "paused") and await was_stopped(run_id):
        await stop.stop_plan(run_id)
        return await terminal_status(run_id) or status
    return status


async def _later_job_began(run_id: str, plan: dict[str, Any], answered_step: int | None) -> bool:
    """Whether a job that goes on with the same run after a later step has begun. It tells the end."""
    from app.features.workflow.run_event_stream import begun_thread

    for step in plan.get("steps", []):
        number = step.get("step_number", 0)
        if (answered_step is None or number > answered_step) and await begun_thread(_plan_job_id(run_id, number)):
            return True
    return False


async def _record_plan_cut_off(
    ctx: dict, run_id: str, plan: dict[str, Any], conversation_id: str, user_id: str, origin: str | None,
    answered_step: int | None = None,
) -> dict[str, Any]:
    """``_record_cut_off`` for a plan, which a newer job may have taken on, or ended, since.

    When its conversation has a newer plan, only this run and its questions are ended.
    """
    from app.features.agents import deep_agent_orchestrator, waiting_steps
    from app.features.workflow import cut_off_runs
    from app.features.workflow.run_event_stream import begun_at, was_stopped

    if status := await _plan_status(run_id, answered_step):
        ended = await _end_if_stopped(run_id, status)
        return {"status": "already_finished" if ended == status else ended}
    if await _later_job_began(run_id, plan, answered_step):
        return {"status": "already_finished"}
    stopped = await was_stopped(run_id)
    since = await begun_at(_plan_job_id(run_id, answered_step))
    try:
        went_on = bool(since) and await cut_off_runs.went_on(waiting_steps.plan_thread(conversation_id), since)
    except cut_off_runs.RecordsUnreadableError:
        raise _record_later(ctx) from None
    if went_on:
        if await waiting_steps.ended_long_ago(run_id):
            return {"status": "already_finished"}
        await deep_agent_orchestrator.end_run(run_id, None if stopped else RESTARTED_MESSAGE)
    elif stopped:
        await deep_agent_orchestrator.record_stopped_execution(run_id, conversation_id, user_id, origin)
    else:
        await deep_agent_orchestrator.record_interrupted_resume(
            run_id, conversation_id, user_id, origin, RESTARTED_MESSAGE,
        )
    return {"status": "terminated" if stopped else "restarted"}


async def run_deep_agent_execute(
    ctx: dict,
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str = "",
    origin: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a deep-agent plan via the Redis Streams event bus.

    Like ``run_user_workflow``, a retry after a worker shutdown runs only when
    no step had begun, and not after ``RUN_TRIES``. For ``rights`` see ``ensure_may_begin``.
    """
    from app.features.agents.deep_agent_orchestrator import (
        ensure_may_begin,
        execute_plan_to_stream,
        record_interrupted_resume,
        record_not_run,
    )
    from app.features.workflow.run_event_stream import begun_thread, get_run_status

    job_try = ctx.get("job_try", 1)
    if job_try > RUN_TRIES or (
        job_try > 1 and (await begun_thread(run_id) or await get_run_status(run_id))
    ):
        logger.warning("Deep agent execute retried, not run: run=%s conversation=%s", run_id, conversation_id)
        return await _record_plan_cut_off(ctx, run_id, plan, conversation_id, user_id, origin)

    try:
        await ensure_may_begin(run_id, plan, conversation_id, 1, rights)
        result = await _within(_DEEP_AGENT_LIMIT, execute_plan_to_stream(
            run_id=run_id,
            plan=plan,
            conversation_id=conversation_id,
            user_id=user_id,
            original_intent=original_intent,
            origin=origin,
            **({"rights": rights} if rights else {}),
        ))
        logger.info("Deep agent execute complete: run=%s conversation=%s", run_id, conversation_id)
        return result
    except RunTooLongError as exc:
        if ended := await _ended_before(exc, run_id):
            return {"status": await _end_if_stopped(run_id, ended["status"])}
        logger.error("Deep agent execute took too long: run=%s", run_id)
        await record_interrupted_resume(run_id, conversation_id, user_id, origin, str(exc))
        return {"status": "error", "detail": str(exc)}
    except Exception as exc:
        logger.error("Deep agent execute failed: run=%s error=%s", run_id, name_for_logs(exc))
        await record_not_run(run_id, conversation_id, user_id, origin, exc, has_begun=False)
        return {"status": "error", "detail": text_for_people(exc)}


async def run_deep_agent_resume(
    ctx: dict,
    run_id: str,
    plan: dict[str, Any],
    conversation_id: str,
    user_id: str,
    original_intent: str,
    resume_from_step: int,
    user_answer: str,
    prior_context: str = "",
    origin: str | None = None,
    step_response: str | None = None,
    completed_before: int = 0,
    step_error: str | None = None,
    rights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resume a paused deep-agent plan via the Redis Streams event bus.

    Retries and ``rights`` are as in ``run_deep_agent_execute``. After a reviewer's answer
    (``step_response``) the plan goes on as the same run, which has begun long
    ago, so this job has a mark of its own: a step is answered once.
    """
    from app.features.agents.deep_agent_orchestrator import (
        ensure_may_begin,
        record_interrupted_resume,
        record_not_run,
        resume_execute_to_stream,
    )
    from app.features.workflow.run_event_stream import begun_thread

    answered_step = None if step_response is None else resume_from_step
    begun_id = _plan_job_id(run_id, answered_step)
    job_try = ctx.get("job_try", 1)
    if job_try > RUN_TRIES or (
        job_try > 1 and (await begun_thread(begun_id) or await _plan_status(run_id, answered_step))
    ):
        logger.warning(
            "Deep agent resume retried, not run: run=%s conversation=%s", run_id, conversation_id,
        )
        return await _record_plan_cut_off(ctx, run_id, plan, conversation_id, user_id, origin, answered_step)

    try:
        first = resume_from_step if step_response is None else resume_from_step + 1
        await ensure_may_begin(run_id, plan, conversation_id, first, rights)
        result = await _within(_DEEP_AGENT_LIMIT, resume_execute_to_stream(
            run_id=run_id,
            plan=plan,
            conversation_id=conversation_id,
            user_id=user_id,
            original_intent=original_intent,
            resume_from_step=resume_from_step,
            user_answer=user_answer,
            prior_context=prior_context,
            origin=origin,
            **({} if step_response is None else {
                "step_response": step_response, "completed_before": completed_before, "begun_id": begun_id,
                **({"step_error": step_error} if step_error else {}),
            }),
            **({"rights": rights} if rights else {}),
        ))
        logger.info("Deep agent resume complete: run=%s conversation=%s", run_id, conversation_id)
        return result
    except RunTooLongError as exc:
        if status := await _plan_status(run_id, answered_step):
            return {"status": await _end_if_stopped(run_id, status)}
        logger.error("Deep agent resume took too long: run=%s", run_id)
        await record_interrupted_resume(run_id, conversation_id, user_id, origin, str(exc))
        return {"status": "error", "detail": str(exc)}
    except Exception as exc:
        logger.error("Deep agent resume failed: run=%s error=%s", run_id, name_for_logs(exc))
        await record_not_run(run_id, conversation_id, user_id, origin, exc, has_begun=step_response is not None)
        return {"status": "error", "detail": text_for_people(exc)}


async def _make(
    ctx: dict, run_id: str, make: Callable[[], Coroutine[Any, Any, str]], save: Callable[[dict[str, Any]], Awaitable[bool]],
) -> dict[str, Any]:
    """Run a planning once. One that had begun is not repeated after a worker shutdown: its end says so.

    ``save`` is as in ``planning_runs``.
    """
    from app.features.agents import planning_runs
    from app.features.workflow.run_event_stream import get_run_status

    job_try = ctx.get("job_try", 1)
    if job_try > RUN_TRIES or (job_try > 1 and await get_run_status(run_id)):
        logger.warning("Planning retried, not run: run=%s", run_id)
        await planning_runs.end(run_id, save, {"type": "error", "content": planning_runs.RESTARTED})
        return {"status": "restarted"}
    try:
        return {"status": await _within(_DEEP_AGENT_LIMIT, make())}
    except Exception as exc:
        logger.error("Planning failed: run=%s error=%s", run_id, name_for_logs(exc))
        await planning_runs.end(run_id, save, {"type": "error", "content": text_for_people(exc), **code_of(exc)})
        return {"status": "error", "detail": type(exc).__name__}


async def run_deep_agent_plan(
    ctx: dict, run_id: str, conversation_id: str, owner: str, user_id: str, has_full_agent_access: bool,
    agent_ids: list[str] | None = None, origin: str | None = None,
) -> dict[str, Any]:
    """Make the plan that the newest message of a conversation asks for (``plan_to_stream``)."""
    from app.features.agents import deep_agent_orchestrator, plan_conversation

    return await _make(
        ctx, run_id,
        partial(
            deep_agent_orchestrator.plan_to_stream,
            run_id, conversation_id, owner, user_id, has_full_agent_access, agent_ids, origin,
        ),
        partial(plan_conversation.save_result, run_id, conversation_id, origin),
    )


async def run_agent_planner(
    ctx: dict, run_id: str, conversation_id: str, include_tool_recommendations: bool = True,
) -> dict[str, Any]:
    """Make what a conversation with the agent planner waits for (``planner_to_stream``)."""
    from app.features.agents import agent_planner_manager, agent_planner_turns

    return await _make(
        ctx, run_id,
        partial(
            agent_planner_manager.planner_to_stream,
            run_id, conversation_id, include_tool_recommendations,
        ),
        partial(agent_planner_turns.save_result, run_id, conversation_id),
    )


async def run_workflow_planner(ctx: dict, run_id: str, conversation_id: str) -> dict[str, Any]:
    """Answer the newest message of a conversation with the workflow planner (``planner_to_stream``)."""
    from app.features.workflow_planner import planner, turns

    return await _make(
        ctx, run_id, partial(planner.planner_to_stream, run_id, conversation_id), partial(turns.save_end, run_id, conversation_id),
    )


_WORKFLOW_TIMEOUT = int(os.environ.get("WORKFLOW_JOB_TIMEOUT", "14400"))  # 4 hours default
# Our own limit for a run, just below arq's timeout for the job, so people are
# told instead of the job being killed silently.
def trigger_run_limit(job_timeout: int) -> float:
    """30 s below arq's timeout, but always positive and never above it."""
    return max(job_timeout - 30, job_timeout / 2, 1) if job_timeout > 1 else 1


_RUN_LIMIT = trigger_run_limit(_WORKFLOW_TIMEOUT)
_RAG_TIMEOUT = int(os.environ.get("RAG_JOB_TIMEOUT", "14400"))  # 4 hours default
# 2 h. A step ends when its agent does nothing; this ends a plan that never does.
_DEEP_AGENT_TIMEOUT = int(os.environ.get("DEEP_AGENT_JOB_TIMEOUT", "7200"))
_DEEP_AGENT_LIMIT = trigger_run_limit(_DEEP_AGENT_TIMEOUT)


def run_tries(longest_timeout: int) -> int:
    """How often a run that had not begun may start, so that the try after it still happens.

    arq drops a job a day after it was queued. After a crash it starts the job
    again only when the in-progress key is gone, which takes the longest timeout
    of all jobs and 10 s. With 4 hours, 5 tries put the one that records the end
    at 5 * 14410 s = 20 h; 6 would put it just past 24 h. An hour is kept for
    waiting in the queue, and 5 is also enough for shorter timeouts.
    """
    return min(5, max(1, (expires_extra_ms // 1000 - 3600) // (longest_timeout + 10)))


# The tries after RUN_TRIES only tell the user. arq allows several of them, so that a
# shutdown during one does not leave the run without an end.
RUN_TRIES = run_tries(max(_WORKFLOW_TIMEOUT, _RAG_TIMEOUT, _DEEP_AGENT_TIMEOUT))
_ALL_TRIES = RUN_TRIES + 10


# ---------------------------------------------------------------------------
# Worker settings (referenced by arq CLI)
# ---------------------------------------------------------------------------

class WorkerSettings:
    functions = [
        func(run_routed_trigger, timeout=_WORKFLOW_TIMEOUT),
        func(run_scheduled_workflow, timeout=_WORKFLOW_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_user_workflow, timeout=_WORKFLOW_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_chat_route, timeout=_WORKFLOW_TIMEOUT, max_tries=_ALL_TRIES),
        # A resume for an approval also uses its tries to wait (_resume_later).
        func(
            run_user_resume, timeout=_WORKFLOW_TIMEOUT,
            max_tries=_WORKFLOW_TIMEOUT // RESUME_RETRY_SECONDS + 20,
        ),
        func(run_evaluation, timeout=_WORKFLOW_TIMEOUT),
        func(run_rag_extraction, timeout=_RAG_TIMEOUT),
        run_memory_extraction,
        run_playground_memory_extraction,
        run_memory_consolidation,
        run_tool_memory_consolidation,
        func(run_deep_agent_plan, timeout=_DEEP_AGENT_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_agent_planner, timeout=_DEEP_AGENT_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_workflow_planner, timeout=_DEEP_AGENT_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_deep_agent_execute, timeout=_DEEP_AGENT_TIMEOUT, max_tries=_ALL_TRIES),
        func(run_deep_agent_resume, timeout=_DEEP_AGENT_TIMEOUT, max_tries=_ALL_TRIES),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _redis_settings()
    poll_delay = 0.1  # how long a job waits to be seen. A look costs one command, and four for each job at work
    max_jobs = int(os.environ.get("QUEUE_MAX_CONCURRENT", "10"))
    job_timeout = 600
    max_tries = 2
    health_check_interval = 30
