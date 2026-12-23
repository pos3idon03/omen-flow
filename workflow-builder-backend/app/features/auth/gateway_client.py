"""Questions to the auth-gateway that only the backend may ask, with ``AUTH_SERVICE_KEY``."""

from typing import Any

import httpx

from app.utils.config import get_auth_gateway_url, get_env


class GatewayError(Exception):
    """The gateway gave no answer. The text says why and is safe to log: it never holds the key."""


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=5, follow_redirects=False)


async def ask(method: str, path: str, json: Any = None) -> bytes:
    """The body of the answer. ``GatewayError`` when there is none."""
    key = get_env("AUTH_SERVICE_KEY").strip()
    if not key:
        raise GatewayError("AUTH_SERVICE_KEY is not set")
    try:
        async with _client() as client:
            response = await client.request(
                method, f"{get_auth_gateway_url()}/internal/{path}", json=json, headers={"X-Service-Key": key},
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise GatewayError(f"the gateway answered {exc.response.status_code}") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:  # its text can hold the key
        raise GatewayError(f"error={type(exc).__name__}") from None
    return response.content
