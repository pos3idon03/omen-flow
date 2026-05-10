"""Auth-related environment flags."""

import os


def enforce_auth() -> bool:
    return os.environ.get("ENFORCE_AUTH", "true").lower() in ("1", "true", "yes")


def get_jwt_secret() -> str:
    return (
        os.environ.get("JWT_SECRET")
        or os.environ.get("AUTH_JWT_SECRET")
        or ""
    ).strip()
