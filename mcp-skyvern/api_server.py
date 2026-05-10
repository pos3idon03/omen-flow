"""FastAPI proxy for the Skyvern MCP server (local-only mode).

Accepts internal ``x-mcp-api-key`` authentication from the workflow backend
and forwards requests to the Skyvern MCP server running inside the same
container.  The MCP server uses ``Skyvern.local()`` — browsers are launched
directly via Playwright, never through Skyvern Cloud.

``x-llm-*`` headers (vendor, model, api_key, base_url) from the backend are
forwarded as-is.  A Starlette middleware inside the MCP server reads them and
dynamically registers the corresponding LLM config with Skyvern's
LLMConfigRegistry for each request.

The proxy uses **true streaming** for all responses.  The MCP
``streamable-http`` transport relies on Server-Sent Events (SSE) for
server→client communication.  The GET endpoint keeps an SSE stream open
indefinitely.  Buffering the full response body (as a plain
``client.request()``) would hang on SSE endpoints and cause TaskGroup
failures in the MCP client library.
"""

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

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

LISTEN_PORT = 8028
SKYVERN_API_URL = os.environ.get("SKYVERN_API_URL", "http://skyvern:8001")

_http_client = httpx.AsyncClient(
    timeout=httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=30.0),
    follow_redirects=True,
    limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield
    await _http_client.aclose()


app = FastAPI(title="Skyvern MCP Proxy", lifespan=_lifespan)

app.add_middleware(MCPInternalAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["x-mcp-api-key", "x-llm-vendor", "x-llm-model",
                    "x-llm-api-key", "x-llm-api-key-b64", "x-llm-base-url",
                    "content-type"],
)


@app.get("/health")
async def health():
    """Liveness check; pings the upstream Skyvern MCP server."""
    upstream_ok = False
    try:
        resp = await _http_client.get(f"{SKYVERN_API_URL}/mcp", timeout=5.0)
        upstream_ok = resp.status_code < 500
    except (httpx.ConnectError, httpx.ReadTimeout):
        pass
    return {
        "status": "ok" if upstream_ok else "degraded",
        "service": "mcp-skyvern",
        "upstream": "reachable" if upstream_ok else "unreachable",
    }


def _build_upstream_headers(request: Request) -> dict[str, str]:
    """Forward all request headers except internal auth and hop-by-hop."""
    headers = dict(request.headers)
    headers.pop("host", None)
    headers.pop("x-mcp-api-key", None)
    headers.pop("x-api-key", None)
    return headers


_HOP_BY_HOP = frozenset({
    "transfer-encoding", "content-encoding", "content-length", "connection",
})


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(request: Request, path: str):
    """Forward every request to the local Skyvern MCP server.

    Uses true streaming so SSE (Server-Sent Events) responses are forwarded
    chunk-by-chunk without buffering.  This is critical for the MCP
    ``streamable-http`` transport where the GET endpoint maintains a
    long-lived SSE connection for server→client notifications.

    ``x-llm-*`` headers pass through unmodified so the MCP server's
    LLM middleware can register the correct provider per request.
    """
    backend_url = f"{SKYVERN_API_URL}/{path}"
    body = await request.body()
    headers = _build_upstream_headers(request)

    llm_vendor = headers.get("x-llm-vendor", "")
    if llm_vendor:
        logger.info("Forwarding LLM headers: vendor=%s model=%s",
                     llm_vendor, headers.get("x-llm-model", ""))

    try:
        upstream_req = _http_client.build_request(
            method=request.method,
            url=backend_url,
            headers=headers,
            content=body,
            params=request.query_params,
        )
        upstream_resp = await _http_client.send(upstream_req, stream=True)
    except httpx.ConnectError:
        return JSONResponse(
            status_code=502,
            content={"detail": "Skyvern backend unavailable"},
        )

    resp_headers = {
        k: v for k, v in upstream_resp.headers.items()
        if k.lower() not in _HOP_BY_HOP
    }

    async def _stream_body() -> AsyncGenerator[bytes, None]:
        try:
            async for chunk in upstream_resp.aiter_bytes():
                yield chunk
        finally:
            await upstream_resp.aclose()

    return StreamingResponse(
        content=_stream_body(),
        status_code=upstream_resp.status_code,
        headers=resp_headers,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=LISTEN_PORT, log_level="info")
