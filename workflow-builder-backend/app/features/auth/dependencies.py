"""FastAPI dependencies for JWT-backed routes."""

from fastapi import HTTPException, Request

from app.features.auth.context import AuthContext


def get_auth_context(request: Request) -> AuthContext:
    ctx = getattr(request.state, "auth_context", None)
    if ctx is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return ctx


async def require_platform_user_dep(request: Request) -> AuthContext:
    ctx = get_auth_context(request)
    if ctx.unrestricted:
        return ctx
    if not ctx.platform_role:
        raise HTTPException(
            status_code=403,
            detail="Platform role required — assign a platform role in auth-gateway",
        )
    return ctx


async def require_builder_dep(request: Request) -> AuthContext:
    ctx = get_auth_context(request)
    if ctx.unrestricted:
        return ctx
    if not ctx.can_mutate_workflows():
        raise HTTPException(
            status_code=403,
            detail="Builder role or higher required",
        )
    return ctx


async def require_admin_dep(request: Request) -> AuthContext:
    ctx = get_auth_context(request)
    if not ctx.can_manage_roles():
        raise HTTPException(status_code=403, detail="Admin role or higher required")
    return ctx
