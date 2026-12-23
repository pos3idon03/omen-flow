"""What came of a run, in the shape in which its row of ``chat_messages`` keeps it and the screens read it.

Nothing here reads or writes anything. ``tests/fixtures/chat_rows.json`` holds one case of each
kind: the tests of the chat read the same file.
"""

from typing import Any, Literal, get_args

from app.utils.errors import NO_QUESTION_WAITING, VIDEO_LATER

MessageType = Literal[
    "pending",  # only the server says so: a run is queued or at work
    "exchange", "clarifier", "route_proposal", "no_match", "error", "terminated", "withdrawn",  # what came of it
    "dismissed", "message",  # of the client
]
MESSAGE_TYPES = frozenset(get_args(MessageType))
# What a client may write in its own conversation, and what of the metadata it may not.
ClientMessageType = Literal[
    "exchange", "clarifier", "route_proposal", "no_match", "error", "terminated", "withdrawn", "dismissed", "message",
]
SERVER_KEYS = ("run_id", "resume_run_id", "request_id")
ANSWERS = frozenset({"exchange", "no_match", "route_proposal"})

STOPPED = "This was stopped before it ended. An action that was at work may already be partly done."
VIDEO_COMES = "A video that was already ordered will still be put here."
FAILED = "An unexpected error occurred"
PARTIAL_RESULTS = "Partial results from completed agents are included above."  # ends the text of a run that was cut off

# The arguments of a tool are not kept with a conversation.
_QUESTION_KEYS = (
    "interrupt_node", "interrupt_content", "interrupt_type", "notification_channel", "interrupt_id", "resume_run_id",
    "thread_id",
)
_TURN_KEYS = (
    "query_attachments", "request_id", "started_at", "agent_id", "workflow_id", "job_position_id", "llm_config_id",
    "resume_run_id", "response_attachments",
)


def role_of(run_id: str, row: dict[str, Any]) -> str | None:
    """The key under which the row names this run. None when it is not of this run."""
    saved = row.get("metadata") or {}
    return next((key for key in ("run_id", "resume_run_id") if saved.get(key) == run_id), None)


def row_after(row: dict[str, Any], run_id: str, events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The columns of the row that change with the last of these events. None when it stays as it is.

    ``run_id`` is the run that the row is for, or the one that goes on after a reviewer's answer to its question.
    """
    last, saved = events[-1], row["metadata"]
    turn = {key: saved[key] for key in _TURN_KEYS if saved.get(key) not in (None, run_id)} | {"run_id": run_id}
    kind = last.get("type")
    if kind == "done":
        return _answer(turn, events)
    if kind == "terminated":
        return {"message_type": "terminated", "response": last.get("message") or STOPPED, "metadata": turn | _files(turn, last)}
    if kind == "route_proposal":
        found = {"matched_workflow": last.get("matched_workflow"), "alternatives": last.get("alternatives") or []}
        return {"message_type": "route_proposal", "response": "", "metadata": turn | found}
    if kind == "error":
        return _failure(row, role_of(run_id, row), turn, last)
    return {
        "message_type": "clarifier",
        "response": last.get("interrupt_prompt") or "Human input required",
        "metadata": turn | {key: last[key] for key in _QUESTION_KEYS if last.get(key) is not None},
    }


def as_read(row: dict[str, Any]) -> dict[str, str | None]:
    """What ``chat_dal.update_message`` compares, so that a change counts only while the row is of the same run and as far."""
    return {"message_type": row["message_type"], "metadata->>run_id": (row.get("metadata") or {}).get("run_id")}


def is_kept(row: dict[str, Any], last: dict[str, Any]) -> bool:
    """Whether the row has the answer of its run, so that how the same run ended afterwards changes nothing."""
    return row["message_type"] in ANSWERS and last.get("type") in ("error", "terminated")


def with_late(before: str, text: str) -> str:
    """An answer with a video that became ready after it. Of several videos each takes the place of one sentence."""
    return before.replace(VIDEO_LATER, text, 1) if VIDEO_LATER in before else f"{before}\n\n{text}".strip()


def told_again(row: dict[str, Any]) -> dict[str, Any]:
    """The last event of the run whose answer this row has."""
    kind, saved = row["message_type"], row["metadata"]
    if kind == "route_proposal":
        return {"type": kind, "matched_workflow": saved.get("matched_workflow"), "alternatives": saved.get("alternatives")}
    return {
        "type": "done", "response": row["response"], "attachments": saved.get("response_attachments") or [],
        **({"run_summary": saved["run_summary"]} if saved.get("run_summary") else {}),
        **({"message_type": kind} if kind != "exchange" else {}),
    }


def _answer(turn: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
    last = events[-1]
    summary = last.get("run_summary")
    return {
        "message_type": last.get("message_type") or "exchange",
        "response": _with_results(events),
        "metadata": {
            **turn, "response_attachments": [], **_files(turn, last), **({"run_summary": summary} if summary else {}),
        },
    }


def _failure(row: dict[str, Any], role: str | None, turn: dict[str, Any], last: dict[str, Any]) -> dict[str, Any] | None:
    """An error, or a refusal, which took nothing. Then a question that waits for a reviewer stays, or is out of date."""
    said = last.get("message") or FAILED
    if role == "resume_run_id" and last.get("code") == NO_QUESTION_WAITING:
        return {"metadata": closed(row, said)}
    if last.get("refused"):
        if role == "resume_run_id":
            return None
        return {"message_type": "withdrawn", "response": "", "metadata": {**turn, "error": said}}
    return {"message_type": "error", "response": f"Error: {said}", "metadata": {**turn, "error": said, **_files(turn, last)}}


def _files(turn: dict[str, Any], last: dict[str, Any]) -> dict[str, Any]:
    """What the run has made, after what the row had: the run can go on after an error."""
    before = turn.get("response_attachments") or []
    files = [*before, *(file for file in last.get("attachments") or [] if file not in before)]
    return {"response_attachments": files} if files else {}


def closed(row: dict[str, Any], reason: str) -> dict[str, Any]:
    """The metadata of a question that nobody can answer any more."""
    return {**(row.get("metadata") or {}), "closed_reason": reason}


def is_open_question(row: dict[str, Any]) -> bool:
    return row["message_type"] == "clarifier" and not (row.get("metadata") or {}).get("closed_reason")


def _with_results(events: list[dict[str, Any]]) -> str:
    """The answer. One with ``partial_results`` speaks of the results that came before it, so they stand above it."""
    response = events[-1].get("response") or ""
    if not events[-1].get("partial_results"):
        return response
    results = [e["content"] for e in events if e.get("type") == "chunk" and e.get("content") and e.get("node") != "__system__"]
    return "\n\n".join([*results, response]) if results else response.replace(f" {PARTIAL_RESULTS}", "", 1)


def run_summary(events: list[dict[str, Any]], seconds: float) -> str | None:
    """One line about a run that has answered. None for a quick answer without a plan and without tools."""
    plans: dict[str, list[str]] = {}  # the states of the steps, by agent
    for event in events:
        reported = event.get("steps")
        if event.get("type") != "plan_progress" or not isinstance(reported, list):
            continue
        states = [s.get("status") for s in reported if isinstance(s, dict) and s.get("title")]
        if states or not reported:
            plans[event.get("node") or ""] = states
    steps = [state for states in plans.values() for state in states]
    tools = sum(event.get("type") == "tool_call" and bool(event.get("name")) for event in events)
    if not steps and not tools:
        return None
    # The answer is here, so the step that was at work is done.
    done, failed = sum(state in ("done", "active") for state in steps), steps.count("failed")
    minutes, rest = divmod(int(seconds), 60)
    parts = [
        f"{f'{done} of ' if done < len(steps) else ''}{_counted(len(steps), 'step')}" if steps else "",
        f"{failed} failed" if failed else "",
        _counted(tools, "tool") if tools else "",
        f"{minutes}:{rest:02d}",
    ]
    return " · ".join(filter(None, parts))


def _counted(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"
