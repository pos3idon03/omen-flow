"""Async HTTP client for the Nango proxy.

All Google Calendar (and future Nango-backed) tools route API calls through
this client, which adds the required ``Authorization``, ``Connection-Id``,
and ``Provider-Config-Key`` headers automatically.
"""

import os
from typing import Any

import httpx

from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_NANGO_URL = "http://nango-server:3003"
_TIMEOUT = 30.0


class NangoAPIError(RuntimeError):
    """Raised when the downstream API returns a non-2xx response via Nango.

    Captures the HTTP status code and the response body so callers (and
    tool-using LLMs) can see the actual error details instead of just
    a generic ``400 Bad Request`` message.
    """

    def __init__(self, status_code: int, body: str, url: str) -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        super().__init__(
            f"Nango proxy error {status_code} for {url}: {body}"
        )


def _raise_for_status(resp: httpx.Response) -> None:
    """Like ``resp.raise_for_status()`` but includes the response body."""
    if resp.is_success:
        return
    body = resp.text[:2000]
    raise NangoAPIError(resp.status_code, body, str(resp.url))


def _get_server_url() -> str:
    return os.environ.get("NANGO_SERVER_URL", _DEFAULT_NANGO_URL).rstrip("/")


def _get_secret_key() -> str:
    key = os.environ.get("NANGO_SECRET_KEY", "")
    if not key:
        raise RuntimeError("NANGO_SECRET_KEY environment variable is not set")
    return key


def _build_headers(connection_id: str, provider_config_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_get_secret_key()}",
        "Connection-Id": connection_id,
        "Provider-Config-Key": provider_config_key,
    }


class NangoProxyClient:
    """Thin wrapper around ``httpx.AsyncClient`` for Nango proxy calls.

    *connection_id* is required and must be supplied explicitly.  It is
    looked up from the ``user_nango_connections`` table at load time
    (see ``tool_manager`` and ``nango_auth``).
    """

    def __init__(
        self,
        provider_config_key: str,
        connection_id: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if not connection_id:
            raise ValueError(
                "connection_id is required for NangoProxyClient "
                f"(provider={provider_config_key})"
            )
        self.connection_id = connection_id
        self.provider_config_key = provider_config_key
        self._base_url = _get_server_url()
        self._headers = _build_headers(self.connection_id, provider_config_key)
        if extra_headers:
            self._headers.update(extra_headers)

    def _url(self, path: str) -> str:
        return f"{self._base_url}/proxy/{path.lstrip('/')}"

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                self._url(path),
                headers=self._headers,
                params=params,
            )
            _raise_for_status(resp)
            return resp.json()

    async def get_text(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> str:
        """GET that returns the response body as plain text.

        Useful for API endpoints that return non-JSON content such as
        Google Drive file exports or media downloads.
        """
        async with httpx.AsyncClient(timeout=timeout or _TIMEOUT) as client:
            resp = await client.get(
                self._url(path),
                headers=self._headers,
                params=params,
            )
            _raise_for_status(resp)
            return resp.text

    async def post(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                self._url(path),
                headers=self._headers,
                json=json_body,
                params=params,
            )
            _raise_for_status(resp)
            return resp.json()

    async def put(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.put(
                self._url(path),
                headers=self._headers,
                json=json_body,
                params=params,
            )
            _raise_for_status(resp)
            return resp.json()

    async def patch(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.patch(
                self._url(path),
                headers=self._headers,
                json=json_body,
                params=params,
            )
            _raise_for_status(resp)
            return resp.json()

    async def post_raw(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """POST that returns the raw ``httpx.Response`` (headers + body).

        Useful when the caller needs response headers (e.g. LinkedIn's
        ``x-restli-id``) or status codes beyond the JSON body.
        """
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                self._url(path),
                headers=self._headers,
                json=json_body,
                params=params,
            )
            _raise_for_status(resp)
            return resp

    async def delete(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.delete(
                self._url(path),
                headers=self._headers,
                params=params,
            )
            _raise_for_status(resp)
            if resp.status_code == 204 or not resp.content:
                return None
            return resp.json()

    async def _fetch_connection(self) -> dict:
        """Fetch the full Nango connection record."""
        base_url = self._base_url
        secret = _get_secret_key()
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{base_url}/connection/{self.connection_id}",
                headers={"Authorization": f"Bearer {secret}"},
                params={"provider_config_key": self.provider_config_key},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_access_token(self) -> str:
        """Retrieve the raw OAuth access token from the Nango API.

        Calls ``GET /connection/{connectionId}`` to fetch the full
        connection record, then extracts the access token from the
        ``credentials`` field.  Needed for direct API calls that
        bypass the Nango proxy (e.g. LinkedIn binary image uploads).
        """
        data = await self._fetch_connection()
        credentials = data.get("credentials", {})
        token = credentials.get("access_token", "")
        if not token:
            raise RuntimeError(
                f"No access_token in Nango connection {self.connection_id}"
            )
        return token

    async def get_api_key(self) -> str:
        """Retrieve the API key credential (e.g. Telegram bot token).

        For API-key-based integrations Nango stores the key under
        ``credentials.apiKey``.
        """
        data = await self._fetch_connection()
        credentials = data.get("credentials", {})
        key = credentials.get("apiKey", "")
        if not key:
            raise RuntimeError(
                f"No apiKey in Nango connection {self.connection_id}"
            )
        return key
