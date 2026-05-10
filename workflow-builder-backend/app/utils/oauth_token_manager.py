"""Centralized OAuth token refresh-on-use for Google and O365 providers.

Callers use ``get_valid_google_credentials`` instead of constructing
``google.oauth2.credentials.Credentials`` directly.  If the access token
has expired and a refresh token is available the credentials are
transparently refreshed and the new token is persisted back to the
database so subsequent loads start with a valid access token.
"""

import asyncio
import json
from typing import Any

from app.dal import tool_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _serialize_google_credentials(credentials: Any) -> str:
    return json.dumps({
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or []),
    })


async def get_valid_google_credentials(
    tool_id: str,
    token_json: str,
    scopes: list[str],
) -> Any:
    """Build Google ``Credentials`` from *token_json*, refreshing if expired.

    When the access token is refreshed the updated credentials are
    persisted back to the database via ``tool_dal.update_tool``.

    ``creds.refresh()`` is a synchronous blocking call so it is
    executed via ``asyncio.to_thread`` to avoid blocking the event loop.
    """
    from google.oauth2.credentials import Credentials

    token_data = json.loads(token_json)
    credentials = Credentials.from_authorized_user_info(token_data, scopes=scopes)

    if credentials.expired and credentials.refresh_token:
        from google.auth.transport.requests import Request

        await asyncio.to_thread(credentials.refresh, Request())
        updated_json = _serialize_google_credentials(credentials)
        await tool_dal.update_tool(tool_id, {"api_key": updated_json})
        logger.info("Refreshed and persisted Google token for tool '%s'", tool_id)

    return credentials
