"""Answering a request with one of our own errors."""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.utils.errors import WorkflowBuilderError, code_of

NOT_QUEUED = "This cannot be started right now. Please try again in a moment."


class Refusal(HTTPException):
    """``exc`` as a response: ``detail`` is for people, and ``code``, when it has one, is for the screens."""

    def __init__(self, exc: WorkflowBuilderError) -> None:
        super().__init__(status_code=exc.status_code, detail=exc.message)
        self.code = code_of(exc)


async def refusal_handler(request: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, **exc.code})
