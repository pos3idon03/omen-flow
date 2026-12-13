"""Answering a request with one of our own errors."""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from postgrest.exceptions import APIError

from app.utils.errors import WorkflowBuilderError, code_of

UNIQUE_VIOLATION = "23505"  # of Postgres
NO_UUID = "22P02"  # an id that can belong to nothing
NOT_FOUND = "This does not exist."
EXISTS_ALREADY = "This already exists, so it was not saved. Please choose another name, or change the one that exists."
NOT_QUEUED = "This cannot be started right now. Please try again in a moment."


class Refusal(HTTPException):
    """``exc`` as a response: ``detail`` is for people, and ``code``, when it has one, is for the screens."""

    def __init__(self, exc: WorkflowBuilderError) -> None:
        super().__init__(status_code=exc.status_code, detail=exc.message)
        self.code = code_of(exc)


async def refusal_handler(request: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, **exc.code})


async def database_error_handler(request: Request, exc: APIError) -> JSONResponse:
    """A name that exists already is the caller's to change. The database's own text names tables, so it stays here."""
    if exc.code == NO_UUID:
        return JSONResponse(status_code=404, content={"detail": NOT_FOUND})
    if exc.code != UNIQUE_VIOLATION:
        raise exc
    return JSONResponse(status_code=409, content={"detail": EXISTS_ALREADY})
