"""Two-factor authentication business logic (TOTP authenticator app)."""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple
from uuid import UUID

import asyncpg
import jwt

from app.config import get_settings
from app.dal import database, recovery_codes_dal, sign_in_dal, two_factor_dal, wrong_codes_dal
from app.features.auth import sign_in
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
TRIES_PER_CHALLENGE = 5
# Only who knows the password gets as far as a code, so nobody else can use up the tries of a person.
TRIES_PER_PERSON, TRIES_WITHIN = 10, timedelta(hours=1)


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


async def confirm_setup(user_id: UUID, code: str) -> str:
    """Verify the setup TOTP code and enable 2FA. Ends every other sign-in. Returns the new token for this one."""
    settings = get_settings()
    pool = await database.get_pool()
    async with pool.acquire() as conn, conn.transaction():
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
        return await sign_in.end_others(conn, user_id)


async def create_login_challenge(user_id: UUID, auth_time: float) -> str:
    """Return a challenge JWT for a TOTP-protected login (no SMS sent). The password was checked at ``auth_time``."""
    settings = get_settings()
    now = datetime.now(UTC)
    challenge_token = jwt.encode(
        {
            "sub": str(user_id),
            "purpose": _CHALLENGE_PURPOSE,
            "jti": secrets.token_hex(16),
            "auth_time": auth_time,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=settings.otp_expiry_minutes)).timestamp()),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    return challenge_token


class Challenge(NamedTuple):
    id: str
    user_id: UUID
    auth_time: float


def decode_challenge_token(token: str) -> Challenge:
    """Decode and validate a 2FA challenge JWT."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub", "jti", "auth_time"]},
        )
    except jwt.ExpiredSignatureError:
        raise TwoFactorError("Challenge has expired; please log in again")
    except jwt.InvalidTokenError:
        raise TwoFactorError("Invalid challenge token")

    if payload.get("purpose") != _CHALLENGE_PURPOSE:
        raise TwoFactorError("Invalid challenge token")

    return Challenge(payload["jti"], UUID(payload["sub"]), payload["auth_time"])


async def _take_a_try(conn: asyncpg.Connection, challenge: Challenge) -> None:
    """Count this try as a wrong one, before its code is looked at: of many at once no more than allowed get through."""
    try_id = await wrong_codes_dal.add(conn, challenge.user_id, challenge.id)
    for_challenge, for_person = await wrong_codes_dal.count(conn, challenge.user_id, challenge.id, TRIES_WITHIN)
    if for_challenge <= TRIES_PER_CHALLENGE and for_person <= TRIES_PER_PERSON:
        return
    await wrong_codes_dal.remove(conn, try_id)  # its code is not looked at
    if for_person > TRIES_PER_PERSON:
        logger.warning("Too many wrong codes of the second factor for user %s", challenge.user_id)
        raise TwoFactorError("Too many wrong codes for this account. Try again in an hour.", 429)
    raise TwoFactorError("Too many wrong codes. Please sign in again with your password.")


async def verify_login_challenge(challenge_token: str, code: str) -> Challenge:
    """Verify a TOTP code (or recovery code) against a challenge token, and return the challenge."""
    challenge = decode_challenge_token(challenge_token)
    user_id = challenge.user_id
    settings = get_settings()

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        try:
            sign_in.require_valid(await sign_in_dal.get_state(conn, user_id), challenge.auth_time)
        except sign_in.SignInEndedError:
            raise TwoFactorError("Challenge has expired; please log in again") from None
        encrypted = await two_factor_dal.get_encrypted_secret(conn, user_id)
        if not encrypted:
            raise TwoFactorError("2FA is not configured", 500)
        await _take_a_try(conn, challenge)

        secret = decrypt_secret(encrypted, settings.totp_encryption_key)

        is_totp = len(code) == 6 and code.isdigit()
        if is_totp:
            step = matching_step(secret, code)
            right = step is not None and await two_factor_dal.use_step(conn, user_id, step)
        else:
            right = await recovery_codes_dal.verify_and_consume(conn, user_id, code)
        if right:
            await wrong_codes_dal.remove_all(conn, user_id)
            return challenge

    raise TwoFactorError("Invalid or expired verification code")


async def disable_2fa(user_id: UUID) -> str:
    """Remove 2FA settings and recovery codes. Ends every other sign-in. Returns the new token for this one."""
    pool = await database.get_pool()
    async with pool.acquire() as conn, conn.transaction():
        removed = await two_factor_dal.disable(conn, user_id)
        if not removed:
            raise TwoFactorError("2FA is not enabled")
        await recovery_codes_dal.delete_all(conn, user_id)
        return await sign_in.end_others(conn, user_id)


async def admin_reset_mfa(user_id: UUID) -> None:
    """Admin-initiated MFA reset, which ends the sign-ins of the person. No-op if 2FA is not enabled (no error raised)."""
    pool = await database.get_pool()
    async with pool.acquire() as conn, conn.transaction():
        if await two_factor_dal.disable(conn, user_id):
            await sign_in_dal.end_all(conn, user_id)
        await recovery_codes_dal.delete_all(conn, user_id)
        await wrong_codes_dal.remove_all(conn, user_id)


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
