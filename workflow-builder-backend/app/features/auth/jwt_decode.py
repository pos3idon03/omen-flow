"""Decode HS256 JWT using shared secret."""

from typing import Any

import jwt

from app.features.auth.settings import get_jwt_secret


def decode_access_token(token: str) -> dict[str, Any]:
    secret = get_jwt_secret()
    if not secret:
        raise jwt.InvalidTokenError("JWT secret not configured")
    return jwt.decode(token, secret, algorithms=["HS256"])
