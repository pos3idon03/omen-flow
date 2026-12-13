"""Two-factor authentication management endpoints (requires Bearer auth)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import get_settings
from app.dtos.auth_dto import (
    NewSignInResponse,
    TokenUser,
    TwoFactorDisableRequest,
    TwoFactorRegenerateCodesResponse,
    TwoFactorSetupResponse,
    TwoFactorStatusResponse,
    TwoFactorVerifyRequest,
)
from app.features.auth.supabase_auth import SupabaseAuthError, verify_credentials
from app.features.auth.two_factor import (
    TwoFactorError,
    confirm_setup,
    disable_2fa,
    get_status,
    initiate_setup,
    regenerate_recovery_codes,
)
from app.routes.deps import get_current_user
from app.utils.rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/2fa", tags=["2fa"])


@router.get("/status", response_model=TwoFactorStatusResponse)
async def two_factor_status(
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> TwoFactorStatusResponse:
    """Return whether 2FA is enabled and how many recovery codes remain."""
    result = await get_status(user.id)
    return TwoFactorStatusResponse(**result)


@router.post("/setup", response_model=TwoFactorSetupResponse)
@limiter.limit("3/minute")
async def two_factor_setup(
    request: Request,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> TwoFactorSetupResponse:
    """Start TOTP setup and return the QR URI, secret, and recovery codes."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")
    try:
        result = await initiate_setup(user.id, user.email)
    except TwoFactorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return TwoFactorSetupResponse(
        qr_code_uri=result["qr_code_uri"],
        secret=result["secret"],
        recovery_codes=result["recovery_codes"],
    )


@router.post("/verify-setup", response_model=NewSignInResponse, status_code=200)
@limiter.limit("5/minute")
async def two_factor_verify_setup(
    request: Request,
    body: TwoFactorVerifyRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> dict:
    """Confirm the TOTP code and enable two-factor authentication. Every other sign-in of the person ends."""
    try:
        token = await confirm_setup(user.id, body.code)
    except TwoFactorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"detail": "Two-factor authentication enabled", "access_token": token}


@router.post("/regenerate-recovery-codes", response_model=TwoFactorRegenerateCodesResponse)
@limiter.limit("3/minute")
async def two_factor_regenerate_codes(
    request: Request,
    body: TwoFactorDisableRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> TwoFactorRegenerateCodesResponse:
    """Regenerate recovery codes (requires password confirmation)."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")

    try:
        await verify_credentials(user.email, body.password)
    except SupabaseAuthError:
        raise HTTPException(status_code=400, detail="Invalid password") from None

    try:
        codes = await regenerate_recovery_codes(user.id)
    except TwoFactorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return TwoFactorRegenerateCodesResponse(recovery_codes=codes)


@router.delete("", response_model=NewSignInResponse, status_code=200)
@limiter.limit("3/minute")
async def two_factor_disable(
    request: Request,
    body: TwoFactorDisableRequest,
    user: Annotated[TokenUser, Depends(get_current_user)],
) -> dict:
    """Disable two-factor authentication after password confirmation. Every other sign-in of the person ends."""
    settings = get_settings()
    if settings.auth_provider == "mock":
        raise HTTPException(status_code=501, detail="Not available in mock mode")

    try:
        await verify_credentials(user.email, body.password)
    except SupabaseAuthError:
        raise HTTPException(status_code=400, detail="Invalid password") from None

    try:
        token = await disable_2fa(user.id)
    except TwoFactorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"detail": "Two-factor authentication disabled", "access_token": token}
