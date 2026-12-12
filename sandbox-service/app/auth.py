"""Only the app may call this service: it must send the shared key.

The service holds the Docker socket, so an empty ``SANDBOX_API_KEY`` closes it
instead of opening it. ``/health`` answers without a key, for probes.

The check covers HTTP only. The service has no websocket routes; one added
later would need its own check.
"""

import hmac
import os

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

SANDBOX_API_KEY: str = os.environ.get("SANDBOX_API_KEY", "").strip()


class SandboxKeyMiddleware(BaseHTTPMiddleware):
    """Refuse every request without the right ``x-sandbox-api-key`` header."""

    async def dispatch(self, request: Request, call_next):
        # Not request.url.path: that is parsed from the Host header, which the
        # caller controls.
        if request.scope["path"] == "/health":
            return await call_next(request)

        if not SANDBOX_API_KEY:
            return JSONResponse(
                status_code=503,
                content={"detail": "SANDBOX_API_KEY is not set on the sandbox service"},
            )

        sent = request.headers.get("x-sandbox-api-key", "")
        if not hmac.compare_digest(sent.encode(), SANDBOX_API_KEY.encode()):
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden: invalid sandbox API key"},
            )

        return await call_next(request)
