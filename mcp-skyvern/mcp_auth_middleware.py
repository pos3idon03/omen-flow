"""Reusable FastAPI middleware for internal MCP service authentication.

Validates the ``x-mcp-api-key`` header against the ``MCP_INTERNAL_API_KEY``
environment variable.  Requests to ``/health`` are always allowed so that
container orchestrators can probe liveness without credentials.

Usage in any FastAPI-wrapped MCP server::

    from mcp_auth_middleware import MCPInternalAuthMiddleware
    app.add_middleware(MCPInternalAuthMiddleware)
"""

import os

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

MCP_API_KEY: str = os.environ.get("MCP_INTERNAL_API_KEY", "")


class MCPInternalAuthMiddleware(BaseHTTPMiddleware):
    """Reject requests that lack a valid internal API key."""

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)

        if MCP_API_KEY:
            token = request.headers.get("x-mcp-api-key", "")
            if token != MCP_API_KEY:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Forbidden: invalid internal API key"},
                )

        return await call_next(request)
