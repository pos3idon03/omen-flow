"""FastAPI dependencies."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.dal import database, sign_in_dal
from app.dtos.auth_dto import TokenUser, WorkflowAccessItem
from app.features.auth import sign_in
from app.features.auth.platform_permissions import can_manage_roles
from app.utils import jwt_tokens

security = HTTPBearer(auto_error=False)


async def get_bearer_token(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> str:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return creds.credentials


async def get_current_claims(token: Annotated[str, Depends(get_bearer_token)]) -> dict:
    try:
        return jwt_tokens.decode_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from None


def claims_to_token_user(claims: dict) -> TokenUser:
    wa_raw = claims.get("workflow_access") or []
    access = [
        WorkflowAccessItem(
            workflow_id=str(x["workflow_id"]),
            workflow_name=str(x.get("workflow_name", "")),
            access_level=str(x["access_level"]),
        )
        for x in wa_raw
    ]
    return TokenUser(
        id=UUID(claims["sub"]),
        username=str(claims["username"]),
        email=str(claims.get("email", "")),
        platform_role=claims.get("platform_role"),
        workflow_access=access,
        display_name=str(claims.get("display_name", "")),
        avatar_url=str(claims.get("avatar_url", "")),
    )


async def get_current_user(claims: Annotated[dict, Depends(get_current_claims)]) -> TokenUser:
    """Who is asking, with the role that they have now. 401 when their sign-in has ended."""
    user = claims_to_token_user(claims)
    if get_settings().auth_provider != "real":
        return user
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        try:
            state = sign_in.require_valid(await sign_in_dal.get_state(conn, user.id), claims["auth_time"])
        except sign_in.SignInEndedError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from None
    return user.model_copy(update={"platform_role": state["role"]})


async def require_admin(user: Annotated[TokenUser, Depends(get_current_user)]) -> TokenUser:
    if not can_manage_roles(user.platform_role):
        raise HTTPException(status_code=403, detail="Admin role required")
    return user
