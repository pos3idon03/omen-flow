"""Cryptographically secure tokens."""

from __future__ import annotations

import secrets


def generate_reset_token(nbytes: int = 32) -> str:
    """Return a URL-safe random token for password reset links."""
    return secrets.token_urlsafe(nbytes)
