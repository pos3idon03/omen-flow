"""Per-user OAuth endpoints for chat-frontend users."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.dal import user_oauth_dal
from app.dtos.oauth_dto import (
    OAuthDeleteResponse,
    OAuthStartResponse,
    OAuthStatusItem,
)
from app.features.auth import AuthContext, get_auth_context
from app.features.tools.auth.user_oauth import (
    build_github_user_auth_url,
    build_o365_user_auth_url,
    handle_github_user_callback,
    handle_o365_user_callback,
)
from app.utils.logger import get_logger
from app.utils.redirect_validator import validate_redirect_origin

logger = get_logger(__name__)
router = APIRouter()

VALID_SOURCE_TOOLS = frozenset({
    "o365_toolkit",
    "github_toolkit",
})


# ── Status ──────────────────────────────────────────────────────────────

@router.get("/status", response_model=list[OAuthStatusItem])
async def oauth_status(ctx: AuthContext = Depends(get_auth_context)):
    """Return connected OAuth services for the current user."""
    rows = await user_oauth_dal.get_user_tokens(ctx.user_id)
    connected = {r["source_tool"] for r in rows}
    connected_at = {r["source_tool"]: r.get("updated_at") or r.get("created_at") for r in rows}
    return [
        OAuthStatusItem(
            source_tool=st,
            connected=st in connected,
            connected_at=connected_at.get(st),
        )
        for st in sorted(VALID_SOURCE_TOOLS)
    ]


# ── Disconnect ──────────────────────────────────────────────────────────

@router.delete("/{source_tool}", response_model=OAuthDeleteResponse)
async def oauth_disconnect(
    source_tool: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Disconnect an OAuth integration for the current user."""
    if source_tool not in VALID_SOURCE_TOOLS:
        raise HTTPException(status_code=400, detail="Invalid source_tool")
    deleted = await user_oauth_dal.delete_user_token(ctx.user_id, source_tool)
    if not deleted:
        raise HTTPException(status_code=404, detail="No connection found")
    return OAuthDeleteResponse(deleted=True)


# ── O365 ────────────────────────────────────────────────────────────────

@router.get("/o365/start", response_model=OAuthStartResponse)
async def o365_start(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Start the O365 OAuth flow and return the authorization URL."""
    origin = request.headers.get("origin", "http://127.0.0.1:3001")
    try:
        auth_url = build_o365_user_auth_url(ctx.user_id, origin)
        return OAuthStartResponse(auth_url=auth_url)
    except KeyError as e:
        raise HTTPException(status_code=500, detail=f"Missing env var: {e}")
    except Exception as e:
        logger.error("User O365 OAuth start failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/o365/callback")
async def o365_callback(code: str = "", state: str = "", error: str = ""):
    """Handle Microsoft 365 OAuth callback and redirect to settings."""
    if error or not code:
        return RedirectResponse(url="http://127.0.0.1:3001/settings?o365_auth=error")
    try:
        raw_origin = await handle_o365_user_callback(code, state)
        origin = validate_redirect_origin(raw_origin)
        return RedirectResponse(url=f"{origin}/settings?o365_auth=success")
    except Exception as e:
        logger.error("User O365 OAuth callback failed: %s", e)
        return RedirectResponse(url="http://127.0.0.1:3001/settings?o365_auth=error")


# ── GitHub ──────────────────────────────────────────────────────────────

@router.get("/github/start", response_model=OAuthStartResponse)
async def github_start(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Start the GitHub OAuth flow and return the authorization URL."""
    origin = request.headers.get("origin", "http://127.0.0.1:3001")
    try:
        auth_url = build_github_user_auth_url(ctx.user_id, origin)
        return OAuthStartResponse(auth_url=auth_url)
    except KeyError as e:
        raise HTTPException(status_code=500, detail=f"Missing env var: {e}")
    except Exception as e:
        logger.error("User GitHub OAuth start failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/github/callback")
async def github_callback(code: str = "", state: str = "", error: str = ""):
    """Handle GitHub OAuth callback and redirect to settings."""
    if error or not code:
        return RedirectResponse(url="http://127.0.0.1:3001/settings?github_auth=error")
    try:
        raw_origin = await handle_github_user_callback(code, state)
        origin = validate_redirect_origin(raw_origin)
        return RedirectResponse(url=f"{origin}/settings?github_auth=success")
    except Exception as e:
        logger.error("User GitHub OAuth callback failed: %s", e)
        return RedirectResponse(url="http://127.0.0.1:3001/settings?github_auth=error")
