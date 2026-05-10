"""Attach AuthContext from JWT or dev bypass.

Implemented as a pure ASGI middleware (no BaseHTTPMiddleware) to avoid
cancel-scope teardown on client disconnect which kills in-flight LLM calls.
"""

import logging

import jwt
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.features.auth.context import AuthContext
from app.features.auth.jwt_decode import decode_access_token
from app.features.auth.settings import enforce_auth, get_jwt_secret

logger = logging.getLogger(__name__)

_PUBLIC_PREFIXES = (
    "/health",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/webhooks/",
    "/slack/",
    "/tools/gmail/oauth",
    "/tools/o365/oauth",
    "/tools/github/oauth",
    "/user-oauth/google/callback",
    "/user-oauth/o365/callback",
    "/user-oauth/github/callback",
)


def _is_root_liveness_path(path: str) -> bool:
    """True for `/`, `//`, or empty path (some proxies / ASGI stacks vary)."""
    return (path or "/").rstrip("/") == ""


def _is_public_path(path: str, method: str) -> bool:
    # Many platforms (e.g. Koyeb) probe `/` with GET; some use HEAD. Use scope-style
    # path/method (caller) so we match even when URL parsing differs.
    m = (method or "GET").upper()
    if _is_root_liveness_path(path) and m in ("GET", "HEAD"):
        return True
    if path in ("/health", "/openapi.json", "/docs", "/redoc"):
        return True
    return any(path.startswith(p) for p in _PUBLIC_PREFIXES)


class AuthContextMiddleware:
    """Pure ASGI middleware — no cancel-scope wrapper around downstream apps."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive, send)

        if not enforce_auth():
            request.state.auth_context = AuthContext.dev_unrestricted()
            await self.app(scope, receive, send)
            return

        # Prefer ASGI scope path/method (authoritative for routing; avoids edge cases).
        scope_path = scope.get("path", "") if scope["type"] == "http" else request.url.path
        scope_method = scope.get("method", "GET") if scope["type"] == "http" else request.method
        if _is_public_path(scope_path, scope_method):
            await self.app(scope, receive, send)
            return

        secret = get_jwt_secret()
        if not secret:
            logger.warning("ENFORCE_AUTH is on but JWT_SECRET is empty")
            response = JSONResponse(
                {"detail": "Server auth not configured"},
                status_code=503,
            )
            await response(scope, receive, send)
            return

        auth = request.headers.get("authorization") or ""
        if not auth.lower().startswith("bearer "):
            response = JSONResponse({"detail": "Not authenticated"}, status_code=401)
            await response(scope, receive, send)
            return

        token = auth[7:].strip()
        try:
            claims = decode_access_token(token)
        except jwt.PyJWTError as e:
            logger.debug("JWT validation failed: %s", e)
            response = JSONResponse(
                {"detail": "Invalid or expired token"},
                status_code=401,
            )
            await response(scope, receive, send)
            return

        request.state.auth_context = AuthContext.from_claims(claims)
        await self.app(scope, receive, send)
