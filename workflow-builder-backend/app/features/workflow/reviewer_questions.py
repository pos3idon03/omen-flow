"""The questions that a run stops with, and the people who are asked.

A question for a reviewer gets an approval as the run ends. A run can be cut off
before that, or an answer can fail to reach its run: then the reviewer is asked
afterwards, or the question is ended when nobody can be.
"""

from typing import Any

from app.dal import agent_dal, approval_dal, workflow_dal
from app.features.approvals.approval_expiry import PERIOD_KEY
from app.features.workflow import pause_gate, thread_lock
from app.features.workflow.agent_text import last_request
from app.features.workflow.run_event_stream import was_thread_stopped
from app.utils.errors import (
    AgentNotLoadedError,
    QuestionUnknownError,
    RunLockUnavailableError,
    RunStoppedError,
    ThreadBusyError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

PARTLY_DONE_WARNING = (
    "This action was interrupted and may already be partly done. Please check before approving."
)


def note_of(question: dict[str, Any]) -> str:
    """What must be read before an answer to a question that is asked again. Empty for most."""
    if question.get("may_be_partly_done"):
        return PARTLY_DONE_WARNING
    if question.get("agent_not_loaded"):  # in questions from before ``why_not_run``
        return AgentNotLoadedError().message
    return question.get("why_not_run") or ""


_PAUSE_KEYS = (
    "slack_channel_id", "slack_bot_id", "operational_role_id", PERIOD_KEY,
    "tool_name", "tool_args", "slack_tool_args", "hidden_args", "tool_call_id", "args_digest", "error_category",
    "agent_name", "tool_display_name", "approval_metadata",
)


def describe_pause(pause_id: str, value: Any) -> dict[str, Any]:
    """A pause as the app, the approval and the caller of the run read it."""
    if not isinstance(value, dict):
        return {
            "interrupted": True,
            "interrupt_id": pause_id,
            "interrupt_prompt": str(value),
            "interrupt_node": "",
        }
    result = {
        "interrupted": True,
        "interrupt_id": pause_id,
        "interrupt_prompt": value.get("prompt", ""),
        "interrupt_node": value.get("node", ""),
        "interrupt_type": value.get("type", "input"),
    }
    if "content" in value:
        result["interrupt_content"] = value["content"]
    result["notification_channel"] = pause_gate.channel_of(value)
    result.update({key: value[key] for key in _PAUSE_KEYS if value.get(key)})
    return result


def has_checkpointer(compiled: Any) -> bool:
    """Return True if the compiled graph has an active checkpointer."""
    return getattr(compiled, "checkpointer", None) is not None


async def check_interrupt(compiled: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    """The question the graph waits with after streaming. None when it certainly asks nothing.

    Raises ``QuestionUnknownError`` when its state cannot be read: a run that may
    wait for an answer must not be taken for finished.
    """
    if not has_checkpointer(compiled):
        logger.error(
            "Interrupt check failed: no checkpointer. Human nodes (Approver, Clarifier) "
            "require CHECKPOINT_DB_URI to be set so the workflow can pause and resume. "
            "Set CHECKPOINT_DB_URI to a Postgres connection string in your environment."
        )
        return None
    try:
        state = await compiled.aget_state(config)
    except Exception as exc:
        logger.error("Failed to check interrupt state: error=%s", type(exc).__name__)
        raise QuestionUnknownError() from exc
    for task in state.tasks:
        if task.interrupts:
            return describe_pause(task.interrupts[0].id, task.interrupts[0].value)
    return None  # finished, or stopped, for example at its step limit, and asks nothing


async def ask(
    compiled: Any, config: dict[str, Any], thread_id: str, workflow_id: str,
    *, requested_by: str | None, workflow_name: str, user_message: str, target_type: str = "workflow",
) -> dict[str, Any] | None:
    """The question a run ended with, with its approval stored. None when it asks nothing.

    ``resume_run_id`` is the run on whose stream it goes on after the answer.
    """
    interrupt = await check_interrupt(compiled, config)
    if not interrupt:
        return None
    approval = await dispatch_approval(
        interrupt, thread_id, workflow_id,
        requested_by=requested_by, workflow_name=workflow_name, user_message=user_message,
        target_type=target_type,
    )
    return as_asked(interrupt, approval)


def as_asked(interrupt: dict[str, Any], approval: dict[str, Any] | None) -> dict[str, Any]:
    """The question as the app gets it in an event, with what only its ``approval`` knows."""
    from app.features.approvals import approval_resume

    if not approval:
        return interrupt
    event = {**interrupt, "resume_run_id": approval_resume.run_id_of(approval)}
    if note := (approval.get("metadata") or {}).get("note"):
        event["approval_metadata"] = {**(interrupt.get("approval_metadata") or {}), "note": note}
    return event


async def question_left(
    compiled: Any, config: dict[str, Any], thread_id: str,
) -> dict[str, Any] | None:
    """The question a run that was cut off had already asked, with its approval stored.

    Never raises: the run must still end as cancelled. ``ensure_reviewer_asked``
    is tried again when the thread is next used.
    """
    try:
        await ensure_reviewer_asked(thread_id)
        interrupt = await check_interrupt(compiled, config)
        pause = await pause_gate.find_waiting_pause(thread_id, interrupt) if interrupt else None
        if not pause or pause.answered:
            return None
        rows = await approval_dal.list_on_thread(thread_id) if pause_gate.needs_reviewer(pause) else []
    except Exception as exc:
        logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)
        return None
    approval = next(
        (r for r in rows if r["status"] == "pending" and pause_gate.shows(r.get("interrupt_data") or {}, pause)), None,
    )
    return as_asked(interrupt, approval)


async def open_question(thread_id: str, agent_id: str) -> dict[str, Any] | None:
    """The question that an agent's thread waits with, as its event had it. None without one, or when nobody can tell.

    After a reviewer's answer it stays until the run goes on, which is the one that ``resume_run_id`` names.
    """
    try:
        pause = next(iter(await pause_gate.open_pauses(thread_id)), None)
        if not pause:
            return None
        approval = None
        if pause_gate.needs_reviewer(pause):
            asked = [
                row for row in await approval_dal.list_on_thread(thread_id)
                if row["status"] in ("pending", "approved", "rejected")
                and pause_gate.shows(row.get("interrupt_data") or {}, pause)
            ]
            approval = max(asked, key=lambda row: row["created_at"], default=None)
        question = as_asked(describe_pause(pause.id, pause.value), approval)
        return {"type": "interrupt", "thread_id": thread_id, "agent_id": agent_id, **question}
    except Exception as exc:
        logger.error("Question not read: thread=%s error=%s", thread_id, type(exc).__name__)
        return None


async def dispatch_approval(
    interrupt: dict[str, Any],
    thread_id: str,
    workflow_id: str,
    *,
    requested_by: str | None,
    workflow_name: str,
    user_message: str,
    user_attachments: list[dict[str, Any]] | None = None,
    target_type: str = "workflow",
) -> dict[str, Any] | None:
    """Record a pause that needs an approval, then ask in Slack if the node says so.

    ``workflow_id`` is the id of the ``target_type``, "workflow" or "agent".

    The approval always waits in the app, so a Slack message that cannot be
    sent loses nothing. Questions for the sender ("chat") are not approvals.
    With ``may_be_partly_done`` or ``why_not_run`` in ``interrupt`` both
    begin with a text that says so, which is ``note`` in the metadata too.
    ``RunStoppedError`` when the user stopped the run.
    """
    from app.features.agents import waiting_steps
    from app.features.approvals import approval_manager, approval_resume
    from app.features.approvals.approval_formatter import (
        TOOL_FAILURE,
        format_failure_metadata,
        format_guard_description,
        slack_content,
    )
    from app.features.channels.slack_approval import (
        fits_in_section,
        from_to_block,
        send_approval_message,
        slack_prompt,
        why_not_approved,
    )
    from app.features.workflow import chat_turns

    channel = pause_gate.channel_of(interrupt)
    if channel not in pause_gate.REVIEWER_CHANNELS:
        return None
    if not interrupt.get("interrupt_id"):
        # The run stopped early without asking anything: there is nothing to approve.
        logger.warning("No approval for a run that asks nothing: thread=%s", thread_id)
        return None
    if await was_thread_stopped(thread_id):
        raise RunStoppedError()  # nobody is asked; the question ends as the thread is released

    node_name = interrupt.get("interrupt_node", "")
    if not requested_by:
        logger.warning(
            "Creating approval without requester: workflow=%s thread=%s node=%s",
            workflow_id, thread_id, node_name,
        )

    metadata = {**(interrupt.get("approval_metadata") or {}), "target_type": target_type}
    if interrupt.get("interrupt_type") == TOOL_FAILURE:
        metadata |= format_failure_metadata(interrupt)
    if note := note_of(interrupt):
        metadata["note"] = note

    # What the reviewer decides on. Whatever Slack has no room for must be in the app.
    prompt = interrupt.get("interrupt_prompt", "")
    content = interrupt.get("interrupt_content")
    description = content or prompt
    if content and not fits_in_section(slack_prompt(interrupt, metadata)):
        description = f"{prompt}\n\n{content}"
    if interrupt.get("interrupt_type") == "guard" and interrupt.get("tool_name"):
        description = format_guard_description(interrupt["tool_name"], interrupt.get("tool_args") or {})
    if note:
        description = f"{note}\n\n{description}"

    if user_message or user_attachments:
        metadata["original_input"] = {
            "query": user_message,
            "attachments": user_attachments or [],
        }

    try:
        if target_type == "agent":
            metadata |= await waiting_steps.marks(thread_id)
        approval = await approval_manager.create_approval(
            workflow_id=workflow_id,
            workflow_name=workflow_name or node_name,
            thread_id=thread_id,
            node_name=node_name,
            title=f"{workflow_name} requires approval" if workflow_name else "Approval Required",
            description=description,
            operational_role_id=interrupt.get("operational_role_id"),
            requested_by=requested_by,
            interrupt_data=interrupt,
            metadata=metadata,
        )
    except Exception as exc:
        logger.error(
            "Approval not created: workflow=%s thread=%s error=%s",
            workflow_id, thread_id, type(exc).__name__,
        )
        return None

    await chat_turns.expect(thread_id, approval_resume.run_id_of(approval))
    if channel != "slack" or approval.get("reused"):
        return approval
    try:
        refusal = why_not_approved(interrupt, metadata)
        sender, role = await approval_manager.names_of(approval)
        await send_approval_message(
            approval_id=approval["id"],
            slack_bot_id=interrupt.get("slack_bot_id") or "",
            slack_channel_id=interrupt.get("slack_channel_id") or "",
            from_to=from_to_block(sender, role, bool(approval.get("operational_role_id"))),
            prompt=slack_prompt(interrupt, metadata),
            content=slack_content(interrupt).text,
            no_approval=refusal.message if refusal else "",
            expires_at=approval.get("expires_at"),
        )
    except Exception as exc:
        logger.error(
            "Slack approval not sent: approval=%s error=%s", approval["id"], type(exc).__name__,
        )
    return approval


async def _is_wanted(target_type: str, target_id: str, thread_id: str) -> bool:
    """Whether an answer could still be used. Nobody is asked when it could not.

    Not when the workflow or agent was deleted or has nothing to run, or the plan
    that waits for the agent has ended.
    """
    from app.features.agents import waiting_steps
    from app.features.approvals import approval_resume
    from app.features.workflow import workflow_executor

    row = await (agent_dal.get_agent(target_id) if target_type == "agent" else workflow_dal.get_workflow(target_id))
    if not row:
        return False
    if target_type == "agent":
        step = await waiting_steps.step_of(thread_id)
        return step is None or await waiting_steps.is_wanted(step)
    try:
        await workflow_executor._get_or_compile(target_id)
    except Exception as exc:
        return not approval_resume.is_gone(exc)
    return True


async def ask_reviewer_again(approval_id: str, *, why_not_run: str = "") -> None:
    """Make a new approval when an answered one stopped without reaching the run.

    The new one begins with ``why_not_run``, if given.
    Only a reviewer can continue such a run. Not when the graph has kept the
    first answer: a second could not change it, and anyone may repeat the step.
    """
    try:
        approval = await approval_dal.get_approval(approval_id)
        if approval:
            async with thread_lock.hold(approval["thread_id"]):
                await _ask_again(approval, why_not_run)
    except ThreadBusyError:
        logger.info("Reviewer not asked again, the thread has a new run: approval=%s", approval_id)
    except Exception as exc:
        logger.error("Reviewer not asked again: approval=%s error=%s", approval_id, type(exc).__name__)


async def _ask_again(approval: dict[str, Any], why_not_run: str = "") -> None:
    from app.features.approvals import approval_resume
    from app.features.workflow import stop

    pause = await pause_gate.find_waiting_pause(approval["thread_id"], approval["interrupt_data"])
    if pause is None or await stop.end_if_stopped(
        approval["thread_id"], approval_resume.run_id_of(approval), answers=True,
    ) or await stop.end_cut_off_action(approval["thread_id"]) or pause.answered:
        return
    target_type = approval_resume.target_of(approval)
    if not await _is_wanted(target_type, approval["workflow_id"], approval["thread_id"]):
        logger.warning("Reviewer not asked, no answer could be used: thread=%s", approval["thread_id"])
        return
    # The new answer counts, so the old one must not be queued again some day.
    await approval_resume.give_up(approval)
    metadata = approval.get("metadata") or {}
    original = metadata.get("original_input") or {}
    asked = {
        **approval["interrupt_data"], "interrupt_id": pause.id,  # old ones have no id
        "agent_not_loaded": False, "why_not_run": why_not_run,
    }
    if approval["status"] == "approved" and "resume_started_at" in metadata:
        asked["may_be_partly_done"] = True
    await dispatch_approval(
        asked,
        approval["thread_id"], approval["workflow_id"],
        requested_by=approval.get("requested_by"),
        workflow_name=approval.get("workflow_name") or "",
        user_message=original.get("query") or "",
        user_attachments=original.get("attachments"),
        target_type=target_type,
    )


async def repair_question(thread_id: str) -> bool:
    """``ensure_reviewer_asked`` for a thread without a run, to its end when cancelled. No other errors."""
    try:
        async with thread_lock.hold(thread_id) as held:
            return await held.finish(lambda: ensure_reviewer_asked(thread_id))
    except (ThreadBusyError, RunLockUnavailableError):
        logger.info("Question not checked, the thread is not free: thread=%s", thread_id)
    except Exception as exc:
        logger.error("Question not checked: thread=%s error=%s", thread_id, type(exc).__name__)
    return False


def _who_asks(state: dict[str, Any]) -> tuple[str, str | None]:
    """The type and the id of what runs on a thread with this state."""
    if agent_id := state.get("agent_id"):
        return "agent", agent_id
    return "workflow", state.get("workflow_id")


async def _approvals_of(
    paused: pause_gate.ReviewerQuestion, target_id: str, thread_id: str,
) -> list[dict[str, Any]]:
    """Every approval that was made for this question, oldest first."""
    return [
        row for row in await approval_dal.list_for_thread(target_id, thread_id)
        if any(pause_gate.shows(row.get("interrupt_data") or {}, pause) for pause in paused.pauses)
    ]


async def is_nobody_asked(thread_id: str, paused: pause_gate.ReviewerQuestion) -> bool:
    """Whether this question of the thread has no open approval, and an answer could be used.

    Only looks, without taking the thread: a run at work may be about to ask.
    ``repair_question`` finds that out.
    """
    from app.features.approvals import approval_resume

    target_type, target_id = _who_asks(paused.state)
    if not target_id:
        return False
    if any(approval_resume.is_open(row) for row in await _approvals_of(paused, target_id, thread_id)):
        return False
    return await _is_wanted(target_type, target_id, thread_id)


async def ensure_reviewer_asked(thread_id: str) -> bool:
    """Give a question for a reviewer its approval when a run was cut off before it could.

    Only for the holder of the thread: a run at work may be about to store the
    approval, or to use the answer. Nothing happens while an approval is open.
    Returns True when nobody can be asked, so the question was ended. That of a
    run that the user stopped, or that failed after an approved action, is ended too.
    """
    from app.features.approvals import approval_resume
    from app.features.workflow import stop

    paused = await pause_gate.reviewer_question(thread_id)
    if paused is None or await stop.end_if_stopped(thread_id) or await stop.end_cut_off_action(thread_id):
        return False
    state = paused.state
    target_type, target_id = _who_asks(state)
    if not target_id:
        # An agent's chat from before these had approvals: nobody can be asked any more.
        logger.warning("A question belongs to no known agent, ended: thread=%s", thread_id)
        await pause_gate.end_questions(thread_id)
        return True
    shown = await _approvals_of(paused, target_id, thread_id)
    if any(approval_resume.is_open(row) for row in shown):
        return False
    logger.warning("A question had no open approval, asking the reviewer: thread=%s", thread_id)
    if shown:
        await _ask_again(shown[-1])
        return False
    if not await _is_wanted(target_type, target_id, thread_id):
        logger.warning("Reviewer not asked, no answer could be used: thread=%s", thread_id)
        return False
    question = describe_pause(paused.pauses[0].id, paused.pauses[0].value)
    await dispatch_approval(
        question, thread_id, target_id,
        requested_by=state.get("requester_user_id") or None,
        workflow_name=state.get("workflow_name") or question.get("agent_name") or "",
        user_message=last_request(state.get("messages") or []),
        target_type=target_type,
    )
    return False
