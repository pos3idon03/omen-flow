"""API endpoints for sandbox session management."""

import base64

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from app.models import (
    CreateSessionRequest,
    CreateSessionResponse,
    ExecRequest,
    ExecResponse,
    WriteFileRequest,
    WriteFileResponse,
    WriteBinaryFileResponse,
    ReadFileResponse,
    ReadFileBinaryResponse,
    ErrorResponse,
)
from app.services.container_manager import (
    STEP_RETRY_AFTER_SECONDS,
    FileTooLargeError,
    OutOfTimeError,
    StepsBusyError,
    container_manager,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post(
    "", response_model=CreateSessionResponse, status_code=201, responses={429: {"model": ErrorResponse}},
)
async def create_session(request: CreateSessionRequest | None = Body(default=None)):
    kind = request.kind if request else "conversation"
    try:
        session_id = await container_manager.create_session(kind)
        return CreateSessionResponse(session_id=session_id)
    except StepsBusyError:
        raise HTTPException(
            status_code=429,
            detail="All sandboxes for steps are in use",
            headers={"Retry-After": str(STEP_RETRY_AFTER_SECONDS)},
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post(
    "/{session_id}/exec",
    response_model=ExecResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def exec_command(session_id: str, req: ExecRequest):
    try:
        result = await container_manager.exec_command(
            session_id, req.command, timeout=req.timeout,
        )
        return ExecResponse(**result)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post(
    "/{session_id}/files/write",
    response_model=WriteFileResponse,
    responses={404: {"model": ErrorResponse}, 504: {"model": ErrorResponse}},
)
async def write_file(session_id: str, req: WriteFileRequest):
    try:
        bytes_written = await container_manager.write_file(
            session_id, req.path, req.content,
        )
        return WriteFileResponse(path=req.path, bytes_written=bytes_written)
    except OutOfTimeError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post(
    "/{session_id}/files/write-binary",
    response_model=WriteBinaryFileResponse,
    responses={404: {"model": ErrorResponse}},
)
async def write_file_binary(
    session_id: str,
    path: str = Form(..., max_length=512),
    file: UploadFile = File(...),
):
    try:
        data = await file.read()
        bytes_written = await container_manager.write_file_binary(
            session_id, path, data,
        )
        return WriteBinaryFileResponse(path=path, bytes_written=bytes_written)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get(
    "/{session_id}/files/read",
    response_model=ReadFileResponse,
    responses={404: {"model": ErrorResponse}},
)
async def read_file(session_id: str, path: str):
    try:
        content = await container_manager.read_file(session_id, path)
        return ReadFileResponse(path=path, content=content)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get(
    "/{session_id}/files/read-binary",
    response_model=ReadFileBinaryResponse,
    responses={404: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)
async def read_file_binary(session_id: str, path: str):
    try:
        data = await container_manager.read_file_binary(session_id, path)
        return ReadFileBinaryResponse(
            path=path,
            content_base64=base64.b64encode(data).decode("ascii"),
            size=len(data),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete(
    "/{session_id}",
    status_code=204,
    responses={404: {"model": ErrorResponse}},
)
async def delete_session(session_id: str):
    try:
        await container_manager.destroy_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
