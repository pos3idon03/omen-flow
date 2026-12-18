"""What others see of an agent: its status, its lines in the activity log, what it cost, and its result."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage

from app.features.observability import activity_manager
from app.features.workflow.agent_text import is_note, limit_note, plain
from app.features.workflow.live_status import tell
from app.graph.state import WorkflowState
from app.models.agent_feedback import AgentFeedback, _HANDOFF_MAX_LEN, _SUMMARY_MAX_LEN
from app.utils.agent_status_bus import AgentStatusBus, AgentStatusEvent
from app.utils.agent_summary import sanitize_internal_urls, truncate_preserving_links
from app.utils.logger import get_logger
from app.utils.tool_outcome import notices, writes_by_outcome

from .attempts import tools_called
from .schema_utils import extract_generated_files
from .settings import AgentSettings

logger = get_logger(__name__)

_LOGGED_USAGE = (
    "model_name", "prompt_tokens", "completion_tokens", "total_tokens",
    "prompt_tokens_cost", "completion_tokens_cost", "total_cost",
)


@dataclass(frozen=True)
class Reporter:
    """Tells the status bus and the activity log about one agent."""

    node_name: str
    workflow_id: str
    workflow_name: str
    node_id: str = ""
    department_id: str = ""
    bus: AgentStatusBus | None = None

    async def status(self, status: str, detail: str = "") -> None:
        if status == "thinking":  # for the chat. Its tools are told where they run
            tell(status)
        if self.bus:
            await self.bus.publish(AgentStatusEvent(
                node_id=self.node_id,
                node_name=self.node_name,
                workflow_id=self.workflow_id,
                department_id=self.department_id,
                status=status,
                detail=detail,
            ))

    async def waits(self) -> None:
        await self.status("idle", "waiting for a reviewer")

    async def log(self, state: WorkflowState, event_type: str, **details: Any) -> None:
        """Add a line to the activity log. ``details`` are more arguments of ``activity_manager.log_event``."""
        context = activity_manager.build_state_context(state)
        await activity_manager.log_event(
            workflow_id=context["workflow_id"],
            workflow_name=context["workflow_name"] or self.workflow_name,
            thread_id=context["thread_id"],
            source="node",
            event_type=event_type,
            actor_name=self.node_name,
            node_name=self.node_name,
            node_type="agent",
            **details,
        )


def reporter_of(config: dict[str, Any], settings: AgentSettings) -> Reporter:
    return Reporter(
        node_name=settings.node_name,
        workflow_id=settings.workflow_id,
        workflow_name=settings.workflow_name,
        node_id=config.get("_node_id", ""),
        department_id=config.get("_department_id", ""),
        bus=config.get("_status_bus"),
    )


async def usage_of(message: Any, settings: AgentSettings, vendor: str) -> dict[str, Any]:
    """The tokens and the costs of this message, as ``Reporter.log`` takes them. All 0 when they cannot be found out:
    an agent that is done must not fail, and perhaps be run again, for its price."""
    def details(of: Any) -> Any:
        return activity_manager.extract_usage_details(
            of, settings.vendor_name, settings.model_name, fallback_vendor_name=vendor,
        )

    try:
        usage = await details(message if isinstance(message, AIMessage) else None)
    except Exception as exc:
        logger.warning("Agent '%s': usage not found out: %s", settings.node_name, type(exc).__name__)
        usage = await details(None)
    return {name: usage[name] for name in _LOGGED_USAGE}


OUTCOME_UNKNOWN = "success:outcome_unknown"  # how an agent ended that may have written something


@dataclass(frozen=True)
class Verdict:
    """What the judge of the task says."""

    satisfied: bool = True
    reason: str = ""
    judge_status: str = "evaluated"


async def build_agent_feedback(
    new_messages: list[Any],
    status: str,
    *,
    summary_max_len: int = _SUMMARY_MAX_LEN,
    task_satisfied: bool = True,
    task_judge_reason: str = "",
    tools_available: list[str] | None = None,
    judge_status: str = "evaluated",
) -> AgentFeedback:
    """Derive a structured AgentFeedback from execution artefacts."""
    tools_used = tools_called(new_messages)

    final_content = ""
    for msg in reversed(new_messages):
        if isinstance(msg, AIMessage) and getattr(msg, "content", None) and not is_note(msg):
            text = plain(msg.content)
            if text:
                final_content = text
                break

    summary = truncate_preserving_links(sanitize_internal_urls(final_content), limit=summary_max_len) if final_content else ""

    if status.startswith("failure"):
        fb_status = "failure"
    elif status in ("success:partial", OUTCOME_UNKNOWN):
        fb_status = "partial"
    elif status.startswith("success"):
        fb_status = "success"
    else:
        fb_status = "failure"

    error_detail = ""
    if fb_status == "failure":
        parts = status.split(":", 1)
        error_detail = parts[1] if len(parts) == 2 else status

    unknown = writes_by_outcome(new_messages)[1]
    if unknown and not error_detail:
        error_detail = " ".join(notices(unknown))

    continuation_needed = fb_status == "partial" and not unknown
    next_step_hint = ""
    if continuation_needed:
        notes = [plain(m.content) for m in new_messages if isinstance(m, AIMessage) and is_note(m)]
        hints = [n[len("[NEXT:"):-1].strip() for n in notes if n.startswith("[NEXT:") and n.endswith("]")]
        if hints:
            next_step_hint = hints[-1][:200]
        elif summary:
            next_step_hint = summary[-100:]

    handoff_output = ""
    if final_content:
        handoff_output = truncate_preserving_links(
            final_content, limit=_HANDOFF_MAX_LEN,
        )

    return AgentFeedback(
        status=fb_status,
        result_summary=summary,
        data_collected=[],
        clarification_needed="",
        error_detail=error_detail,
        tools_available=tools_available or [],
        tools_used=tools_used,
        continuation_needed=continuation_needed,
        next_step_hint=next_step_hint,
        task_satisfied=task_satisfied,
        task_judge_reason=task_judge_reason,
        handoff_output=handoff_output,
        judge_status=judge_status,
        outcome_unknown=unknown,
    )


async def feedback_of(
    messages: list[Any], status: str, verdict: Verdict, tools_available: list[str], settings: AgentSettings,
) -> AgentFeedback:
    """What the supervisor is told. Only the status and the verdict when the run is stopped meanwhile."""
    try:
        return await build_agent_feedback(
            messages, status,
            summary_max_len=settings.summary_max_len,
            task_satisfied=verdict.satisfied,
            task_judge_reason=verdict.reason,
            tools_available=tools_available,
            judge_status=verdict.judge_status,
        )
    except asyncio.CancelledError:
        logger.info("Agent '%s': feedback build cancelled, using minimal fallback", settings.node_name)
        return AgentFeedback(
            status="success" if status.startswith("success") else "failure",
            result_summary="",
            data_collected=[],
            clarification_needed="",
            error_detail="",
            tools_available=tools_available,
            tools_used=[],
            continuation_needed=False,
            next_step_hint="",
            task_satisfied=verdict.satisfied,
            task_judge_reason=verdict.reason,
            judge_status=verdict.judge_status,
            outcome_unknown=writes_by_outcome(messages)[1],
        )


def result_of(
    messages: list[Any], status: str, feedback: AgentFeedback, count: int, settings: AgentSettings,
) -> dict[str, Any]:
    """What the node returns when the agent is done."""
    return {
        "messages": messages,
        "actions": [f"{settings.node_name}:{status}"],
        "invocations": {settings.graph_name: count + 1},
        "agent_feedback": {settings.graph_name: feedback.model_dump()},
        "generated_files": extract_generated_files(messages),
    }


async def log_the_end(
    reporter: Reporter, state: WorkflowState, usage: dict[str, Any], started_at: datetime,
) -> None:
    finished_at = datetime.now(UTC)
    elapsed = (finished_at - started_at).total_seconds()
    logger.info("Agent '%s' node completed in %.1fs", reporter.node_name, elapsed)
    await reporter.log(state, "node_completed", **usage, started_at=started_at, finished_at=finished_at)


def limit_result(count: int, settings: AgentSettings) -> dict[str, Any]:
    """What the node returns when the agent may not begin once more."""
    node_name, max_iterations = settings.node_name, settings.max_iterations
    logger.warning("Agent '%s' reached max iterations (%d)", node_name, max_iterations)
    response = limit_note(
        f"Agent '{node_name}' reached its maximum iteration limit ({max_iterations}).", agent=node_name,
    )
    return {
        "messages": [response],
        "actions": [f"{node_name}:failure:max_iterations_reached"],
        "invocations": {settings.graph_name: count + 1},
    }


def no_tools_result(
    missing: list[str], transcript: list[Any], count: int, settings: AgentSettings,
) -> dict[str, Any]:
    """What the node returns when the agent has no tools, as these toolkits could not be loaded."""
    node_name = settings.node_name
    failed_labels = ", ".join(missing)
    logger.error(
        "Agent '%s': all configured tools failed to load (%s); "
        "aborting to avoid running without tools",
        node_name, failed_labels,
    )
    msg = (
        f"Agent '{node_name}' had already begun this work and could not finish it, because the required tools "
        f"failed to load: {failed_labels}. Please check what was done before you start it again."
    ) if transcript else (
        f"Agent '{node_name}' could not start because the required tools "
        f"failed to load: {failed_labels}. This is usually a temporary "
        "connection issue with the tool services. Please try again."
    )
    response = AIMessage(content=msg)
    response.additional_kwargs["agent"] = node_name
    return {
        "messages": [*transcript, response],
        "actions": [f"{node_name}:failure:tools_failed_to_load"],
        "invocations": {settings.graph_name: count + 1},
        # Else the evaluator takes that of the agent's last step for this one.
        "agent_feedback": {settings.graph_name: AgentFeedback(
            status="failure", result_summary=msg, error_detail="tools_failed_to_load",
        ).model_dump()},
    }
