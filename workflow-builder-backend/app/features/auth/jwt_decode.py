"""Decode HS256 JWT using shared secret."""

from typing import Any

import jwt

from app.features.auth.settings import get_jwt_secret


def decode_access_token(token: str) -> dict[str, Any]:
    """The claims of a finished sign-in. The gateway also signs tokens for one step of it, and names their ``purpose``."""
    secret = get_jwt_secret()
    if not secret:
        raise jwt.InvalidTokenError("JWT secret not configured")
    claims = jwt.decode(token, secret, algorithms=["HS256"])
    if "purpose" in claims:
        raise jwt.InvalidTokenError("not an access token")
    return claims
