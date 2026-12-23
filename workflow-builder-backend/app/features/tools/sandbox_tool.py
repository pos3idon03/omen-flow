"""LangChain tools that proxy to the internal sandbox service.

Provides agents with an isolated shell environment where they can run
commands (curl, python, bash scripts), write files, read output files,
and export files for user download -- all inside an ephemeral Docker
container.
"""

import asyncio
import base64
import mimetypes
import os
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any
from weakref import WeakValueDictionary

import httpx
from langchain_core.tools import StructuredTool

from app.dal import storage_dal
from app.utils.config import sandbox_has_network
from app.utils.errors import FileStorageError, SandboxNotRunningError, WorkflowBuilderError
from app.utils.logger import get_logger
from app.utils.run_thread import current_thread
from app.utils.safe_filename import sanitize_for_mcp

logger = get_logger(__name__)

SANDBOX_SERVICE_URL = os.environ.get(
    "SANDBOX_SERVICE_URL", "http://sandbox-service:8005"
)
SANDBOX_API_KEY = os.environ.get("SANDBOX_API_KEY", "").strip()

MAX_EXPORT_SIZE = 50 * 1024 * 1024  # 50 MB
STEP_WAIT_SECONDS = 60  # that a step waits for a free sandbox of the steps' pool
_wait = asyncio.sleep
_MAX_REMEMBERED = 200  # conversations per workflow; the service itself keeps far fewer

_EXTENDED_MIME_MAP: dict[str, str] = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".html": "text/html",
    ".xml": "application/xml",
    ".zip": "application/zip",
    ".tar": "application/x-tar",
    ".gz": "application/gzip",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".yaml": "application/x-yaml",
    ".yml": "application/x-yaml",
}


# Also for the first one: after a restart nothing here knows whether the conversation had another before.
_NEW = (
    "[A new and empty sandbox was started for this conversation. "
    "If earlier messages made files in /workspace before, they are gone. Make them again if you need them.]\n"
)


def what_the_sandbox_has() -> str:
    """For the model. The packages are those of sandbox-service/Dockerfile.sandbox."""
    return (
        "The sandbox has bash, curl, wget, jq and Python 3.12 with these packages: "
        "pandas, openpyxl, XlsxWriter, matplotlib, numpy, scipy, python-docx, pypdf and yfinance. "
    ) + (
        "It can reach the internet. Only /workspace and /tmp can be written, so install a further package with "
        "`pip install --target /workspace/lib NAME` and run Python with `PYTHONPATH=/workspace/lib`. "
        if sandbox_has_network() else
        "It has no network: nothing can be downloaded or installed, and no web address can be reached. "
        "Use only what is there. "
    )


def mime_of(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    mime = _EXTENDED_MIME_MAP.get(ext)
    if mime:
        return mime
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _sanitize_export_filename(filename: str) -> str:
    return sanitize_for_mcp(filename)


def sandbox_client(timeout: float) -> httpx.AsyncClient:
    """HTTP client for the sandbox service, which refuses calls without the key."""
    return httpx.AsyncClient(
        timeout=timeout, headers={"x-sandbox-api-key": SANDBOX_API_KEY},
    )


async def is_sandbox_running() -> bool:
    try:
        async with sandbox_client(timeout=2) as client:
            return (await client.get(f"{SANDBOX_SERVICE_URL}/health")).is_success
    except httpx.HTTPError:
        return False


def _retry_after(resp: httpx.Response) -> float:
    try:
        return max(1.0, float(resp.headers.get("retry-after", "2")))
    except ValueError:
        return 2.0


def _too_large(path: str) -> str:
    return (
        f"/workspace/{path} is too large: a file of at most {MAX_EXPORT_SIZE // 1024 ** 2} MB can be exported. "
        "Make it smaller first, for example with fewer rows, as a compressed file or in several parts."
    )


def _write_took_too_long(path: str) -> str:
    return f"Writing /workspace/{path} took too long and was ended. The file may be missing or incomplete. Try again."


class SandboxBusyError(WorkflowBuilderError):
    """All sandboxes for steps stayed in use for ``STEP_WAIT_SECONDS``."""

    def __init__(self) -> None:
        super().__init__("All sandboxes for steps are busy. Try again shortly.", status_code=503)


class SandboxSession:
    """The sandbox of each conversation, made when it is first used.

    The tools belong to a compiled workflow, which all people share, so a
    session must not: one person would read the files of another.
    The lock of a conversation keeps parallel tool calls from making a container each.

    A session of ``kind`` "step" comes from a pool of its own in the service, which refuses while it is full
    instead of ending the sandbox of another: then this waits, for at most ``STEP_WAIT_SECONDS``.
    """

    def __init__(self, kind: str = "conversation") -> None:
        self._kind = kind
        self._sessions: dict[str, str] = {}
        self._untold: set[str] = set()  # conversations with a new sandbox of which the model does not know yet
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def ensure_session(self) -> str:
        conversation = current_thread()
        lock = self._locks.setdefault(conversation, asyncio.Lock())
        async with lock:
            if conversation not in self._sessions:
                resp = await self._start()
                while len(self._sessions) >= _MAX_REMEMBERED:  # the service ended the oldest long ago
                    del self._sessions[next(iter(self._sessions))]
                self._sessions[conversation] = resp.json()["session_id"]
                self._untold.add(conversation)
                logger.info("Created sandbox session: %s", self._sessions[conversation])
            return self._sessions[conversation]

    async def _start(self) -> httpx.Response:
        body = {"json": {"kind": "step"}} if self._kind == "step" else {}
        waited = 0.0
        async with sandbox_client(timeout=30) as client:
            while True:
                try:
                    resp = await client.post(f"{SANDBOX_SERVICE_URL}/sessions", **body)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    logger.error("Sandbox service not reached: %s", type(exc).__name__)
                    raise SandboxNotRunningError() from None
                if resp.status_code != 429 or self._kind != "step":
                    resp.raise_for_status()
                    return resp
                if waited >= STEP_WAIT_SECONDS:
                    raise SandboxBusyError()
                pause = min(_retry_after(resp), STEP_WAIT_SECONDS - waited)
                await _wait(pause)
                waited += pause

    async def request(self, method: str, path: str, timeout: float, **kwargs: Any) -> httpx.Response:
        """Call the sandbox of this conversation. One that the service has ended is replaced."""
        async with sandbox_client(timeout=timeout) as client:
            sid = await self.ensure_session()
            resp = await client.request(method, f"{SANDBOX_SERVICE_URL}/sessions/{sid}{path}", **kwargs)
            if resp.status_code == 404 and f"Session '{sid}' not found" in resp.text:
                if self._sessions.get(current_thread()) == sid:
                    del self._sessions[current_thread()]
                sid = await self.ensure_session()
                resp = await client.request(method, f"{SANDBOX_SERVICE_URL}/sessions/{sid}{path}", **kwargs)
        return resp

    def telling[**P](self, tool: Callable[P, Awaitable[str]]) -> Callable[P, Awaitable[str]]:
        """``tool``, whose first answer from a new sandbox says that it is new, also when the call has failed."""
        @wraps(tool)
        async def run(*args: P.args, **kwargs: P.kwargs) -> str:
            said = await tool(*args, **kwargs)
            if current_thread() not in self._untold:
                return said
            self._untold.discard(current_thread())
            return _NEW + said

        return run

    async def cleanup(self) -> None:
        sessions, self._sessions = list(self._sessions.values()), {}
        for sid in sessions:
            try:
                async with sandbox_client(timeout=15) as client:
                    await client.delete(f"{SANDBOX_SERVICE_URL}/sessions/{sid}")
                logger.info("Destroyed sandbox session: %s", sid)
            except Exception as exc:
                logger.warning("Failed to destroy sandbox session %s: %s", sid, exc)


def create_sandbox_tools(
    session: SandboxSession | None = None,
) -> tuple[list[StructuredTool], SandboxSession]:
    """Create LangChain tools that call the sandbox service.

    Returns the tool list and the shared session object (for cleanup).
    """
    sandbox = session or SandboxSession()

    async def _run_command(command: str, timeout: int = 30) -> str:
        """Execute a shell command in the sandbox and return the output."""
        try:
            timeout = min(timeout, 120)
            payload: dict[str, Any] = {"command": command, "timeout": timeout}
            resp = await sandbox.request("POST", "/exec", timeout + 10, json=payload)
            resp.raise_for_status()
            data = resp.json()

            parts: list[str] = []
            if data.get("stdout"):
                parts.append(data["stdout"])
            if data.get("stderr"):
                parts.append(f"[stderr] {data['stderr']}")
            if data.get("timed_out"):
                parts.append(f"[timed out after {timeout}s]")

            exit_code = data.get("exit_code", -1)
            parts.append(f"[exit code: {exit_code}]")
            return "\n".join(parts)

        except httpx.HTTPStatusError as exc:
            logger.error("Sandbox exec error: %s", exc.response.status_code)
            return f"Sandbox exec error: {exc.response.status_code}"
        except Exception as exc:
            logger.error("Sandbox run_command failed: %s", type(exc).__name__)
            return f"Sandbox error: {exc}"

    async def _write_file(path: str, content: str) -> str:
        """Write a file to /workspace in the sandbox container."""
        try:
            resp = await sandbox.request("POST", "/files/write", 60, json={"path": path, "content": content})
            resp.raise_for_status()
            data = resp.json()
            return f"Wrote {data['bytes_written']} bytes to /workspace/{data['path']}"
        except httpx.TimeoutException:
            return _write_took_too_long(path)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 504:
                return _write_took_too_long(path)
            logger.error("Sandbox write_file error: %s", exc.response.status_code)
            return f"Sandbox write error: {exc.response.status_code}"
        except Exception as exc:
            logger.error("Sandbox write_file failed: %s", type(exc).__name__)
            return f"Sandbox error: {exc}"

    async def _read_file(path: str) -> str:
        """Read a file from /workspace in the sandbox container."""
        try:
            resp = await sandbox.request("GET", "/files/read", 30, params={"path": path})
            resp.raise_for_status()
            data = resp.json()
            return data["content"]
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return f"File not found: /workspace/{path}"
            logger.error("Sandbox read_file error: %s", exc.response.status_code)
            return f"Sandbox read error: {exc.response.status_code}"
        except Exception as exc:
            logger.error("Sandbox read_file failed: %s", type(exc).__name__)
            return f"Sandbox error: {exc}"

    async def _export_file(path: str) -> str:
        """Export a file from the sandbox to cloud storage and return a download link."""
        try:
            resp = await sandbox.request("GET", "/files/read-binary", 60, params={"path": path})
            if resp.status_code == 404:
                return f"File not found in sandbox: /workspace/{path}"
            if resp.status_code == 413:
                return _too_large(path)
            resp.raise_for_status()
            data = resp.json()

            file_bytes = base64.b64decode(data["content_base64"])
            file_size = len(file_bytes)
            if file_size > MAX_EXPORT_SIZE:
                return _too_large(path)

            safe_name = _sanitize_export_filename(path)
            content_type = mime_of(safe_name)

            result = await storage_dal.upload_file(
                file_bytes, safe_name, content_type, folder="agent-outputs/sandbox",
            )
            signed_url = result.get("signed_url", "")
            if not signed_url:
                return f"Upload succeeded but no download URL was returned for '{safe_name}'"

            logger.info("Exported a sandbox file (%d bytes) → agent-outputs/sandbox", file_size)
            return f"[{safe_name}]({signed_url})"

        except FileStorageError as exc:
            return exc.for_agent
        except httpx.HTTPStatusError as exc:
            logger.error("Sandbox export error: %s", exc.response.status_code)
            return f"Sandbox export error: {exc.response.status_code}"
        except Exception as exc:
            logger.error("Sandbox export_file failed: %s", type(exc).__name__)
            return f"Sandbox export error: {exc}"

    run_tool = StructuredTool.from_function(
        coroutine=sandbox.telling(_run_command),
        name="sandbox_run_command",
        description=(
            "Execute a shell command in an isolated sandbox environment. "
            f"{what_the_sandbox_has()}"
            "Use this to run scripts, process data, etc. "
            "Files stay in /workspace across calls, until the sandbox was not used for a while. "
            "Returns stdout, stderr, and exit code. A long output is cut and says so: write it to a file instead."
        ),
    )

    write_tool = StructuredTool.from_function(
        coroutine=sandbox.telling(_write_file),
        name="sandbox_write_file",
        description=(
            "Write content to a file in the sandbox's /workspace directory. "
            "Provide a relative path (e.g. 'script.py' or 'data/input.json') "
            "and the file content. Parent directories are created automatically."
        ),
    )

    read_tool = StructuredTool.from_function(
        coroutine=sandbox.telling(_read_file),
        name="sandbox_read_file",
        description=(
            "Read the contents of a file from the sandbox's /workspace directory. "
            "Provide a relative path (e.g. 'output.txt' or 'results/report.md')."
        ),
    )

    export_tool = StructuredTool.from_function(
        coroutine=sandbox.telling(_export_file),
        name="sandbox_export_file",
        description=(
            "Export a file from the sandbox's /workspace directory so the user "
            "can download it. Uploads the file to cloud storage and returns a "
            "markdown download link. Provide a relative path to the file "
            "(e.g. 'report.csv' or 'output/results.json'). "
            "Use this after creating files in the sandbox that the user needs. "
            "Max file size: 50 MB."
        ),
    )

    return [run_tool, write_tool, read_tool, export_tool], sandbox
