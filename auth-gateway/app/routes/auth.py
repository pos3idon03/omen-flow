"""Public auth endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase_auth.errors import AuthApiError

from app.config import get_settings
from app.dal import database, two_factor_dal
from app.dal import role_dal
from app.dal import user_dal
from app.dtos.auth_dto import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MeResponse,
    MessageResponse,
    ResetPasswordRequest,
    SignupRequest,
    TwoFactorChallengeResponse,
    TwoFactorLoginVerifyRequest,
)
from app.features.auth.mock_users import mock_authenticate
from app.features.auth.password_service import PasswordServiceError, change_password, request_password_reset, reset_password
from app.features.auth.supabase_auth import SupabaseAuthError, verify_credentials
from app.features.auth.two_factor import TwoFactorError, create_login_challenge, verify_login_challenge
from app.features.auth.user_token import token_user_from_parts
from app.routes.deps import claims_to_token_user, get_current_user
from app.utils import jwt_tokens
from app.utils.rate_limit import limiter
from app.dtos.auth_dto import TokenUser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])
_optional_bearer = HTTPBearer(auto_error=False)


@router.post("/signup", response_model=LoginResponse)
@limiter.limit("10/minute")
async def signup(request: Request, body: SignupRequest) -> LoginResponse:
    """Register a new user and return a JWT plus user profile."""
    settings = get_settings()
    if not settings.signup_enabled:
        raise HTTPException(
            status_code=403,
            detail="Sign-up is closed. Ask an administrator to add you.",
        )
    if settings.auth_provider == "mock":
        raise HTTPException(
            status_code=501,
            detail="Signup is disabled for mock auth; use AUTH_PROVIDER=real",
        )

    sb = database.get_supabase()
    try:
        result = sb.auth.admin.create_user({
            "email": body.email.strip().lower(),
            "password": body.password,
            "email_confirm": True,
            "user_metadata": {"username": body.username.strip()},
        })
    except AuthApiError as exc:
        logger.warning("Supabase signup failed: %s", exc.message)
        raise HTTPException(status_code=400, detail="Invalid request") from None

    su = result.user
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        wf_rows: list[dict] = []
        tu = token_user_from_parts(
            user_id=su.id,
            username=su.user_metadata.get("username", body.username.strip()),
            email=su.email,
            platform_role=None,
            workflow_rows=wf_rows,
        )
    token = jwt_tokens.issue_access_token(
        user_id=su.id,
        username=tu.username,
        email=su.email,
        platform_role=None,
        workflow_access=[],
    )
    return LoginResponse(access_token=token, user=tu)


@router.post(
    "/login",
    response_model=None,
    responses={
        200: {
            "description": "Successful login or 2FA challenge",
            "content": {
                "application/json": {
                    "schema": {
                        "oneOf": [
                            {"$ref": "#/components/schemas/LoginResponse"},
                            {"$ref": "#/components/schemas/TwoFactorChallengeResponse"},
                        ]
                    }
                }
            },
        }
    },
)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest) -> LoginResponse | TwoFactorChallengeResponse:
    """Authenticate with email and password; may return a 2FA challenge instead of a token."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        mu = mock_authenticate(body.email.strip(), body.password)
        if not mu:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        token = jwt_tokens.issue_access_token(
            user_id=mu.id,
            username=mu.username,
            email=mu.email,
            platform_role=mu.platform_role,
            workflow_access=mu.workflow_access,
        )
        tu = token_user_from_parts(
            user_id=mu.id,
            username=mu.username,
            email=mu.email,
            platform_role=mu.platform_role,
            workflow_rows=mu.workflow_access,
        )
        return LoginResponse(access_token=token, user=tu)

    try:
        su = await verify_credentials(body.email.strip().lower(), body.password)
    except SupabaseAuthError as exc:
        logger.warning("Login failed for %s: %s", body.email, exc.message)
        raise HTTPException(status_code=401, detail="Invalid credentials") from None

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        has_2fa = await two_factor_dal.is_enabled(conn, su.id)

    if has_2fa:
        try:
            challenge_token = await create_login_challenge(su.id)
        except TwoFactorError as exc:
            raise HTTPException(status_code=500, detail=exc.message) from None
        return TwoFactorChallengeResponse(challenge_token=challenge_token)

    return await _build_login_response(su.id, su.email, su.user_metadata)


@router.post("/2fa/verify", response_model=LoginResponse)
@limiter.limit("5/minute")
async def verify_2fa_login(request: Request, body: TwoFactorLoginVerifyRequest) -> LoginResponse:
    """Complete login after 2FA using the challenge token and a TOTP or recovery code."""
    try:
        user_id = await verify_login_challenge(body.challenge_token, body.code)
    except TwoFactorError as exc:
        raise HTTPException(status_code=401, detail=exc.message) from None

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_id(conn, user_id)
        if not user:
            raise HTTPException(status_code=401, detail="User no longer exists")

    return await _build_login_response(
        user_id,
        user.email,
        {
            "username": user.username,
            "display_name": user.display_name,
            "avatar_url": user.avatar_url,
        },
    )


@router.get("/me", response_model=MeResponse)
async def me(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
) -> MeResponse:
    """Return the current user profile and a refreshed access token."""
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        claims = jwt_tokens.decode_token(creds.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from None

    settings = get_settings()
    if settings.auth_provider == "real":
        from uuid import UUID
        user_id = UUID(claims["sub"])
        pool = await database.get_pool()
        async with pool.acquire() as conn:
            user = await user_dal.get_user_by_id(conn, user_id)
            if not user:
                raise HTTPException(status_code=401, detail="User no longer exists")
            plat = await role_dal.get_platform_role_for_user(conn, user.id)
            wf_rows = await role_dal.list_workflow_access_for_user(conn, user.id)
            tu = token_user_from_parts(
                user_id=user.id,
                username=user.username,
                email=user.email,
                platform_role=plat,
                workflow_rows=wf_rows,
                display_name=user.display_name,
                avatar_url=user.avatar_url,
            )
            fresh_token = jwt_tokens.issue_access_token(
                user_id=user.id,
                username=user.username,
                email=user.email,
                platform_role=plat,
                workflow_access=[
                    {
                        "workflow_id": x.workflow_id,
                        "workflow_name": x.workflow_name,
                        "access_level": x.access_level,
                    }
                    for x in tu.workflow_access
                ],
                display_name=user.display_name,
                avatar_url=user.avatar_url,
            )
            return MeResponse(access_token=fresh_token, user=tu)

    tu = claims_to_token_user(claims)
    fresh_token = jwt_tokens.issue_access_token(
        user_id=tu.id,
        username=tu.username,
        email=tu.email,
        platform_role=tu.platform_role,
        workflow_access=[
            {
                "workflow_id": x.workflow_id,
                "workflow_name": x.workflow_name,
                "access_level": x.access_level,
            }
            for x in tu.workflow_access
        ],
        display_name=tu.display_name,
        avatar_url=tu.avatar_url,
    )
    return MeResponse(access_token=fresh_token, user=tu)


# --- Password management ---


@router.post("/change-password", response_model=MessageResponse, status_code=200)
@limiter.limit("5/minute")
async def change_password_route(
    request: Request,
    body: ChangePasswordRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> dict:
    """Change the password for the authenticated user."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    try:
        await change_password(user.id, user.email, body.old_password, body.new_password)
    except PasswordServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"detail": "Password updated successfully"}


@router.post("/forgot-password", response_model=MessageResponse, status_code=200)
@limiter.limit("3/minute")
async def forgot_password_route(request: Request, body: ForgotPasswordRequest) -> dict:
    """Request a password-reset email (response does not reveal whether the email exists)."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    await request_password_reset(body.email)
    return {"detail": "If the email exists, a reset link has been sent"}


@router.post("/reset-password", response_model=MessageResponse, status_code=200)
@limiter.limit("5/minute")
async def reset_password_route(request: Request, body: ResetPasswordRequest) -> dict:
    """Set a new password using a reset token from the email link."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    try:
        await reset_password(body.token, body.new_password)
    except PasswordServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"detail": "Password has been reset successfully"}


# --- Helpers ---


async def _build_login_response(
    user_id,
    email: str,
    user_metadata: dict,
) -> LoginResponse:
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        plat = await role_dal.get_platform_role_for_user(conn, user_id)
        wf_rows = await role_dal.list_workflow_access_for_user(conn, user_id)
        username = user_metadata.get("username", email.split("@")[0])
        tu = token_user_from_parts(
            user_id=user_id,
            username=username,
            email=email,
            platform_role=plat,
            workflow_rows=wf_rows,
            display_name=user_metadata.get("display_name", ""),
            avatar_url=user_metadata.get("avatar_url", ""),
        )
    token = jwt_tokens.issue_access_token(
        user_id=user_id,
        username=username,
        email=email,
        platform_role=plat,
        workflow_access=[
            {
                "workflow_id": x.workflow_id,
                "workflow_name": x.workflow_name,
                "access_level": x.access_level,
            }
            for x in tu.workflow_access
        ],
        display_name=tu.display_name,
        avatar_url=tu.avatar_url,
    )
    return LoginResponse(access_token=token, user=tu)
