"""Nango OAuth endpoints for per-user integration connections."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.dtos.oauth_dto import (
    OAuthConnectionResponse,
    OAuthDeleteResponse,
    OAuthHealthItem,
    OAuthRefreshSummaryResponse,
    OAuthSessionResponse,
    OAuthStatusItem,
)
from app.features.auth import AuthContext, get_auth_context
from app.dal import nango_connection_dal
from app.features.integrations.nango_token_refresher import refresh_all_connections
from app.features.tools.auth.nango_auth import (
    VALID_NANGO_SOURCE_TOOLS,
    create_connect_session,
    delete_nango_connection,
    get_user_nango_status,
    save_connection,
    verify_and_store_connection,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


class NangoAuthStartRequest(BaseModel):
    source_tool: str


class NangoAuthVerifyRequest(BaseModel):
    source_tool: str


class NangoSaveConnectionRequest(BaseModel):
    source_tool: str
    connection_id: str


# ── Start OAuth ─────────────────────────────────────────────────────────


@router.post("/start", response_model=OAuthSessionResponse)
async def nango_auth_start(
    request: NangoAuthStartRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Create a Nango connect session and return a session token."""
    if request.source_tool not in VALID_NANGO_SOURCE_TOOLS:
        raise HTTPException(status_code=400, detail="Invalid Nango source_tool")
    try:
        result = await create_connect_session(ctx.user_id, request.source_tool)
        data = result.get("data", result)
        token = data.get("token", "")
        if not token:
            raise HTTPException(
                status_code=502,
                detail="Nango did not return a session token",
            )
        return OAuthSessionResponse(session_token=token)
    except HTTPException:
        raise
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        logger.error("Nango auth start failed for user=%s: %s", ctx.user_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to start Nango auth: {e}")


# ── Save Connection (primary path) ──────────────────────────────────────


@router.post("/save-connection", response_model=OAuthConnectionResponse)
async def nango_save_connection(
    request: NangoSaveConnectionRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Persist a connection ID obtained from the Nango frontend SDK callback."""
    if request.source_tool not in VALID_NANGO_SOURCE_TOOLS:
        raise HTTPException(status_code=400, detail="Invalid Nango source_tool")
    if not request.connection_id:
        raise HTTPException(status_code=400, detail="connection_id is required")
    try:
        row = await save_connection(
            user_id=ctx.user_id,
            source_tool=request.source_tool,
            connection_id=request.connection_id,
        )
        return OAuthConnectionResponse(connected=True, connection_id=row["connection_id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Nango save-connection failed for user=%s: %s", ctx.user_id, e)
        raise HTTPException(
            status_code=500, detail=f"Failed to save Nango connection: {e}",
        )


# ── Verify Connection ───────────────────────────────────────────────────


@router.post("/verify", response_model=OAuthConnectionResponse)
async def nango_auth_verify(
    request: NangoAuthVerifyRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Verify that a Nango connection exists and store it in the DB."""
    if request.source_tool not in VALID_NANGO_SOURCE_TOOLS:
        raise HTTPException(status_code=400, detail="Invalid Nango source_tool")
    try:
        row = await verify_and_store_connection(ctx.user_id, request.source_tool)
        if not row:
            return OAuthConnectionResponse(
                connected=False,
                message="No Nango connection found. Please complete the OAuth flow first.",
            )
        return OAuthConnectionResponse(
            connected=True,
            connection_id=row["connection_id"],
            source_tool=row["source_tool"],
        )
    except Exception as e:
        logger.error("Nango auth verify failed for user=%s: %s", ctx.user_id, e)
        raise HTTPException(
            status_code=500, detail=f"Failed to verify Nango connection: {e}",
        )


# ── Status ──────────────────────────────────────────────────────────────


@router.get("/status", response_model=list[OAuthStatusItem])
async def nango_auth_status(ctx: AuthContext = Depends(get_auth_context)):
    """Return connection status for all Nango integrations."""
    try:
        return await get_user_nango_status(ctx.user_id)
    except Exception as e:
        logger.error("Nango auth status failed for user=%s: %s", ctx.user_id, e)
        raise HTTPException(status_code=500, detail=str(e))


# ── Token Health ─────────────────────────────────────────────────────────


@router.get("/health", response_model=list[OAuthHealthItem])
async def nango_auth_health(ctx: AuthContext = Depends(get_auth_context)):
    """Return token refresh health for the current user's Nango connections."""
    rows = await nango_connection_dal.get_user_connections(ctx.user_id)
    return [
        OAuthHealthItem(
            source_tool=r["source_tool"],
            connection_id=r.get("connection_id", ""),
            last_token_refresh_at=r.get("last_token_refresh_at"),
            last_token_refresh_error=r.get("last_token_refresh_error"),
        )
        for r in rows
    ]


# ── Refresh All ─────────────────────────────────────────────────────────


@router.post("/refresh-all", response_model=OAuthRefreshSummaryResponse)
async def nango_refresh_all(ctx: AuthContext = Depends(get_auth_context)):
    """Trigger an on-demand token refresh for all stored Nango connections."""
    try:
        summary = await refresh_all_connections()
        return OAuthRefreshSummaryResponse(**summary)
    except Exception as e:
        logger.error("On-demand Nango refresh failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# ── Disconnect ──────────────────────────────────────────────────────────


@router.delete("/{source_tool}", response_model=OAuthDeleteResponse)
async def nango_auth_disconnect(
    source_tool: str,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Remove a Nango connection for the current user."""
    if source_tool not in VALID_NANGO_SOURCE_TOOLS:
        raise HTTPException(status_code=400, detail="Invalid Nango source_tool")
    deleted = await delete_nango_connection(ctx.user_id, source_tool)
    if not deleted:
        raise HTTPException(status_code=404, detail="No connection found")
    return OAuthDeleteResponse(deleted=True)
