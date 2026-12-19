"""Finding the workflow that a chat message is for, as a run of its own on the worker."""

from typing import Any

from app.dal import chat_dal
from app.features.workflow import chat_router, chat_turns
from app.features.workflow.run_publisher import publish_event
from app.features.workflow.workflow_executor import _until_stopped
from app.features.workflow.workflows_liaison_internal.types import RoutingContextInput
from app.utils.errors import WorkflowNotAllowedError

STEPS = 3
_TURNS_READ = 20  # of the conversation before the message
NO_WORKFLOWS = "There are no workflows available at the moment. Please contact your administrator to set up workflows."


def no_match_text(available: list[dict[str, Any]]) -> str:
    """What the person reads when no workflow fits: those that there are."""
    if not available:
        return NO_WORKFLOWS
    lines = "\n".join(f"- **{w['name']}**: {w.get('description') or 'No description provided'}" for w in available)
    return (
        "I couldn't identify a specific workflow for your request. Here are the workflows I can help you with:\n\n"
        f"{lines}\n\nFeel free to describe what you need and I'll match you with the right one!"
    )


async def chosen_before(run_id: str, *, runs_at_once: bool, runnable_ids: list[str] | None, **_: Any) -> str | None:
    """The workflow that an earlier try of this run has chosen to run. The row alone is no proof that it may."""
    row = await chat_turns.row_of(run_id) if runs_at_once else None
    chosen = row["metadata"].get("workflow_id") if row else None
    return chosen if runnable_ids is None or chosen in runnable_ids else None


async def _said_before(conversation_id: str, run_id: str) -> list[dict[str, str]]:
    """The conversation up to the message of this run."""
    said = []
    for row in reversed(await chat_dal.list_messages(conversation_id, limit=_TURNS_READ)):
        if row["message_type"] in ("withdrawn", "pending") or (row.get("metadata") or {}).get("run_id") == run_id:
            continue
        said += [{"role": "user", "content": row["query"]}, {"role": "assistant", "content": row["response"]}]
    return [message for message in said if message["content"]]


async def find(
    run_id: str, thread_id: str, message: str, attachments: list[dict[str, Any]] | None, *,
    conversation_id: str, llm_config_id: str | None, runs_at_once: bool, allowed_ids: list[str] | None,
    runnable_ids: list[str] | None, routing_context: dict[str, Any] | None,
) -> dict[str, Any]:
    """Tell the steps and what was found. With ``runs_at_once`` the result has the ``workflow_id`` that is to run now.

    ``allowed_ids`` are the workflows that the person may see, ``runnable_ids`` those that they may run. None: all.
    """
    async def step(number: int, name: str, detail: str, **more: Any) -> None:
        await publish_event(run_id, {
            "type": "routing_step", "step": name, "detail": detail, "step_number": number, "total_steps": STEPS, **more,
        })

    async def run() -> dict[str, Any]:
        await step(1, "analyzing", "Analyzing your request…")
        history = await _said_before(conversation_id, run_id)
        await step(2, "evaluating", "Evaluating available workflows…")
        found = await chat_router.route_match(
            message=message,
            llm_config_id=llm_config_id,
            attachment_summaries=", ".join(a["original_name"] for a in attachments or [] if a.get("original_name")) or None,
            allowed_workflow_ids=None if allowed_ids is None else set(allowed_ids),
            routing_context=RoutingContextInput(user_message=message, **routing_context) if routing_context else None,
            conversation_history=history or None,
        )
        matched = found["matched_workflow"]
        if not matched:
            text = no_match_text(found["available_workflows"])
            await publish_event(run_id, {"type": "done", "response": text, "attachments": [], "message_type": "no_match"})
            return {"status": "completed"}
        await step(3, "matched", f"Selected: {matched['name']}", workflow_name=matched["name"])
        if not runs_at_once:
            await publish_event(run_id, {
                "type": "route_proposal", "matched_workflow": matched, "alternatives": found["alternatives"],
            })
            return {"status": "completed"}
        if runnable_ids is not None and matched["id"] not in runnable_ids:
            raise WorkflowNotAllowedError()
        await chat_turns.choose_workflow(run_id, matched)
        return {"status": "chosen", "workflow_id": matched["id"]}

    return await _until_stopped(run_id, thread_id, run())
