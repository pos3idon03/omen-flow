"""Plan steps that wait for a reviewer.

A step is a run of a standalone agent on a thread of its own. When that agent
asks a reviewer, the plan's job ends and the approval is an ordinary one for the
agent. The agent's state says which plan waits for it (``waits_for``), so nothing
else has to remember it. After the answer the worker lets the agent finish, and a
new job goes on with the plan, on the stream of the same run.
"""

from typing import Any

from app.dal import approval_dal, deep_agent_conversation_dal
from app.features.agents import deep_agent_orchestrator
from app.features.approvals import approval_manager, approval_resume
from app.features.queue import queue_manager
from app.features.workflow import pause_gate
from app.features.workflow.run_event_stream import (
    get_run_status,
    is_cancellation_requested,
    publish_event,
)
from app.utils.errors import ApprovalOutOfDateError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WAITING_TEXT = "This step is waiting for a reviewer's approval. It will continue once they answer."
NOT_IN_A_PLAN = (
    "This step asked a question that can only be answered in the agent's own chat, so the plan was "
    "stopped. Nothing was done without an answer. Choose a reviewer in the agent's approval settings."
)
NOT_ASKED = "This step needs a reviewer's approval, but the reviewer could not be asked. Please start the plan again."
FAILED_TEXT = "This step failed after the reviewer's answer, so the plan was stopped."


async def step_of(thread_id: str) -> dict[str, Any] | None:
    """The plan step that the agent on this thread works for."""
    return (await pause_gate.state_of(thread_id)).get("waits_for")


async def is_wanted(step: dict[str, Any]) -> bool:
    """Whether the plan still waits at this step: it was not stopped, did not fail and is not over.

    The conversation says so for as long as it exists, the run's stream only for an hour.
    """
    conversation = await deep_agent_conversation_dal.get_conversation(step["conversation_id"], step["user_id"])
    if not conversation or conversation.get("status") != "executing":
        return False
    return not await is_cancellation_requested(step["run_id"])


async def begin_waiting(step: dict[str, Any], question: dict[str, Any]) -> str | None:
    """Tell the app that the plan waits. Returns why it cannot, when nobody can answer."""
    if pause_gate.channel_of(question) not in pause_gate.REVIEWER_CHANNELS:
        return NOT_IN_A_PLAN
    if not question.get("resume_run_id"):
        return NOT_ASKED
    # Not best effort: without this status the answer would count as out of date.
    await deep_agent_conversation_dal.update_conversation(
        step["conversation_id"], user_id=step["user_id"], data={"status": "executing"},
    )
    await _say_it_waits(step, question["agent_id"], question["thread_id"])
    return None


async def _say_it_waits(step: dict[str, Any], agent_id: str, thread_id: str) -> None:
    """With an event that the app shows as a message. Only ``execution_paused`` would let the user type an answer."""
    await publish_event(step["run_id"], {
        "type": "step_clarification", "message": WAITING_TEXT, "questions": [],
        "step": step["step_number"], "agent_name": step["agent_name"],
        "waits_for_reviewer": {"agent_id": agent_id, "thread_id": thread_id},
    })


async def _is_asked(agent_id: str, thread_id: str) -> bool:
    return any(approval_resume.is_open(row) for row in await approval_dal.list_for_thread(agent_id, thread_id))


async def after_answer(
    agent_id: str, thread_id: str, run_id: str, approval_id: str, ended: dict[str, Any],
) -> None:
    """Go on with the plan, if there is one, after the agent was given an answer.

    ``run_id`` is the agent's run and ``ended`` the result of its job. Safe to
    repeat: the plan's job has the approval's id.
    """
    step = await step_of(thread_id)
    if step is None or not await is_wanted(step):
        return
    if ended.get("status") == "already_finished":  # a restart came between the agent's end and this
        last = ((await get_run_status(run_id)) or {}).get("last_event") or {}
        if last.get("type") == "done":
            ended = {"status": "completed", "response": last.get("response", "")}
    status = ended.get("status")
    if status == "already_resumed":
        return
    if status == "completed":
        try:
            await queue_manager.enqueue_deep_agent_resume(
                **{k: step[k] for k in ("run_id", "plan", "conversation_id", "user_id", "original_intent", "origin")},
                resume_from_step=step["step_number"], user_answer="", prior_context=step["context"],
                step_response=ended.get("response") or "", completed_before=step["completed"],
                job_id=f"plan_step:{approval_id}",
            )
            return
        except Exception as exc:
            logger.error("Plan not continued: run=%s error=%s", step["run_id"], type(exc).__name__)
            message = FAILED_TEXT
    elif await _is_asked(agent_id, thread_id):  # another action, or the same one again
        await _say_it_waits(step, agent_id, thread_id)
        return
    else:
        message = ApprovalOutOfDateError().message if status == "out_of_date" else FAILED_TEXT
    await deep_agent_orchestrator.record_interrupted_resume(
        step["run_id"], step["conversation_id"], step["user_id"], step["origin"], message,
    )


async def stop_if_waiting(run_id: str) -> None:
    """End a plan that waits for a reviewer, after the user pressed Stop: no job is there to do it."""
    waits = (((await get_run_status(run_id)) or {}).get("last_event") or {}).get("waits_for_reviewer")
    step = await step_of(waits["thread_id"]) if waits else None
    if step is None:
        return
    await deep_agent_orchestrator.record_stopped_execution(
        run_id, step["conversation_id"], step["user_id"], step["origin"],
    )
    await approval_manager.close_pending(waits["agent_id"], waits["thread_id"], "plan_stopped")
