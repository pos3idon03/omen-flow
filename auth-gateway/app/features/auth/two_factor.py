"""Two-factor authentication business logic (TOTP authenticator app)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt

from app.config import get_settings
from app.dal import database, recovery_codes_dal, two_factor_dal
from app.utils.totp import (
    decrypt_secret,
    encrypt_secret,
    generate_qr_data_uri,
    generate_recovery_codes,
    generate_secret,
    get_provisioning_uri,
    matching_step,
)

logger = logging.getLogger(__name__)

_CHALLENGE_PURPOSE = "2fa_challenge"


class TwoFactorError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def initiate_setup(user_id: UUID, email: str) -> dict[str, Any]:
    """Generate a TOTP secret, store it encrypted along with recovery codes, return QR + codes."""
    settings = get_settings()
    secret = generate_secret()
    encrypted = encrypt_secret(secret, settings.totp_encryption_key)
    recovery_codes = generate_recovery_codes()

    pool = await database.get_pool()
    async with pool.acquire() as conn, conn.transaction():
        if not await two_factor_dal.store_pending_secret(conn, user_id, encrypted):
            raise TwoFactorError(
                "Two-factor authentication is already on. To set it up again, first turn it off with your password.", 409,
            )
        await recovery_codes_dal.store_codes(conn, user_id, recovery_codes)

    provisioning_uri = get_provisioning_uri(secret, email, settings.totp_issuer_name)
    qr_data_uri = generate_qr_data_uri(provisioning_uri)

    return {
        "qr_code_uri": qr_data_uri,
        "secret": secret,
        "recovery_codes": recovery_codes,
    }


async def confirm_setup(user_id: UUID, code: str) -> None:
    """Verify the setup TOTP code and enable 2FA."""
    settings = get_settings()
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        encrypted = await two_factor_dal.get_unverified_secret(conn, user_id)
        if not encrypted:
            raise TwoFactorError("2FA setup not found; start setup again")

        secret = decrypt_secret(encrypted, settings.totp_encryption_key)
        step = matching_step(secret, code)
        if step is None:
            raise TwoFactorError("Invalid verification code")

        enabled = await two_factor_dal.enable(conn, user_id, step)
        if not enabled:
            raise TwoFactorError("2FA setup not found; start setup again")


async def create_login_challenge(user_id: UUID) -> str:
    """Return a challenge JWT for a TOTP-protected login (no SMS sent)."""
    settings = get_settings()
    now = datetime.now(UTC)
    challenge_token = jwt.encode(
        {
            "sub": str(user_id),
            "purpose": _CHALLENGE_PURPOSE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=settings.otp_expiry_minutes)).timestamp()),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    return challenge_token


def decode_challenge_token(token: str) -> UUID:
    """Decode and validate a 2FA challenge JWT. Returns the user_id."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise TwoFactorError("Challenge has expired; please log in again")
    except jwt.InvalidTokenError:
        raise TwoFactorError("Invalid challenge token")

    if payload.get("purpose") != _CHALLENGE_PURPOSE:
        raise TwoFactorError("Invalid challenge token")

    return UUID(payload["sub"])


async def verify_login_challenge(challenge_token: str, code: str) -> UUID:
    """Verify a TOTP code (or recovery code) against a challenge token. Returns user_id."""
    user_id = decode_challenge_token(challenge_token)
    settings = get_settings()

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        encrypted = await two_factor_dal.get_encrypted_secret(conn, user_id)
        if not encrypted:
            raise TwoFactorError("2FA is not configured", 500)

        secret = decrypt_secret(encrypted, settings.totp_encryption_key)

        is_totp = len(code) == 6 and code.isdigit()
        if is_totp:
            step = matching_step(secret, code)
            if step is not None and await two_factor_dal.use_step(conn, user_id, step):
                return user_id
        else:
            if await recovery_codes_dal.verify_and_consume(conn, user_id, code):
                return user_id

    raise TwoFactorError("Invalid or expired verification code")


async def disable_2fa(user_id: UUID) -> None:
    """Remove 2FA settings and recovery codes for a user."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        removed = await two_factor_dal.disable(conn, user_id)
        if not removed:
            raise TwoFactorError("2FA is not enabled")
        await recovery_codes_dal.delete_all(conn, user_id)


async def admin_reset_mfa(user_id: UUID) -> None:
    """Admin-initiated MFA reset. No-op if 2FA is not enabled (no error raised)."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        await two_factor_dal.disable(conn, user_id)
        await recovery_codes_dal.delete_all(conn, user_id)


async def get_status(user_id: UUID) -> dict[str, Any]:
    """Return 2FA status for a user."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        settings = await two_factor_dal.get_settings(conn, user_id)

        if not settings or not settings["is_enabled"]:
            return {"enabled": False, "recovery_codes_remaining": 0}

        remaining = await recovery_codes_dal.remaining_count(conn, user_id)

    return {"enabled": True, "recovery_codes_remaining": remaining}


async def regenerate_recovery_codes(user_id: UUID) -> list[str]:
    """Generate and store a fresh set of recovery codes. Returns plaintext codes."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        is_on = await two_factor_dal.is_enabled(conn, user_id)
        if not is_on:
            raise TwoFactorError("2FA is not enabled")
        codes = generate_recovery_codes()
        await recovery_codes_dal.store_codes(conn, user_id, codes)
    return codes
