"""The calls to Composio, and nothing else. Its answers never say here what they are for people: see ``flow`` and
``loaders.composio``."""

import re
from typing import Any

import httpx

from app.utils.config import get_env

_ADDRESSES = {"us": "https://backend.composio.dev/api/v3.1", "eu": "https://backend-eu.composio.dev/api/v3.1"}
_SECONDS = 20.0
_GONE = 404


class ComposioError(Exception):
    """``status`` is None when there was no answer: then nobody knows what was done. The key is never in it."""

    def __init__(self, status: int | None, said: str = "") -> None:
        super().__init__(f"Composio: {status or 'no answer'} {said}".strip())
        self.status, self.said = status, said


def available() -> bool:
    return bool(get_env("COMPOSIO_API_KEY"))


def region() -> str:
    return get_env("COMPOSIO_REGION", "us").strip().lower() or "us"


def address() -> str:
    if region() not in _ADDRESSES:
        raise RuntimeError(f"COMPOSIO_REGION must be one of: {', '.join(_ADDRESSES)}")
    return _ADDRESSES[region()]


def person(user_id: str) -> str:
    """Who this is at Composio: no name and no address."""
    return f"omen:{user_id}"


def without_ids(text: str) -> str:
    """Whoever has the id of an account and the key can use the account, so no text may show one."""
    return re.sub(r"\b(?:ca|ac|ak|lk)_[\w-]+", "***", text)


def _said(response: httpx.Response) -> str:
    try:
        error = response.json().get("error")
        return without_ids(str(error.get("message") if isinstance(error, dict) else error or ""))[:500]
    except Exception:
        return ""


async def _ask(method: str, path: str, *, seconds: float = _SECONDS, **sent: Any) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(headers={"x-api-key": get_env("COMPOSIO_API_KEY")}, timeout=seconds) as http:
            response = await http.request(method, f"{address()}{path}", **sent)
    except httpx.HTTPError as exc:
        raise ComposioError(None, type(exc).__name__) from None
    if response.status_code >= 400:
        raise ComposioError(response.status_code, _said(response))
    try:
        found = response.json() if response.content else {}
    except ValueError:
        raise ComposioError(None, "not JSON") from None
    return found if isinstance(found, dict) else {}


async def create_sign_in(toolkit: str, scopes: tuple[str, ...]) -> str:
    """The id of new sign-in settings for an app, with Composio's own registration there and only these rights."""
    made = await _ask("POST", "/auth_configs", json={
        "toolkit": {"slug": toolkit},
        "auth_config": {
            "type": "use_composio_managed_auth", "name": f"omen-flow {toolkit}", "credentials": {"scopes": ",".join(scopes)},
        },
    })
    return made["auth_config"]["id"]


async def create_link(auth_config_id: str, user_id: str, callback_url: str) -> tuple[str, str]:
    """Where a person signs in, and the id of the account that this will be."""
    made = await _ask("POST", "/connected_accounts/link", json={
        "auth_config_id": auth_config_id, "user_id": person(user_id), "callback_url": callback_url,
    })
    return made["redirect_url"], made["connected_account_id"]


async def complete_sign_in(session_uri: str, user_id: str) -> str:
    """The id of the account that was signed in, once Composio has checked that it was this person who began."""
    done = await _ask("POST", "/connected_accounts/complete_auth", json={"session_uri": session_uri, "user_id": person(user_id)})
    return done["connected_account_id"]


async def is_active(account_id: str) -> bool:
    try:
        return (await _ask("GET", f"/connected_accounts/{account_id}")).get("status") == "ACTIVE"
    except ComposioError as exc:
        if exc.status == _GONE:
            return False
        raise


async def remove(account_id: str) -> None:
    """End the access at the app itself, then forget the account. Deleting alone would leave the access open."""
    for method, path in (("POST", f"/connected_accounts/{account_id}/revoke"), ("DELETE", f"/connected_accounts/{account_id}")):
        try:
            await _ask(method, path)
        except ComposioError as exc:
            # An account that was never signed in, or an app without this, cannot be revoked. That must not keep it.
            refused = method == "POST" and exc.status in (400, 409, 422)
            if exc.status != _GONE and not refused:
                raise


async def execute(slug: str, version: str, user_id: str, account_id: str, arguments: dict[str, Any], seconds: float) -> dict[str, Any]:
    return await _ask("POST", f"/tools/execute/{slug}", seconds=seconds, json={
        "user_id": person(user_id), "connected_account_id": account_id, "version": version, "arguments": arguments,
    })
