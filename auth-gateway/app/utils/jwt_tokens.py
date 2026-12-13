"""JWT creation and decoding (HS256)."""

import time
from datetime import timedelta
from typing import Any
from uuid import UUID

import jwt

from app.config import get_settings
from app.dtos.auth_dto import TokenUser


def issue_access_token(
    *,
    user_id: UUID,
    username: str,
    email: str,
    platform_role: str | None,
    workflow_access: list[dict[str, Any]],
    display_name: str = "",
    avatar_url: str = "",
    auth_time: float | None = None,
) -> str:
    """``auth_time`` is when the person signed in, without it now. The token never outlasts the sign-in."""
    settings = get_settings()
    now = time.time()
    auth_time = now if auth_time is None else auth_time
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "email": email,
        "platform_role": platform_role,
        "workflow_access": workflow_access,
        "display_name": display_name,
        "avatar_url": avatar_url,
        "auth_time": auth_time,
        "iat": int(now),
        "exp": int(min(now + settings.access_token_minutes * 60, sign_in_end(auth_time))),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def issue_for(person: TokenUser, auth_time: float | None = None) -> str:
    return issue_access_token(
        user_id=person.id, username=person.username, email=person.email, platform_role=person.platform_role,
        workflow_access=[item.model_dump() for item in person.workflow_access],
        display_name=person.display_name, avatar_url=person.avatar_url, auth_time=auth_time,
    )


def sign_in_end(auth_time: float) -> float:
    return auth_time + timedelta(days=get_settings().jwt_expire_days).total_seconds()


def decode_token(token: str, *, to_renew: bool = False) -> dict[str, Any]:
    """The claims of a finished sign-in. A token for one step of it names its ``purpose`` and signs nobody in.

    ``to_renew`` also takes a token that has run out, as after a night with the app closed, while the sign-in lasts.
    ``auth_time`` is always there: a token from before sign-ins had an end began when it was made.
    """
    settings = get_settings()
    claims = jwt.decode(
        token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "iat"], "verify_exp": not to_renew},
    )
    if "purpose" in claims:
        raise jwt.InvalidTokenError("not an access token")
    claims["auth_time"] = float(claims.get("auth_time") or claims["iat"])
    if time.time() >= sign_in_end(claims["auth_time"]):
        raise jwt.ExpiredSignatureError("the sign-in has ended")
    return claims
