"""FastAPI wrapper for mcp-linkedin with OAuth endpoints and MCP server mount."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.transport_security import TransportSecuritySettings

from mcp_linkedin.auth import (
    build_authorization_url,
    clear_tokens,
    exchange_code_for_tokens,
    is_token_expired,
    load_tokens,
    refresh_access_token,
    validate_state,
)
from mcp_linkedin.server import mcp, register_tools

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

register_tools()

mcp.settings.transport_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

mcp_http_app = mcp.streamable_http_app()
_mcp_lifespan = mcp_http_app.router.lifespan_context


@asynccontextmanager
async def _noop_lifespan(app):
    yield


mcp_http_app.router.lifespan_context = _noop_lifespan


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("MCP LinkedIn service starting up")
    async with _mcp_lifespan(mcp_http_app):
        yield
    logger.info("MCP LinkedIn service shutting down")


app = FastAPI(title="MCP LinkedIn Service", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/auth/status")
async def auth_status():
    """Check whether a valid LinkedIn access token is available."""
    tokens = load_tokens()
    if tokens is None:
        return {"authenticated": False}
    expired = is_token_expired(tokens)
    return {
        "authenticated": not expired,
        "token_present": True,
        "expired": expired,
        "scope": tokens.scope,
    }


@app.get("/auth/start")
async def auth_start():
    """Return the LinkedIn OAuth authorization URL the user should open in a browser."""
    url, state = build_authorization_url()
    return {"authorization_url": url, "state": state}


@app.get("/auth/callback")
async def auth_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    """OAuth callback: LinkedIn redirects here after user consent."""
    if error:
        raise HTTPException(status_code=400, detail=f"LinkedIn OAuth error: {error}")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state parameter.")
    if not validate_state(state):
        raise HTTPException(status_code=400, detail="Invalid or expired state parameter.")

    try:
        tokens = await exchange_code_for_tokens(code)
        return {
            "status": "authenticated",
            "scope": tokens.scope,
            "expires_in": tokens.expires_in,
        }
    except Exception as exc:
        logger.error("Token exchange failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/auth/refresh")
async def auth_refresh():
    """Manually refresh the LinkedIn access token using the stored refresh token."""
    try:
        tokens = await refresh_access_token()
        return {
            "status": "refreshed",
            "expires_in": tokens.expires_in,
        }
    except Exception as exc:
        logger.error("Token refresh failed: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/auth/logout")
async def auth_logout():
    """Clear all stored LinkedIn tokens."""
    clear_tokens()
    return {"status": "logged_out"}


app.mount("/", mcp_http_app)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8025, log_level="info")
