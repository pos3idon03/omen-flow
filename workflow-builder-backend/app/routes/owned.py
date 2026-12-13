"""Dependencies for routes that name a conversation, a run or a file: only its owner and administrators get in."""

import json
from collections.abc import AsyncIterator, Awaitable

from fastapi import Depends, Request

from app.dal import simulator_dal
from app.features.auth import ownership
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context
from app.features.rag import rag_manager
from app.features.shared_files import whose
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


async def own_store(store_id: str, ctx: AuthContext = Depends(get_auth_context)) -> None:
    """A knowledge base made from a conversation is only for those who may read that. The others are for everybody."""
    await _or_refuse(rag_manager.require_store(store_id, ctx))


_FORMS = ("multipart/form-data", "application/x-www-form-urlencoded")  # exactly: "...-urlencoded+json" is read as JSON


async def _held_by_suite(request: Request) -> set[str]:
    """The files that the test suite of this request has already. Whoever may change it may leave them in it."""
    suite_id = request.path_params.get("suite_id")
    return whose.paths_in(await simulator_dal.get_suite(suite_id)) if suite_id and request.method == "PUT" else set()


async def own_attachments(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> None:
    """For every route, also a new one: an attachment in the body is an upload of the caller."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if request.method == "GET" or kind in _FORMS:
        return  # a form has no attachments, and its stream is read already
    try:
        body = await request.json()
    except ValueError:  # no body, or none that a route will accept
        return
    try:
        whose.check_sent(body, ctx, held=await _held_by_suite(request))
    except WorkflowBuilderError as exc:
        raise Refusal(exc)


async def sse_of_run(run_id: str, last_event_id: str, followed: bool) -> AsyncIterator[str]:
    """The events of a run as SSE. ``followed`` is what ``may_follow`` said."""
    async for entry_id, event in run_event_stream.subscribe_events(run_id, last_event_id):
        if event.get("type") == run_event_stream.KEEPALIVE_EVENT_TYPE:
            yield ": keepalive\n\n"
        elif followed:
            yield f"id: {entry_id}\ndata: {json.dumps(event, default=str)}\n\n"
        else:
            return
