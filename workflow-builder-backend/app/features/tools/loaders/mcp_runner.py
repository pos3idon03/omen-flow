"""The client of the ``mcp-runner`` service, which starts the MCP servers that are a command (uvx, npx).

A server is registered there and then spoken to over streamable HTTP. The service forgets its servers when it
restarts. It is one of our own, so neither the check of addresses nor an outside proxy stands in between.
"""

import json
from typing import Any

import httpx

from app.features.auth.settings import enforce_auth, get_jwt_secret
from app.features.channels.channel_secrets import scrub
from app.utils.config import get_env
from app.utils.logger import get_logger

logger = get_logger(__name__)

_START_SECONDS = 150.0  # the service waits up to 120 for a server that it has to download first
_HOW_TO_TURN_ON = (
    "Whoever runs the app has to start it with the profile 'mcp-runner' and set MCP_RUNNER_API_KEY."
)
PUBLIC_JWT_SECRET = "b4lt4k0s-d3v-jwt-s3cr3t-k3y-ch4ng3-1n-pr0d"  # the default in docker-compose.yml
_NOT_SAFE = (
    "MCP servers that are started by a command do not run while the sign-in of this app is open: such a server could make "
    "itself an administrator. Whoever runs the app has to set an own JWT_SECRET in the root .env (openssl rand -hex 32) "
    "and leave ENFORCE_AUTH on. Everybody then has to sign in again."
)


class RunnerError(ConnectionError):
    """The service did not start a server. The text is for people and has no secrets. ``final``: no use in trying again."""

    def __init__(self, message: str, *, final: bool = False) -> None:
        super().__init__(message)
        self.final = final


class ServerForgottenError(ConnectionError):
    """The service does not know this server, so it passed the request on to nobody."""


def _base() -> str:
    return get_env("MCP_RUNNER_URL", "").strip().rstrip("/") or "http://mcp-runner:8028"


def _headers() -> dict[str, str]:
    # The service shares a network with this one, so a package could call our API with a token that it signs itself.
    if not enforce_auth() or get_jwt_secret() in ("", PUBLIC_JWT_SECRET):
        raise RunnerError(_NOT_SAFE, final=True)
    key = get_env("MCP_RUNNER_API_KEY").strip()
    if not key:
        raise RunnerError(f"The service that runs MCP servers by a command is not set up. {_HOW_TO_TURN_ON}", final=True)
    return {"x-mcp-runner-key": key}


async def _tell_forgotten(response: httpx.Response) -> None:
    """Marks the 404 that says that a call reached no tool. Any other one can come after the tool was run: the library
    sends more than the call, also a "tools/list" after it."""
    request = response.request
    if response.status_code == 404 and request.method == "POST" and json.loads(request.content).get("method") in (
        "initialize", "tools/call",
    ):
        raise ServerForgottenError("The service that runs MCP servers does not know this server.")


def _client(
    headers: dict[str, str] | None = None, timeout: httpx.Timeout | None = None, auth: httpx.Auth | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=headers, timeout=timeout, auth=auth, trust_env=False, event_hooks={"response": [_tell_forgotten]},
    )


def was_forgotten(exc: BaseException) -> bool:
    """Also inside the groups that the MCP library raises."""
    if isinstance(exc, BaseExceptionGroup):
        return exc.subgroup(ServerForgottenError) is not None
    return isinstance(exc, ServerForgottenError)


def _detail(response: httpx.Response) -> str:
    """What the service says itself. A list of wrong fields is left out, as it can repeat what was sent."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return ""
    return detail if isinstance(detail, str) else ""


async def register(command: str, args: list[str], env: dict[str, str], secrets: tuple[str, ...]) -> dict[str, Any]:
    """Have the service start this server, unless it runs already, and return the connection to it."""
    headers, base = _headers(), _base()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(_START_SECONDS, connect=10), trust_env=False) as client:
            response = await client.put(f"{base}/servers", headers=headers, json={"command": command, "args": args, "env": env})
    except httpx.ReadTimeout:
        raise RunnerError("The MCP server did not start in time.", final=True) from None
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        logger.warning("mcp-runner not reached: %s", type(exc).__name__)
        raise RunnerError(f"The service that runs MCP servers by a command cannot be reached. {_HOW_TO_TURN_ON}") from None

    status = response.status_code
    if status == 403:
        raise RunnerError("The service that runs MCP servers refused the key: MCP_RUNNER_API_KEY must be the same there and here.", final=True)
    if status != 200:
        said = scrub(_detail(response), *secrets) or f"The service that runs MCP servers answered with status {status}."
        raise RunnerError(f"The MCP server was not started. {said}", final=400 <= status < 500 or status == 504)  # 504: it did not start in time
    return {
        "url": f"{base}/servers/{response.json()['id']}/mcp", "transport": "streamable_http", "headers": headers,
        "httpx_client_factory": _client,
    }
