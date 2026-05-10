"""Async LinkedIn REST API client with automatic token refresh and rate-limit handling."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from .auth import is_token_expired, load_tokens, refresh_access_token
from .config import settings

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_BACKOFF_BASE = 1.0


class LinkedInAPIError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"LinkedIn API {status_code}: {detail}")


class LinkedInClient:
    """Thin async wrapper around the LinkedIn REST API."""

    def __init__(self) -> None:
        self._base = settings.linkedin_api_base_url.rstrip("/")
        self._version = settings.linkedin_api_version

    async def _get_access_token(self) -> str:
        tokens = load_tokens()
        if tokens is None:
            raise LinkedInAPIError(401, "Not authenticated. Complete OAuth via /auth/start first.")
        if is_token_expired(tokens):
            tokens = await refresh_access_token()
        return tokens.access_token

    def _build_headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "LinkedIn-Version": self._version,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        }

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an API request with retry logic for 401 (re-auth) and 429 (rate limit)."""
        token = await self._get_access_token()

        for attempt in range(_MAX_RETRIES):
            async with httpx.AsyncClient(timeout=30.0) as http:
                resp = await http.request(
                    method,
                    f"{self._base}{path}",
                    headers=self._build_headers(token),
                    json=json_body,
                    params=params,
                )

            if resp.status_code == 401 and attempt < _MAX_RETRIES - 1:
                logger.warning("401 received, attempting token refresh")
                try:
                    tokens = await refresh_access_token()
                    token = tokens.access_token
                    continue
                except Exception:
                    raise LinkedInAPIError(401, "Token refresh failed. Re-authenticate.")

            if resp.status_code == 429 and attempt < _MAX_RETRIES - 1:
                wait = _BACKOFF_BASE * (2 ** attempt)
                logger.warning("Rate limited (429). Retrying in %.1fs", wait)
                await asyncio.sleep(wait)
                continue

            if resp.status_code >= 400:
                detail = resp.text[:500]
                raise LinkedInAPIError(resp.status_code, detail)

            if resp.status_code == 204:
                return {}
            return resp.json()

        raise LinkedInAPIError(500, "Max retries exceeded")

    async def get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return await self.request("POST", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return await self.request("DELETE", path, **kwargs)


linkedin_client = LinkedInClient()
