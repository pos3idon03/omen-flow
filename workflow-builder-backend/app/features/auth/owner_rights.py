"""What the owner of a personal bot may do now.

Nobody is signed in when a message arrives, so the auth-gateway is asked, again for every
decision. Its answer becomes an ``AuthContext``, so a bot follows the same rule as the app.
"""

from typing import Any
from urllib.parse import quote

import httpx
from pydantic import BaseModel

from app.features.auth.context import AuthContext
from app.features.auth.settings import enforce_auth
from app.utils.config import get_auth_gateway_url, get_env
from app.utils.errors import RightsNotCheckedError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class _WorkflowRight(BaseModel):
    workflow_id: str
    access_level: str


class _Rights(BaseModel):
    platform_role: str | None
    workflow_access: list[_WorkflowRight]


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=5, follow_redirects=False)


async def of_channel(channel: dict[str, Any]) -> AuthContext:
    """What a message to this bot may start. Nobody's rights limit a shared bot.

    ``RightsNotCheckedError`` when the gateway gives no clear answer.
    """
    if channel.get("user_id") is None:
        return AuthContext(unrestricted=True)
    if not enforce_auth():
        return AuthContext.dev_unrestricted()
    return await _ask_gateway(str(channel["user_id"]))


async def _ask_gateway(user_id: str) -> AuthContext:
    key = get_env("AUTH_SERVICE_KEY").strip()
    if not key:
        logger.error("Rights not checked: AUTH_SERVICE_KEY is not set, so personal bots start nothing")
        raise RightsNotCheckedError()
    try:
        async with _client() as client:
            response = await client.get(
                f"{get_auth_gateway_url()}/internal/users/{quote(user_id, safe='')}/rights",
                headers={"X-Service-Key": key},
            )
        response.raise_for_status()
        rights = _Rights.model_validate_json(response.content)
    except httpx.HTTPStatusError as exc:
        logger.error("Rights not checked: the gateway answered %s", exc.response.status_code)
        raise RightsNotCheckedError() from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:  # its text can hold the key
        logger.error("Rights not checked: error=%s", type(exc).__name__)
        raise RightsNotCheckedError() from None
    return AuthContext.from_claims({"sub": user_id, **rights.model_dump()})
