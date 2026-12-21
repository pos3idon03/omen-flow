"""Connecting a person's account to an MCP tool: where the server signs in, which client the app is there, and the code
exchange. The MCP library has the pieces of the protocol; the steps and what is kept are ours.

Every request goes through ``checked_client`` and ``check_service_url``: the metadata of a server names further addresses,
and none of them may lead into the app's own network. The endpoints that receive secrets must use https.
"""

import contextlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

import httpx
from mcp.client.auth import OAuthFlowError, OAuthRegistrationError, OAuthTokenError
from mcp.client.auth.oauth2 import PKCEParameters
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_client_registration_request,
    create_oauth_metadata_request,
    extract_resource_metadata_from_www_auth,
    extract_scope_from_www_auth,
    get_client_metadata_scopes,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    handle_registration_response,
    handle_token_response_scopes,
    issuers_match,
    validate_metadata_issuer,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthMetadata, OAuthToken

from app.dal import tool_dal, tool_oauth_dal
from app.features.queue.redis_pool import redis_manager
from app.features.tools.connection import address
from app.models.enums import AuthMethod
from app.utils.config import get_env
from app.utils.errors import ToolNotFoundError, WorkflowBuilderError
from app.utils.url_validator import check_secure_url, check_service_url, checked_client

STATE_PREFIX = "tool_oauth_state:"
STATE_SECONDS = 600
SIGN_IN_GONE = "This sign-in has expired, was already used, or was started by somebody else. Please connect again."
_TIMEOUT = httpx.Timeout(15.0)


class TokenRefusedError(WorkflowBuilderError):
    """The token endpoint said no: to a code, or to a refresh token."""

    def __init__(self, said: str) -> None:
        super().__init__(f"The sign-in server refused: {said}", status_code=400)


def redirect_uris() -> dict[str, str]:
    """Where a provider sends the browser back: the callback page of each frontend."""
    return {
        "builder": f"{address(get_env('FRONTEND_URL', 'http://localhost:3000'))}/oauth/callback",
        "chat": f"{address(get_env('CHAT_FRONTEND_URL', 'http://localhost:3001'))}/oauth/callback",
    }


@dataclass(frozen=True)
class Found:
    """What the metadata of a server says about signing in."""

    meta: OAuthMetadata
    resource: str | None  # RFC 8707: the tokens are for this server only
    scopes: str | None
    sends_issuer: bool  # RFC 9207: the callback carries ``iss``, which must be this server's


def client() -> httpx.AsyncClient:
    return checked_client(timeout=_TIMEOUT)


async def _get(http: httpx.AsyncClient, url: str) -> httpx.Response:
    check_service_url(url)
    return await http.send(create_oauth_metadata_request(url))


async def discover(http: httpx.AsyncClient, url: str, scopes: str = "") -> Found:
    """Protected resource metadata (RFC 9728), then that of its authorization server (RFC 8414), whose issuer must match."""
    check_service_url(url)
    async with http.stream("GET", url, headers={"Accept": "text/event-stream"}) as probe:  # a stream: SSE never ends
        named, asked = extract_resource_metadata_from_www_auth(probe), extract_scope_from_www_auth(probe)
    resource = None
    for candidate in build_protected_resource_metadata_discovery_urls(named, url):
        if resource := await handle_protected_resource_response(await _get(http, candidate)):
            break
    issuer = str(resource.authorization_servers[0]) if resource else None
    meta = None
    if resource and not _covers(str(resource.resource), url):
        raise OAuthFlowError("The metadata of the server is for another address.")
    meta, sends_issuer = None, False
    for candidate in build_oauth_authorization_server_metadata_discovery_urls(issuer, url):
        response = await _get(http, candidate)
        found, meta = await handle_auth_metadata_response(response)
        if meta:  # the library's model leaves out what it does not know
            sends_issuer = response.json().get("authorization_response_iss_parameter_supported") is True
        if meta or not found:
            break
    if not meta:
        raise OAuthFlowError("The server names no OAuth sign-in: no authorization server metadata was found.")
    parts = urlsplit(url)
    validate_metadata_issuer(meta, issuer or f"{parts.scheme}://{parts.netloc}")
    for endpoint in (meta.authorization_endpoint, meta.token_endpoint, meta.registration_endpoint):
        if endpoint:
            check_secure_url(str(endpoint))
    return Found(
        meta=meta, resource=str(resource.resource) if resource else None,
        scopes=scopes.strip() or get_client_metadata_scopes(asked, resource, meta), sends_issuer=sends_issuer,
    )


def _covers(resource: str, url: str) -> bool:
    """Whether the resource is the MCP server, or a part of the site above it."""
    resource, url = address(resource), address(url)
    return url == resource or url.startswith(f"{resource}/")


async def client_of(http: httpx.AsyncClient, tool: dict[str, Any], found: Found) -> OAuthClientInformationFull:
    """The builder's client, else the one registered before, else one registered now (RFC 7591) for both callback pages."""
    if tool.get("oauth_client_id"):
        secret = tool.get("oauth_client_secret") or None
        return OAuthClientInformationFull(
            client_id=tool["oauth_client_id"], client_secret=secret, redirect_uris=None,
            token_endpoint_auth_method="client_secret_post" if secret else "none",
        )
    if tool.get("oauth_client"):
        return OAuthClientInformationFull.model_validate_json(tool["oauth_client"])
    # Two people who connect at once must not register two clients: the code of one would be for the other's.
    async with redis_manager.redis.lock(f"tool_oauth_register:{tool['id']}", timeout=30, blocking_timeout=30):
        saved = await tool_dal.get_tool(tool["id"]) or {}
        if saved.get("oauth_client"):
            return OAuthClientInformationFull.model_validate_json(saved["oauth_client"])
        if not found.meta.registration_endpoint:
            raise WorkflowBuilderError(
                "This server does not let apps register themselves. Please enter the client ID of an app that you "
                "registered there, and its secret if it has one.", status_code=422,
            )
        request = create_client_registration_request(
            found.meta, OAuthClientMetadata(redirect_uris=list(redirect_uris().values()), scope=found.scopes), tool["url"],
        )
        check_secure_url(str(request.url))
        registered = await handle_registration_response(await http.send(request))
        if registered.client_secret and not registered.token_endpoint_auth_method:
            registered.token_endpoint_auth_method = "client_secret_basic"  # the default of RFC 7591
        await tool_dal.update_tool(tool["id"], {"oauth_client": registered.model_dump_json(exclude_none=True)})
        return registered


async def request_token(
    http: httpx.AsyncClient, found: Found, info: OAuthClientInformationFull, data: dict[str, str],
) -> OAuthToken:
    url = str(found.meta.token_endpoint)
    check_secure_url(url)
    data = {**data, "client_id": info.client_id or "", **({"resource": found.resource} if found.resource else {})}
    auth = None
    if info.client_secret and info.token_endpoint_auth_method == "client_secret_basic":
        auth = httpx.BasicAuth(info.client_id or "", info.client_secret)
    elif info.client_secret:
        data["client_secret"] = info.client_secret
    response = await http.post(url, data=data, auth=auth)
    if response.status_code != 200:
        try:
            body = response.json()
            said = str(body.get("error_description") or body.get("error"))
        except Exception:
            said = f"HTTP {response.status_code}"
        raise TokenRefusedError(said[:300])
    return await handle_token_response_scopes(response)


async def store(tool_id: str, user_id: str, token: OAuthToken, refresh_token: str | None = None) -> dict[str, Any]:
    """Keep the tokens, encrypted. A refresh answer without a refresh token leaves the old one valid (RFC 6749 6)."""
    tokens = token.model_dump(exclude_none=True, exclude={"expires_in"})
    if refresh_token and "refresh_token" not in tokens:
        tokens["refresh_token"] = refresh_token
    expires_at = (datetime.now(UTC) + timedelta(seconds=token.expires_in)).isoformat() if token.expires_in else None
    await tool_oauth_dal.save_connection(tool_id, user_id, tokens, expires_at)
    return {"tool_id": tool_id, "user_id": user_id, "tokens": tokens, "expires_at": expires_at}


@contextlib.asynccontextmanager
async def readable_errors() -> AsyncIterator[None]:
    """What went wrong with the server, for the person who connects. Our own refusals pass as they are."""
    try:
        yield
    except WorkflowBuilderError:
        raise
    except (OAuthFlowError, OAuthRegistrationError, OAuthTokenError) as exc:
        raise WorkflowBuilderError(f"OAuth with this server failed: {exc}", status_code=502) from None
    except httpx.HTTPError as exc:
        raise WorkflowBuilderError(f"The server could not be reached: {exc}", status_code=502) from None


async def oauth_tool(tool_id: str) -> dict[str, Any]:
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)
    if tool.get("auth_method") != AuthMethod.OAUTH or not address(tool.get("url")):
        raise WorkflowBuilderError("This tool does not sign in with OAuth.", status_code=400)
    return tool


async def start(tool_id: str, user_id: str, app: str) -> str:
    """The address where the browser signs in. The state, with the PKCE verifier, waits in Redis for ``finish``.

    It also holds where the tool and its token endpoint were: a sign-in for one server must not end at another.
    """
    if not tool_oauth_dal.is_account_id(user_id):
        raise WorkflowBuilderError("Only a signed-in account of this app can connect an account to a tool.", status_code=400)
    tool = await oauth_tool(tool_id)
    redirect_uri = redirect_uris()[app]
    async with readable_errors(), client() as http:
        found = await discover(http, tool["url"], tool.get("oauth_scopes") or "")
        info = await client_of(http, tool, found)
    pkce = PKCEParameters.generate()
    state = secrets.token_urlsafe(32)
    await redis_manager.redis.set(f"{STATE_PREFIX}{state}", json.dumps({
        "tool_id": tool["id"], "user_id": user_id, "app": app, "verifier": pkce.code_verifier, "redirect_uri": redirect_uri,
        "url": address(tool["url"]), "token_endpoint": str(found.meta.token_endpoint),
    }), ex=STATE_SECONDS)
    params = {
        "response_type": "code", "client_id": info.client_id or "", "redirect_uri": redirect_uri, "state": state,
        "code_challenge": pkce.code_challenge, "code_challenge_method": "S256",
        **({"scope": found.scopes} if found.scopes else {}), **({"resource": found.resource} if found.resource else {}),
    }
    return str(httpx.URL(str(found.meta.authorization_endpoint)).copy_merge_params(params))


async def finish(
    state: str, user_id: str, code: str | None, error: str | None, iss: str | None = None,
) -> dict[str, str]:
    """Exchange the code for tokens of this person. A state is used once, and only by whoever started it.

    Another person's attempt leaves it for its owner. ``iss`` is what the callback had (RFC 9207).
    """
    key = f"{STATE_PREFIX}{state}"
    raw = await redis_manager.redis.get(key)
    saved = json.loads(raw) if raw else None
    if not saved or saved["user_id"] != user_id or not await redis_manager.redis.delete(key):
        raise WorkflowBuilderError(SIGN_IN_GONE, status_code=400)
    if error or not code:
        raise WorkflowBuilderError(f"The sign-in was not completed: {error or 'no code was given'}.", status_code=400)
    tool = await oauth_tool(saved["tool_id"])
    async with readable_errors(), client() as http:
        found = await discover(http, tool["url"], tool.get("oauth_scopes") or "")
        if (address(tool["url"]), str(found.meta.token_endpoint)) != (saved["url"], saved["token_endpoint"]):
            raise WorkflowBuilderError(
                "The tool or its sign-in server changed during the sign-in. Please connect again.", status_code=400,
            )
        if (found.sends_issuer or iss) and not issuers_match(iss or "", str(found.meta.issuer)):
            raise WorkflowBuilderError("The sign-in came back from another server. Please connect again.", status_code=400)
        info = await client_of(http, tool, found)
        token = await request_token(http, found, info, {
            "grant_type": "authorization_code", "code": code, "redirect_uri": saved["redirect_uri"],
            "code_verifier": saved["verifier"],
        })
    await store(tool["id"], user_id, token)
    return {"tool_id": str(tool["id"]), "tool_name": tool.get("name") or ""}


async def connections_of(user_id: str) -> list[dict[str, Any]]:
    """One row per OAuth tool: whether this person has connected an account to it, and until when."""
    mine = {str(c["tool_id"]): c for c in await tool_oauth_dal.list_for_user(user_id)}
    return [
        {"tool_id": str(row["id"]), "tool_name": row.get("name") or "", "connected": str(row["id"]) in mine,
         "expires_at": (mine.get(str(row["id"])) or {}).get("expires_at")}
        for row in await tool_dal.list_tools() if row.get("auth_method") == AuthMethod.OAUTH
    ]
