"""Password change and reset business logic."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import asyncpg

from app.config import get_settings
from app.dal import database, sign_in_dal, user_dal, verification_dal
from app.features.auth import sign_in
from app.features.auth.credentials import CredentialsError, PasswordRefused, hash_password, verify_credentials
from app.utils.email import send_password_reset_email
from app.utils.otp import generate_reset_token

logger = logging.getLogger(__name__)


class PasswordServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def change_password(
    user_id: UUID,
    email: str,
    old_password: str,
    new_password: str,
) -> str:
    """Verify the old password then set the new one.

    Ends every other sign-in. Returns the new token for this one.
    """
    try:
        await verify_credentials(email, old_password)
    except CredentialsError:
        raise PasswordServiceError("Current password is incorrect", 400)

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        await _end_and_set(conn, user_id, new_password, "Please sign in again.")
        return await sign_in.end_others(conn, user_id)


async def _end_and_set(conn: asyncpg.Connection, user_id: UUID, password: str, what_now: str, if_refused: str = "") -> None:
    """Hash the password, end every sign-in, then set it: if the database fails after that, no old sign-in is left.

    A refused password ends nothing. The caller ends the sign-ins once more, for one that began with the old
    password in between. ``what_now`` follows the message of a failure, ``if_refused`` that of a refusal.
    """
    try:
        hashed = await hash_password(password)
    except PasswordRefused as exc:
        raise PasswordServiceError(f"The new password was refused: {exc}. The old one still counts. {if_refused}".strip(), 400) from None
    await sign_in_dal.end_all(conn, user_id)
    try:
        await user_dal.set_password(conn, user_id, hashed)
    except Exception as exc:
        logger.exception("Could not set the password of %s", user_id)
        raise PasswordServiceError(f"The password could not be changed. {what_now}", 500) from exc


async def request_password_reset(email: str) -> None:
    """Send a reset link, if there is such an account.

    Always completes without error to prevent email enumeration. For the same reason it runs after the answer.
    """
    try:
        await send_reset_link(email)
    except PasswordServiceError as exc:
        logger.warning("No reset email for %s: %s", email, exc.message)


async def send_reset_link(email: str) -> None:
    """Generate a reset token, store it, and email the reset link. Nothing for an unknown address.

    Raises PasswordServiceError when no mail was sent: 503 without a mail server, 502 when sending failed.
    """
    settings = get_settings()
    if not settings.smtp_host:
        raise PasswordServiceError("No mail server is set up for this gateway", 503)
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_email(conn, email)
        if not user:
            logger.info("Password-reset requested for unknown email %s", email)
            return

        token = generate_reset_token()
        expires = datetime.now(UTC) + timedelta(minutes=settings.reset_token_expiry_minutes)

        await verification_dal.invalidate_codes_for_user(
            conn, user_id=user.id, purpose="password_reset",
        )
        await verification_dal.create_code(
            conn,
            user_id=user.id,
            code=token,
            purpose="password_reset",
            expires_at=expires,
        )

    reset_link = f"{settings.frontend_url}/reset-password?token={token}"

    try:
        await send_password_reset_email(user.email, reset_link)
    except Exception as exc:  # logged by the sender
        raise PasswordServiceError("The email could not be sent", 502) from exc


async def reset_password(token: str, new_password: str) -> None:
    """Validate the reset token, set the new password and end every sign-in."""
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        code_row = await verification_dal.get_valid_code(
            conn, code=token, purpose="password_reset",
        )
        if not code_row:
            raise PasswordServiceError("Invalid or expired reset token", 400)

        user_id = code_row["user_id"]
        again = "The link still works: please try again."
        await _end_and_set(conn, user_id, new_password, again, if_refused=again)
        await sign_in_dal.end_all(conn, user_id)
        await verification_dal.mark_used(conn, code_row["id"])
        await verification_dal.invalidate_codes_for_user(
            conn, user_id=user_id, purpose="password_reset",
        )
