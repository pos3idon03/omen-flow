"""Per-user OAuth flows for chat-frontend users.

Reuses the same OAuth client credentials (client_id / client_secret) as the
builder-side flows but stores tokens in ``user_oauth_tokens`` keyed by
``(user_id, source_tool)`` instead of on the ``tools`` row.
"""

import base64
import json
import os
from typing import Any
from urllib.parse import urlencode

import httpx

from app.dal import user_oauth_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

# ── Redirect-URI env vars (separate from builder) ──────────────────────

_O365_REDIRECT = lambda: os.environ.get(
    "O365_USER_OAUTH_REDIRECT_URI",
    os.environ.get("O365_OAUTH_REDIRECT_URI", ""),
)
_GITHUB_REDIRECT = lambda: os.environ.get(
    "GITHUB_USER_OAUTH_REDIRECT_URI",
    os.environ.get("GITHUB_OAUTH_REDIRECT_URI", ""),
)


# ── Shared state helpers ────────────────────────────────────────────────

def _encode_state(payload: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def _decode_state(state: str) -> dict[str, Any]:
    return json.loads(base64.urlsafe_b64decode(state.encode()))


# ═════════════════════════════════════════════════════════════════════════
# Microsoft O365
# ═════════════════════════════════════════════════════════════════════════

O365_SCOPES = [
    "https://graph.microsoft.com/Mail.ReadWrite",
    "https://graph.microsoft.com/Mail.Send",
    "https://graph.microsoft.com/Calendars.ReadWrite",
    "offline_access",
]
_O365_AUTHORIZE = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
_O365_TOKEN = "https://login.microsoftonline.com/common/oauth2/v2.0/token"


def build_o365_user_auth_url(user_id: str, frontend_origin: str) -> str:
    params = {
        "client_id": os.environ["O365_CLIENT_ID"],
        "response_type": "code",
        "redirect_uri": _O365_REDIRECT(),
        "scope": " ".join(O365_SCOPES),
        "state": _encode_state({
            "user_id": user_id,
            "origin": frontend_origin,
            "flow": "user",
        }),
        "response_mode": "query",
    }
    return f"{_O365_AUTHORIZE}?{urlencode(params)}"


async def handle_o365_user_callback(code: str, state: str) -> str:
    """Exchange code and persist. Returns origin."""
    payload = _decode_state(state)
    user_id = payload["user_id"]
    origin = payload["origin"]

    async with httpx.AsyncClient() as client:
        resp = await client.post(_O365_TOKEN, data={
            "client_id": os.environ["O365_CLIENT_ID"],
            "client_secret": os.environ["O365_CLIENT_SECRET"],
            "code": code,
            "redirect_uri": _O365_REDIRECT(),
            "grant_type": "authorization_code",
            "scope": " ".join(O365_SCOPES),
        })
        resp.raise_for_status()
        raw = resp.json()

    token_json = json.dumps({
        "access_token": raw["access_token"],
        "refresh_token": raw.get("refresh_token", ""),
        "token_type": raw.get("token_type", "Bearer"),
        "expires_in": raw.get("expires_in", 3600),
        "scope": raw.get("scope", ""),
        "client_id": os.environ["O365_CLIENT_ID"],
        "client_secret": os.environ["O365_CLIENT_SECRET"],
    })
    await user_oauth_dal.upsert_user_token(user_id, "o365_toolkit", token_json)
    logger.info("Stored user O365 OAuth token for user=%s", user_id)
    return origin


# ═════════════════════════════════════════════════════════════════════════
# GitHub
# ═════════════════════════════════════════════════════════════════════════

GITHUB_SCOPES = ["repo", "read:org", "read:packages"]
_GITHUB_AUTHORIZE = "https://github.com/login/oauth/authorize"
_GITHUB_TOKEN = "https://github.com/login/oauth/access_token"


def build_github_user_auth_url(user_id: str, frontend_origin: str) -> str:
    params = {
        "client_id": os.environ["GITHUB_CLIENT_ID"],
        "scope": " ".join(GITHUB_SCOPES),
        "redirect_uri": _GITHUB_REDIRECT(),
        "state": _encode_state({
            "user_id": user_id,
            "origin": frontend_origin,
            "flow": "user",
        }),
    }
    return f"{_GITHUB_AUTHORIZE}?{urlencode(params)}"


async def handle_github_user_callback(code: str, state: str) -> str:
    """Exchange code and persist. Returns origin."""
    payload = _decode_state(state)
    user_id = payload["user_id"]
    origin = payload["origin"]

    async with httpx.AsyncClient() as client:
        resp = await client.post(_GITHUB_TOKEN, data={
            "client_id": os.environ["GITHUB_CLIENT_ID"],
            "client_secret": os.environ["GITHUB_CLIENT_SECRET"],
            "code": code,
            "redirect_uri": _GITHUB_REDIRECT(),
        }, headers={"Accept": "application/json"})
        data = resp.json()
        if "error" in data:
            raise ValueError(data.get("error_description", data["error"]))

    token_json = json.dumps({
        "access_token": data["access_token"],
        "token_type": data.get("token_type", "bearer"),
        "scope": data.get("scope", ""),
    })
    await user_oauth_dal.upsert_user_token(user_id, "github_toolkit", token_json)
    logger.info("Stored user GitHub OAuth token for user=%s", user_id)
    return origin
