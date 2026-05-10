"""Shared helper for creating authenticated O365 Account objects from stored tokens."""

import asyncio
import json
from typing import Any

from O365.utils.token import BaseTokenBackend

from app.dal import tool_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)


class _PreloadedTokenBackend(BaseTokenBackend):
    """Token backend that serves a pre-existing token to the O365 library.

    Inherits from ``BaseTokenBackend`` so the O365 ``Account`` constructor
    accepts it as a valid backend.  When *tool_id* is provided, refreshed
    tokens are persisted back to the database.
    """

    def __init__(
        self,
        token_dict: dict[str, Any],
        *,
        tool_id: str | None = None,
        client_id: str = "",
        client_secret: str = "",
    ) -> None:
        super().__init__()
        self.token = token_dict
        self._tool_id = tool_id
        self._client_id = client_id
        self._client_secret = client_secret

    def load_token(self) -> bool:
        return self.token is not None

    def save_token(self) -> bool:
        if not self._tool_id or not self.token:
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
                tool_dal.update_tool(self._tool_id, {"api_key": json.dumps(persisted)})
            )
            logger.info("Scheduled O365 token persistence for tool '%s'", self._tool_id)
        except RuntimeError:
            logger.warning("No running event loop — skipped O365 token persistence for tool '%s'", self._tool_id)

        return True

    def delete_token(self) -> bool:
        return False

    def check_token(self) -> bool:
        return self.token is not None

    def should_refresh_token(self, con: Any = None) -> bool:
        return True

    def get_token(self) -> dict[str, Any]:
        return self.token


def build_account_from_token(token_json: str, *, tool_id: str | None = None) -> Any:
    """Create an O365 Account pre-loaded with the given OAuth token.

    The token JSON must contain at least: access_token, client_id, client_secret.
    When *tool_id* is provided, refreshed tokens are persisted back to the DB.
    """
    from O365 import Account

    token_data = json.loads(token_json)
    client_id = token_data["client_id"]
    client_secret = token_data["client_secret"]
    credentials = (client_id, client_secret)

    token_dict = {
        "token_type": token_data.get("token_type", "Bearer"),
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token", ""),
        "expires_in": token_data.get("expires_in", 3600),
        "scope": token_data.get("scope", ""),
    }

    token_backend = _PreloadedTokenBackend(
        token_dict,
        tool_id=tool_id,
        client_id=client_id,
        client_secret=client_secret,
    )

    account = Account(credentials, token_backend=token_backend)

    return account
