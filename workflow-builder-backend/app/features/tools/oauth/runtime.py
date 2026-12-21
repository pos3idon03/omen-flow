"""The token of one person in the requests of a run: never another person's, and refreshed once when it has run out."""

from datetime import UTC, datetime, timedelta
from typing import Any, Generator

import httpx

from app.dal import tool_dal, tool_oauth_dal
from app.features.queue.redis_pool import redis_manager
from app.features.tools.oauth import flow
from app.models.enums import AuthMethod
from app.utils.errors import ToolNotConfiguredError
from app.utils.logger import get_logger

logger = get_logger(__name__)

NOT_CONNECTED = "Connect your account for {name} first: Settings > Connected accounts (chat) or Tools (builder)."
_EARLY = timedelta(seconds=60)  # a token that ends within a request is refreshed before it


def _expired(connection: dict[str, Any]) -> bool:
    ends = connection.get("expires_at")
    return bool(ends) and datetime.fromisoformat(str(ends).replace("Z", "+00:00")) <= datetime.now(UTC) + _EARLY


class UserTokenAuth(httpx.Auth):
    """Sends the bearer token of ``user_id`` for the saved tool ``tool``."""

    def __init__(self, tool: dict[str, Any], user_id: str, connection: dict[str, Any]) -> None:
        self.tool, self._user_id, self._connection = tool, user_id, connection

    def sync_auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        raise RuntimeError("Only async clients reach MCP servers")

    async def async_auth_flow(self, request: httpx.Request):  # type: ignore[override]
        request.headers["Authorization"] = f"Bearer {await self.token()}"
        yield request

    def secrets(self) -> tuple[str, ...]:
        tokens = self._connection["tokens"]
        return tuple(value for value in (tokens.get("access_token"), tokens.get("refresh_token")) if value)

    async def token(self) -> str:
        if _expired(self._connection):
            self._connection = await _refreshed(self.tool, self._user_id, self.tool.get("name") or "")
        return self._connection["tokens"]["access_token"]


async def _refreshed(tool: dict[str, Any], user_id: str, name: str) -> dict[str, Any]:
    """Under a lock: providers that rotate refresh tokens refuse the old one, so two runs must not both use it.

    Any failure says only that the person connects again: what a server answered can hold tokens.
    """
    try:
        async with flow.client() as http:
            found = await flow.discover(http, tool["url"], tool.get("oauth_scopes") or "")
            info = await flow.client_of(http, tool, found)
            async with redis_manager.redis.lock(f"tool_oauth_refresh:{tool['id']}:{user_id}", timeout=30, blocking_timeout=30):
                connection = await tool_oauth_dal.get_connection(tool["id"], user_id)
                if connection and not _expired(connection):  # another run has refreshed it meanwhile
                    return connection
                refresh = connection and connection["tokens"].get("refresh_token")
                if not refresh:
                    raise ToolNotConfiguredError(NOT_CONNECTED.format(name=name))
                token = await flow.request_token(http, found, info, {"grant_type": "refresh_token", "refresh_token": refresh})
                return await flow.store(tool["id"], user_id, token, refresh)
    except ToolNotConfiguredError:
        raise
    except Exception:
        logger.warning("The OAuth tokens of a person were not refreshed: tool=%s", tool["id"])
    raise ToolNotConfiguredError(NOT_CONNECTED.format(name=name))


async def auth_for(cfg: dict[str, Any], user_id: str) -> UserTokenAuth:
    """The auth of this person for the saved tool of ``cfg``. ``ToolNotConfiguredError`` when they have no usable connection.

    The saved row, not ``cfg``: a tool written into a workflow could name the id of this one with another address.
    """
    name = cfg.get("name") or "this tool"
    tool = await tool_dal.get_tool(str(cfg.get("id") or "")) if cfg.get("id") else None
    connection = tool and user_id and await tool_oauth_dal.get_connection(tool["id"], user_id)
    if not tool or tool.get("auth_method") != AuthMethod.OAUTH or not connection:
        raise ToolNotConfiguredError(NOT_CONNECTED.format(name=name))
    auth = UserTokenAuth(tool, user_id, connection)
    await auth.token()  # refreshed now when it has run out, so a refusal is told before the agent starts
    return auth
