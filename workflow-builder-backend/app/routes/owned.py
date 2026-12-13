"""Dependencies for routes whose path names a conversation or a run: only its owner and administrators get in."""

import json
from collections.abc import AsyncIterator, Awaitable

from fastapi import Depends

from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.workflow import run_event_stream
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError


async def _or_refuse[T](check: Awaitable[T]) -> T:
    try:
        return await check
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


async def own_thread(thread_id: str, ctx: AuthContext = Depends(get_auth_context)) -> None:
    await _or_refuse(ownership.require(thread_id, ctx))


async def own_plan(conversation_id: str, ctx: AuthContext = Depends(get_auth_context)) -> str:
    """The owner of the conversation, for whom its rows are read."""
    return await _or_refuse(ownership.require_plan(conversation_id, ctx))


async def own_run(run_id: str, ctx: AuthContext = Depends(get_auth_context)) -> None:
    await _or_refuse(ownership.require_run(run_id, ctx))


async def may_follow(run_id: str, ctx: AuthContext = Depends(get_auth_context)) -> bool:
    """False for a run that nobody knows any more: it is pending and has no events."""
    return await _or_refuse(ownership.may_follow_run(run_id, ctx))


async def sse_of_run(run_id: str, last_event_id: str, followed: bool) -> AsyncIterator[str]:
    """The events of a run as SSE. ``followed`` is what ``may_follow`` said."""
    async for entry_id, event in run_event_stream.subscribe_events(run_id, last_event_id):
        if event.get("type") == run_event_stream.KEEPALIVE_EVENT_TYPE:
            yield ": keepalive\n\n"
        elif followed:
            yield f"id: {entry_id}\ndata: {json.dumps(event, default=str)}\n\n"
        else:
            return
