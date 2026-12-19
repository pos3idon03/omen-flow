"""Queueing a run that a person asks for: one press starts one, also when its request arrives twice."""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from app.features.auth.context import AuthContext
from app.features.queue.queue_manager import is_job_waiting
from app.features.shared_files.whose import NotYourAttachmentError
from app.features.workflow import run_requests
from app.features.workflow.run_event_stream import begun_thread, set_run_owner, terminal_status
from app.routes.refusal import NOT_QUEUED, Refusal
from app.utils.errors import ConversationRefusedError, NotQueuedError, RequestBeingStartedError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def queue_once[T: BaseModel](
    answer_type: type[T], request_id: uuid.UUID | None, ctx: AuthContext,
    whose: Callable[[], Awaitable[str]], queue: Callable[[str, str], Awaitable[T]],
    about: dict[str, Any] | None = None,
) -> T:
    """``whose`` checks the rights and says for whom it runs. ``queue`` gets the id of the run and that person.

    A request with the id of an earlier one starts nothing, and gets its answer. That comes before the rights:
    a refusal tells the client that nothing was started. ``about`` is kept with the answer, for who withdraws the request.
    """
    run_id, key = uuid.uuid4().hex, request_id and str(request_id)
    try:
        if key and (known := await run_requests.claim(ctx.user_id, key, run_id)):
            return answer_type(**known)
        try:
            owner = await whose()
            await set_run_owner(run_id, owner)
            answer = await queue(run_id, owner)
        except RequestBeingStartedError:
            raise  # the claim stays: the run may come
        except Exception as exc:
            if key:
                await run_requests.release(ctx.user_id, key)
            if isinstance(exc, (ConversationRefusedError, NotYourAttachmentError, HTTPException)):
                raise
            logger.error("Run not queued: %s", type(exc).__name__)
            raise NotQueuedError() from exc
        if key:
            await run_requests.started(ctx.user_id, key, {**answer.model_dump(), **(about or {})})
        return answer
    except (ConversationRefusedError, NotYourAttachmentError) as exc:
        raise Refusal(exc)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Run not queued: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=NOT_QUEUED)


async def sent(run_id: str, job: Awaitable[Any]) -> None:
    """Await the queueing of this run. Raises its error when the run certainly does nothing, now and later.

    ``RequestBeingStartedError`` when nobody knows: then what was saved for the run has to stay.
    """
    try:
        await job
    except ConversationRefusedError:
        raise
    except Exception as exc:
        logger.warning("Queue gave no answer: run=%s error=%s", run_id, type(exc).__name__)
        try:
            # In the order in which a job goes on, so that none is missed on its way.
            if await is_job_waiting(run_id) or await begun_thread(run_id) or await terminal_status(run_id):
                return
            if not await run_requests.never_begins(run_id):
                return  # it has begun meanwhile: it is stopped, and tells so itself
        except Exception as unsure:
            logger.error("Not known whether a run is queued: run=%s error=%s", run_id, type(unsure).__name__)
            raise RequestBeingStartedError()
        raise
