"""Cryptographically secure OTP generation."""

from __future__ import annotations

import secrets


def generate_otp(length: int = 6) -> str:
    """Return a random numeric OTP of the given length."""
    upper = 10**length
    return str(secrets.randbelow(upper)).zfill(length)


def generate_reset_token(nbytes: int = 32) -> str:
    """Return a URL-safe random token for password reset links."""
    return secrets.token_urlsafe(nbytes)
