"""Queueing a run of a workflow or an agent for the person who asks, with its turn in their conversation."""

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from app.dtos.execution_dto import StartRunResponse
from app.dtos.turn_dto import TurnRequest
from app.features.auth.context import AuthContext
from app.features.shared_files import whose
from app.features.workflow import chat_turns
from app.features.workflow.run_event_stream import is_deleted
from app.routes.queue_once import queue_once, sent
from app.routes.refusal import Refusal
from app.utils.errors import NO_QUESTION_WAITING, ConversationNotFoundError, RequestBeingStartedError


async def start_run(
    request: TurnRequest, ctx: AuthContext, thread_id: str, own: Callable[[str, AuthContext], Awaitable[str]],
    enqueue: Callable[..., Awaitable[Any]],
    *, text: str, target_type: str, target_id: str | None, attachments: list[dict[str, Any]] | None = None,
    about: dict[str, Any] | None = None,
) -> StartRunResponse:
    """``own`` checks the rights, and claims or requires the thread. ``enqueue`` gets what all ways to queue a run have in common.

    One press starts one run (``queue_once``). A row that the run goes on in has the attachments when none are
    sent. ``about`` is kept with the row while the run works.
    """
    conversation_id, message_id, request_id = (
        value and str(value) for value in (request.conversation_id, request.message_id, request.request_id)
    )

    async def queue(run_id: str, owner: str) -> StartRunResponse:
        if await is_deleted(thread_id):
            raise ConversationNotFoundError()
        files, unsure = attachments, None
        async with chat_turns.kept(
            run_id, ctx.user_id, conversation_id, message_id,
            thread_id=thread_id, query=text, attachments=files, target_type=target_type, target_id=target_id,
            about={"request_id": request_id, "answers": request.interrupt_id, **(about or {})},
        ) as row:
            if row and not files and (files := row["metadata"]["query_attachments"] or None):
                whose.check_sent({"attachments": files}, ctx)  # a client may write there too
            try:
                await sent(run_id, enqueue(
                    run_id=run_id, workflow_id=target_id, thread_id=thread_id, attachments=files,
                    user_id=ctx.user_id, interrupt_id=request.interrupt_id, is_admin=ctx.can_manage_roles(),
                    may_use_all=ctx.has_full_agent_access(), target_type=target_type,
                ))
            except RequestBeingStartedError as exc:
                unsure = exc  # raised below, where the row stays: the run may come
        if unsure:
            raise unsure
        return StartRunResponse(run_id=run_id, thread_id=thread_id, status="queued", message_id=row and row["id"])

    try:
        return await queue_once(
            StartRunResponse, request.request_id, ctx, partial(own, thread_id, ctx), queue,
            about={"conversation_id": conversation_id},
        )
    except Refusal as exc:
        if conversation_id and exc.code.get("code") == NO_QUESTION_WAITING:
            await chat_turns.close_asked(ctx.user_id, conversation_id, request.interrupt_id, exc.detail)
        raise
