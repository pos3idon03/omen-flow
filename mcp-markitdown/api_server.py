"""FastAPI auth proxy for markitdown-mcp CLI.

Starts the ``markitdown-mcp`` CLI as a subprocess on an internal port and
proxies all authenticated requests to it.
"""

import asyncio
import logging
import signal
import sys

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from mcp_auth_middleware import MCPInternalAuthMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

BACKEND_PORT = 8025
LISTEN_PORT = 8024
_backend_proc: asyncio.subprocess.Process | None = None


async def _start_backend():
    global _backend_proc
    _backend_proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "markitdown_mcp",
        "--http", "--host", "127.0.0.1", "--port", str(BACKEND_PORT),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    logger.info("markitdown-mcp backend started on 127.0.0.1:%d (pid=%d)", BACKEND_PORT, _backend_proc.pid)

    for _ in range(60):
        try:
            # Only the port: GET /mcp opens a stream that never ends.
            _, writer = await asyncio.open_connection("127.0.0.1", BACKEND_PORT)
            writer.close()
            break
        except OSError:
            await asyncio.sleep(0.5)
    else:
        await _stop_backend()
        # Ends this process with an error, so that Docker starts the container again.
        raise RuntimeError(f"markitdown-mcp did not start on port {BACKEND_PORT}")


async def _stop_backend():
    if _backend_proc and _backend_proc.returncode is None:
        _backend_proc.send_signal(signal.SIGTERM)
        try:
            await asyncio.wait_for(_backend_proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            _backend_proc.kill()
        logger.info("markitdown-mcp backend stopped")


from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _start_backend()
    yield
    await _stop_backend()


app = FastAPI(title="MarkItDown MCP Proxy", lifespan=lifespan)

app.add_middleware(MCPInternalAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["x-mcp-api-key", "content-type"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "markitdown-mcp"}


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(request: Request, path: str):
    backend_url = f"http://127.0.0.1:{BACKEND_PORT}/{path}"
    body = await request.body()

    headers = dict(request.headers)
    headers.pop("host", None)

    async with httpx.AsyncClient(timeout=300.0, follow_redirects=True) as client:
        try:
            backend_resp = await client.request(
                method=request.method,
                url=backend_url,
                headers=headers,
                content=body,
                params=request.query_params,
            )
        except httpx.ConnectError:
            return JSONResponse(status_code=502, content={"detail": "Backend unavailable"})

    excluded = {"transfer-encoding", "content-encoding", "content-length"}
    resp_headers = {
        k: v for k, v in backend_resp.headers.items()
        if k.lower() not in excluded
    }

    return StreamingResponse(
        content=iter([backend_resp.content]),
        status_code=backend_resp.status_code,
        headers=resp_headers,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=LISTEN_PORT, log_level="info")
