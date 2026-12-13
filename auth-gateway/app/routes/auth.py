"""Public auth endpoints."""

import logging
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase_auth.errors import AuthApiError

from app.config import get_settings
from app.dal import database, sign_in_dal, two_factor_dal
from app.dtos.auth_dto import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MeResponse,
    MessageResponse,
    NewSignInResponse,
    ResetPasswordRequest,
    SignupRequest,
    TwoFactorChallengeResponse,
    TwoFactorLoginVerifyRequest,
)
from app.features.auth import sign_in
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
    person = token_user_from_parts(
        user_id=su.id,
        username=su.user_metadata.get("username", body.username.strip()),
        email=su.email,
        platform_role=None,
        workflow_rows=[],
    )
    return LoginResponse(access_token=jwt_tokens.issue_for(person), user=person)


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
        person = token_user_from_parts(
            user_id=mu.id,
            username=mu.username,
            email=mu.email,
            platform_role=mu.platform_role,
            workflow_rows=mu.workflow_access,
        )
        return LoginResponse(access_token=jwt_tokens.issue_for(person), user=person)

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        # From before the password is checked: one that is changed meanwhile lets nobody in
        auth_time = (await sign_in_dal.now(conn)).timestamp()

    try:
        su = await verify_credentials(body.email.strip().lower(), body.password)
    except SupabaseAuthError as exc:
        logger.warning("Login failed for %s: %s", body.email, exc.message)
        raise HTTPException(status_code=401, detail="Invalid credentials") from None

    async with pool.acquire() as conn:
        has_2fa = await two_factor_dal.is_enabled(conn, su.id)

    if has_2fa:
        try:
            challenge_token = await create_login_challenge(su.id, auth_time)
        except TwoFactorError as exc:
            raise HTTPException(status_code=500, detail=exc.message) from None
        return TwoFactorChallengeResponse(challenge_token=challenge_token)

    token, person = await _issue(su.id, auth_time)
    return LoginResponse(access_token=token, user=person)


@router.post("/2fa/verify", response_model=LoginResponse)
@limiter.limit("5/minute")
async def verify_2fa_login(request: Request, body: TwoFactorLoginVerifyRequest) -> LoginResponse:
    """Complete login after 2FA using the challenge token and a TOTP or recovery code."""
    try:
        challenge = await verify_login_challenge(body.challenge_token, body.code)
    except TwoFactorError as exc:
        raise HTTPException(status_code=429 if exc.status_code == 429 else 401, detail=exc.message) from None

    token, person = await _issue(challenge.user_id, challenge.auth_time)
    return LoginResponse(access_token=token, user=person)


@router.get("/me", response_model=MeResponse)
async def me(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
) -> MeResponse:
    """Return the current user profile and a refreshed access token.

    It also takes a token that has expired, until the sign-in itself ends: then the answer is 401.
    """
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        claims = jwt_tokens.decode_token(creds.credentials, to_renew=True)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail=sign_in.ENDED) from None
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from None

    if get_settings().auth_provider == "real":
        token, person = await _issue(UUID(claims["sub"]), claims["auth_time"])
    else:
        person = claims_to_token_user(claims)
        token = jwt_tokens.issue_for(person, claims["auth_time"])
    return MeResponse(access_token=token, user=person)


# --- Password management ---


@router.post("/change-password", response_model=NewSignInResponse, status_code=200)
@limiter.limit("5/minute")
async def change_password_route(
    request: Request,
    body: ChangePasswordRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> dict:
    """Change the password for the authenticated user. Every other sign-in of the person ends."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    try:
        token = await change_password(user.id, user.email, body.old_password, body.new_password)
    except PasswordServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"detail": "Password updated successfully", "access_token": token}


@router.post("/forgot-password", response_model=MessageResponse, status_code=200)
@limiter.limit("3/minute")
async def forgot_password_route(request: Request, body: ForgotPasswordRequest, later: BackgroundTasks) -> dict:
    """Request a password-reset email (response does not reveal whether the email exists)."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    later.add_task(request_password_reset, body.email)  # else its time says whether there is such an account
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


async def _issue(user_id: UUID, auth_time: float) -> tuple[str, TokenUser]:
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        try:
            return await sign_in.issue(conn, user_id, auth_time)
        except sign_in.SignInEndedError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from None
