"""Async SMTP email sender for transactional emails."""

from __future__ import annotations

import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiosmtplib

from app.config import get_settings

logger = logging.getLogger(__name__)

_RESET_HTML = """\
<!DOCTYPE html>
<html>
<body style="font-family:Arial,sans-serif;max-width:480px;margin:0 auto;padding:24px">
  <h2 style="color:#333">Password Reset</h2>
  <p>You requested a password reset. Click the link below to set a new password.
     This link expires in {expiry_minutes} minutes.</p>
  <p><a href="{reset_link}"
        style="display:inline-block;padding:12px 24px;background:#1db954;color:#fff;
               text-decoration:none;border-radius:4px">Reset Password</a></p>
  <p style="font-size:12px;color:#888">If you did not request this, ignore this email.</p>
</body>
</html>
"""


async def send_password_reset_email(to_email: str, reset_link: str) -> None:
    settings = get_settings()

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Password Reset Request"
    msg["From"] = settings.smtp_from_email
    msg["To"] = to_email

    html = _RESET_HTML.format(
        reset_link=reset_link,
        expiry_minutes=settings.reset_token_expiry_minutes,
    )
    msg.attach(MIMEText(f"Reset your password: {reset_link}", "plain"))
    msg.attach(MIMEText(html, "html"))

    try:
        await aiosmtplib.send(
            msg,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user or None,
            password=settings.smtp_password or None,
            use_tls=False,
            start_tls=settings.smtp_use_tls,
        )
        logger.info("Password-reset email sent to %s", to_email)
    except Exception:
        logger.exception("Failed to send password-reset email to %s", to_email)
        raise
