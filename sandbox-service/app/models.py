"""Request/Response DTOs for the sandbox service."""

from typing import Literal

from pydantic import BaseModel, Field


class CreateSessionRequest(BaseModel):
    kind: Literal["conversation", "step"] = Field(
        default="conversation",
        description="A step of a workflow gets a sandbox of its own pool, or 429 when that is full.",
    )


class CreateSessionResponse(BaseModel):
    session_id: str


class ExecRequest(BaseModel):
    command: str = Field(..., description="Up to 4096 characters, without NUL. Any other is refused with 400.")
    timeout: int = Field(default=30, ge=1, le=120)


class ExecResponse(BaseModel):
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    truncated: bool = Field(default=False, description="An output was too long and was cut. Its text ends with a note.")


class WriteFileRequest(BaseModel):
    path: str = Field(..., max_length=512)
    content: str = Field(..., max_length=1_048_576)


class WriteFileResponse(BaseModel):
    path: str
    bytes_written: int


class ReadFileRequest(BaseModel):
    path: str = Field(..., max_length=512)


class ReadFileResponse(BaseModel):
    path: str
    content: str


class ReadFileBinaryResponse(BaseModel):
    path: str
    content_base64: str
    size: int


class WriteBinaryFileResponse(BaseModel):
    path: str
    bytes_written: int


class ErrorResponse(BaseModel):
    detail: str
