"""JWT creation and decoding (HS256)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt

from app.config import get_settings


def issue_access_token(
    *,
    user_id: UUID,
    username: str,
    email: str,
    platform_role: str | None,
    workflow_access: list[dict[str, Any]],
    display_name: str = "",
    avatar_url: str = "",
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(days=settings.jwt_expire_days)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "email": email,
        "platform_role": platform_role,
        "workflow_access": workflow_access,
        "display_name": display_name,
        "avatar_url": avatar_url,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
