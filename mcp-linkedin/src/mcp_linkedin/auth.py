"""LinkedIn OAuth 2.0 helpers: URL building, code exchange, token refresh, and persistence."""

from __future__ import annotations

import json
import logging
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .config import settings
from .types import TokenData

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
DEFAULT_SCOPES = "openid profile email w_member_social"

_data_dir = Path(settings.linkedin_data_dir)
_data_dir.mkdir(parents=True, exist_ok=True)
TOKENS_FILE = _data_dir / "linkedin_tokens.json"

_pending_states: dict[str, float] = {}


def build_authorization_url(scopes: str | None = None) -> tuple[str, str]:
    """Return (authorization_url, state) for the LinkedIn OAuth consent screen."""
    state = secrets.token_urlsafe(32)
    _pending_states[state] = time.time()
    _cleanup_expired_states()

    params = {
        "response_type": "code",
        "client_id": settings.linkedin_client_id,
        "redirect_uri": settings.linkedin_redirect_uri,
        "scope": scopes or DEFAULT_SCOPES,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}", state


def validate_state(state: str) -> bool:
    """Check that *state* was issued by us and has not expired (10 min window)."""
    issued_at = _pending_states.pop(state, None)
    if issued_at is None:
        return False
    return (time.time() - issued_at) < 600


async def exchange_code_for_tokens(code: str) -> TokenData:
    """Exchange an authorization code for access + refresh tokens."""
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.linkedin_redirect_uri,
        "client_id": settings.linkedin_client_id,
        "client_secret": settings.linkedin_client_secret,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            TOKEN_URL,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        data = resp.json()

    tokens = TokenData(**data, obtained_at=time.time())
    _save_tokens(tokens)
    return tokens


async def refresh_access_token() -> TokenData:
    """Use the stored refresh token to obtain a new access token."""
    stored = load_tokens()
    if not stored or not stored.refresh_token:
        raise ValueError("No refresh token available. Re-authenticate via /auth/start.")

    payload = {
        "grant_type": "refresh_token",
        "refresh_token": stored.refresh_token,
        "client_id": settings.linkedin_client_id,
        "client_secret": settings.linkedin_client_secret,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            TOKEN_URL,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        data = resp.json()

    tokens = TokenData(**data, obtained_at=time.time())
    _save_tokens(tokens)
    return tokens


def load_tokens() -> TokenData | None:
    """Load persisted tokens from disk."""
    if not TOKENS_FILE.exists():
        return None
    try:
        raw = json.loads(TOKENS_FILE.read_text())
        return TokenData(**raw)
    except Exception:
        logger.warning("Failed to load tokens from %s", TOKENS_FILE)
        return None


def is_token_expired(tokens: TokenData | None = None) -> bool:
    tokens = tokens or load_tokens()
    if tokens is None:
        return True
    elapsed = time.time() - tokens.obtained_at
    return elapsed >= (tokens.expires_in - 60)


def clear_tokens() -> None:
    if TOKENS_FILE.exists():
        TOKENS_FILE.unlink()


def _save_tokens(tokens: TokenData) -> None:
    TOKENS_FILE.write_text(json.dumps(tokens.model_dump(), indent=2))
    logger.info("Tokens persisted to %s", TOKENS_FILE)


def _cleanup_expired_states() -> None:
    now = time.time()
    expired = [s for s, t in _pending_states.items() if (now - t) >= 600]
    for s in expired:
        _pending_states.pop(s, None)
