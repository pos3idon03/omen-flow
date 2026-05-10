"""Token refresh helpers for per-user OAuth credentials.

Mirrors ``oauth_token_manager`` and ``o365_account`` but persists refreshed
tokens back to ``user_oauth_tokens`` instead of ``tools``.
"""

import asyncio
import json
from typing import Any

from O365.utils.token import BaseTokenBackend

from app.dal import user_oauth_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)


# ── Google ──────────────────────────────────────────────────────────────

def _serialize_google(credentials: Any) -> str:
    return json.dumps({
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or []),
    })


async def get_valid_user_google_credentials(
    user_id: str,
    source_tool: str,
    scopes: list[str],
) -> Any:
    """Load user Google credentials, refresh if expired, persist back."""
    from google.oauth2.credentials import Credentials

    row = await user_oauth_dal.get_user_token(user_id, source_tool)
    if not row:
        return None

    token_data = json.loads(row["token_data"])
    credentials = Credentials.from_authorized_user_info(token_data, scopes=scopes)

    if credentials.expired and credentials.refresh_token:
        from google.auth.transport.requests import Request

        await asyncio.to_thread(credentials.refresh, Request())
        updated = _serialize_google(credentials)
        await user_oauth_dal.upsert_user_token(user_id, source_tool, updated)
        logger.info("Refreshed user Google token for user=%s source_tool=%s", user_id, source_tool)

    return credentials


# ── O365 ────────────────────────────────────────────────────────────────

class _UserTokenBackend(BaseTokenBackend):
    """O365 token backend that persists refreshed tokens to user_oauth_tokens."""

    def __init__(
        self,
        token_dict: dict[str, Any],
        *,
        user_id: str,
        client_id: str = "",
        client_secret: str = "",
    ) -> None:
        super().__init__()
        self.token = token_dict
        self._user_id = user_id
        self._client_id = client_id
        self._client_secret = client_secret

    def load_token(self) -> bool:
        return self.token is not None

    def save_token(self) -> bool:
        if not self._user_id or not self.token:
            return True
        persisted = {
            "access_token": self.token.get("access_token", ""),
            "refresh_token": self.token.get("refresh_token", ""),
            "token_type": self.token.get("token_type", "Bearer"),
            "expires_in": self.token.get("expires_in", 3600),
            "scope": self.token.get("scope", ""),
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(
                user_oauth_dal.upsert_user_token(
                    self._user_id, "o365_toolkit", json.dumps(persisted),
                )
            )
            logger.info("Scheduled user O365 token persistence for user=%s", self._user_id)
        except RuntimeError:
            logger.warning("No running event loop — skipped user O365 token persistence")
        return True

    def delete_token(self) -> bool:
        return False

    def check_token(self) -> bool:
        return self.token is not None

    def should_refresh_token(self, con: Any = None) -> bool:
        return True

    def get_token(self) -> dict[str, Any]:
        return self.token


async def build_user_o365_account(user_id: str) -> Any | None:
    """Create an O365 Account from the user's stored token, or None."""
    from O365 import Account

    row = await user_oauth_dal.get_user_token(user_id, "o365_toolkit")
    if not row:
        return None

    token_data = json.loads(row["token_data"])
    client_id = token_data["client_id"]
    client_secret = token_data["client_secret"]

    token_dict = {
        "token_type": token_data.get("token_type", "Bearer"),
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token", ""),
        "expires_in": token_data.get("expires_in", 3600),
        "scope": token_data.get("scope", ""),
    }

    backend = _UserTokenBackend(
        token_dict,
        user_id=user_id,
        client_id=client_id,
        client_secret=client_secret,
    )
    return Account((client_id, client_secret), token_backend=backend)


# ── GitHub (simple bearer extraction) ────────────────────────────────────

async def get_user_github_token(user_id: str) -> str | None:
    row = await user_oauth_dal.get_user_token(user_id, "github_toolkit")
    if not row:
        return None
    data = json.loads(row["token_data"])
    return data.get("access_token", "") or None
