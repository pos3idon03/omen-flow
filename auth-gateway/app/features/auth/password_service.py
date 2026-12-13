"""Password change and reset business logic."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.config import get_settings
from app.dal import database, sign_in_dal, user_dal, verification_dal
from app.features.auth import sign_in
from app.features.auth.supabase_auth import SupabaseAuthError, verify_credentials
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
    """Verify the old password then update to the new one in Supabase.

    Ends every other sign-in. Returns the new token for this one.
    """
    try:
        await verify_credentials(email, old_password)
    except SupabaseAuthError:
        raise PasswordServiceError("Current password is incorrect", 400)

    sb = database.get_supabase()
    try:
        sb.auth.admin.update_user_by_id(
            str(user_id),
            {"password": new_password},
        )
    except Exception as exc:
        logger.exception("Supabase update_user_by_id failed for %s", user_id)
        raise PasswordServiceError("Failed to update password", 500) from exc

    pool = await database.get_pool()
    async with pool.acquire() as conn:
        return await sign_in.end_others(conn, user_id)


async def request_password_reset(email: str) -> None:
    """Generate a reset token, store it, and email the reset link.

    Always completes without error to prevent email enumeration. For the same reason it runs after the answer.
    """
    settings = get_settings()
    pool = await database.get_pool()
    async with pool.acquire() as conn:
        user = await user_dal.get_user_by_email(conn, email.strip().lower())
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
    except Exception:
        logger.exception("Failed to send reset email to %s", email)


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

        sb = database.get_supabase()
        try:
            sb.auth.admin.update_user_by_id(
                str(user_id),
                {"password": new_password},
            )
        except Exception as exc:
            logger.exception("Supabase update password failed for %s", user_id)
            raise PasswordServiceError("Failed to reset password", 500) from exc

        await sign_in_dal.end_all(conn, user_id)
        await verification_dal.mark_used(conn, code_row["id"])
        await verification_dal.invalidate_codes_for_user(
            conn, user_id=user_id, purpose="password_reset",
        )
