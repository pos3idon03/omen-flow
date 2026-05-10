"""Stateless Supabase credential verification via REST API.

Bypasses the Supabase Python SDK singleton to avoid internal session
state corruption when handling multiple concurrent/sequential logins.
"""

import logging
from dataclasses import dataclass
from uuid import UUID

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

_GRANT_TYPE_PASSWORD = "password"
_TOKEN_ENDPOINT = "/auth/v1/token"


@dataclass(frozen=True)
class SupabaseUser:
    id: UUID
    email: str
    user_metadata: dict


class SupabaseAuthError(Exception):
    """Raised when Supabase rejects the sign-in attempt."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def verify_credentials(email: str, password: str) -> SupabaseUser:
    """Verify email/password against Supabase GoTrue REST API.

    Uses the anon (public) key and a one-shot HTTP request so no
    session state is stored or mutated on the server.

    Raises SupabaseAuthError on invalid credentials or API failure.
    """
    settings = get_settings()
    url = f"{settings.supabase_url}{_TOKEN_ENDPOINT}"
    params = {"grant_type": _GRANT_TYPE_PASSWORD}
    headers = {
        "apikey": settings.supabase_key,
        "Content-Type": "application/json",
    }
    payload = {"email": email, "password": password}

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, params=params, headers=headers, json=payload)

    if resp.status_code != 200:
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        msg = body.get("error_description") or body.get("msg") or body.get("error") or resp.text
        logger.warning(
            "Supabase sign-in rejected for %s (HTTP %d): %s",
            email,
            resp.status_code,
            msg,
        )
        raise SupabaseAuthError(message=str(msg), status_code=resp.status_code)

    data = resp.json()
    user_data = data.get("user", {})
    user_id = user_data.get("id")
    if not user_id:
        raise SupabaseAuthError(message="Supabase returned no user in token response")

    return SupabaseUser(
        id=UUID(user_id),
        email=user_data.get("email", email),
        user_metadata=user_data.get("user_metadata") or {},
    )
