"""The latest run that each person has started from the dialog of a workflow, which no conversation keeps.

It is kept in Redis for as long as the owner of a run. What came of it is read from its events, and from its
thread once they are gone, or when a reviewer's answer has started another run on it.
"""

import json
from datetime import UTC, datetime
from typing import Any

from app.dal import approval_dal, logger_activity_dal
from app.features.approvals import approval_resume
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import pause_gate
from app.features.workflow.agent_text import last_agent_text
from app.features.workflow.chat_turns import UNKNOWN_END, running_on
from app.features.workflow.reviewer_questions import open_question
from app.features.workflow.run_event_stream import RUN_OWNER_TTL_SECONDS, get_run_status
from app.features.workflow.turn_results import FAILED, STOPPED
from app.utils.logger import get_logger
from app.utils.run_records import ENDS

logger = get_logger(__name__)

LATEST_PREFIX = "latest_run:"  # + the person and the workflow


def _key(user_id: str, workflow_id: str) -> str:
    return f"{LATEST_PREFIX}{user_id}:{workflow_id}"


async def _read(user_id: str, workflow_id: str) -> dict[str, Any] | None:
    return json.loads(await redis_manager.redis.get(_key(user_id, workflow_id)) or "null")


async def note_started(user_id: str, workflow_id: str, run_id: str, thread_id: str, message: str) -> None:
    """Remember a run that is queued. A failure is only logged: the run goes on."""
    await _note(user_id, workflow_id, {
        "run_id": run_id, "thread_id": thread_id, "message": message, "started_at": datetime.now(UTC).isoformat(),
    })


async def note_resumed(user_id: str, workflow_id: str, run_id: str, thread_id: str) -> None:
    """The person has answered the question of their latest run, so another run goes on with it."""
    try:
        latest = await _read(user_id, workflow_id)
    except Exception as exc:
        logger.error("Latest run not read: run=%s error=%s", run_id, type(exc).__name__)
        return
    if latest and latest["thread_id"] == thread_id:
        await _note(user_id, workflow_id, {**latest, "run_id": run_id})


async def _note(user_id: str, workflow_id: str, latest: dict[str, Any]) -> None:
    try:
        await redis_manager.redis.set(_key(user_id, workflow_id), json.dumps(latest), ex=RUN_OWNER_TTL_SECONDS)
    except Exception as exc:
        logger.error("Latest run not kept: run=%s error=%s", latest["run_id"], type(exc).__name__)


async def latest_run(user_id: str, workflow_id: str) -> dict[str, Any] | None:
    """The latest run of this person, with its answer, the question that it waits with, or why there is neither."""
    latest = await _read(user_id, workflow_id)
    if not latest:
        return None
    shown = {**latest, "is_running": False, "is_waiting": False, "open_question": None, "response": None, "error": None}
    thread_id = latest["thread_id"]
    if holder := (await running_on([thread_id])).get(thread_id):
        return {**shown, "run_id": holder, "is_running": True}
    last = ((await get_run_status(latest["run_id"])) or {}).get("last_event") or {}
    if last.get("type") == "done":
        return {**shown, "response": last.get("response") or ""}
    if last.get("type") == "terminated":
        return {**shown, "error": last.get("message") or STOPPED}
    # After an error too: an answer that was refused leaves the question open. Its events end long before it does.
    if question := await open_question(thread_id, ""):
        for approval in await approval_dal.list_on_thread(thread_id):
            run_id = approval_resume.run_id_of(approval)
            if run_id == question.get("resume_run_id") and approval["status"] != "pending":
                return {**shown, "run_id": run_id, "is_running": True}  # its reviewer has answered, and it goes on
        del question["agent_id"]
        return {**shown, "is_waiting": True, "open_question": {**question, "workflow_id": workflow_id}}
    if last.get("type") == "error":
        return {**shown, "error": last.get("message") or last.get("content") or FAILED}
    return {**shown, **await _outcome(latest)}


async def _outcome(latest: dict[str, Any]) -> dict[str, str]:
    """What the thread tells of a run whose events are gone, or that a reviewer's answer has ended."""
    thread_id = latest["thread_id"]
    ends = await logger_activity_dal.list_activities(
        thread_id=thread_id, start_date=latest["started_at"], event_types=list(ENDS), limit=1,
    )
    ended = ends[0]["event_type"] if ends else None
    if ended == "workflow_completed":
        messages = (await pause_gate.state_of(thread_id)).get("messages") or []
        return {"response": last_agent_text(messages, with_questions=True)}
    return {"error": {"workflow_terminated": STOPPED, "workflow_error": FAILED}.get(ended, UNKNOWN_END)}
