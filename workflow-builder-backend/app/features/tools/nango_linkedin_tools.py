"""LinkedIn tools backed by Nango-managed OAuth.

Uses the LinkedIn versioned REST API (``LinkedIn-Version: 202401``):
- ``/v2/userinfo`` (OpenID Connect, scope ``openid``) for member identity
- ``/rest/posts`` (Posts API, scope ``w_member_social``) for creating posts
- ``/rest/images?action=initializeUpload`` for image uploads

Identity calls (``/v2/userinfo``) go through the Nango proxy which injects
the OAuth bearer token automatically.

Versioned REST calls (``/rest/``) require the ``LinkedIn-Version`` header
which the Nango proxy strips.  These calls are made **directly** to
``https://api.linkedin.com`` using the raw access token retrieved from
Nango's connection API.

Image posts use a three-step flow:
1. ``POST /rest/images?action=initializeUpload`` to register the upload
2. ``PUT {uploadUrl}`` with the raw image bytes
3. ``POST /rest/posts`` referencing the created image asset
"""

import hashlib
import json
import time
from typing import Any, Optional

import httpx
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "linkedin"
_LINKEDIN_API_BASE = "https://api.linkedin.com"
_LINKEDIN_VERSION = "202601"
_REST_HEADERS = {
    "LinkedIn-Version": _LINKEDIN_VERSION,
    "X-Restli-Protocol-Version": "2.0.0",
    "Content-Type": "application/json",
}
_IMAGE_UPLOAD_TIMEOUT = 60.0
_REST_TIMEOUT = 30.0
_DEDUP_TTL_SECONDS = 600  # 10 minutes

_recent_posts: dict[str, tuple[float, str]] = {}


def _dedup_key(connection_id: str, text: str, image_url: str = "") -> str:
    """Content-based key for post deduplication."""
    raw = f"{connection_id}|{text.strip()[:500]}|{image_url.strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _check_dedup(key: str) -> str | None:
    """Return the cached result JSON if a recent duplicate exists, else None."""
    entry = _recent_posts.get(key)
    if entry is None:
        return None
    ts, result_json = entry
    if time.monotonic() - ts > _DEDUP_TTL_SECONDS:
        _recent_posts.pop(key, None)
        return None
    return result_json


def _record_post(key: str, result_json: str) -> None:
    """Record a successful post for deduplication."""
    _recent_posts[key] = (time.monotonic(), result_json)
    now = time.monotonic()
    stale = [k for k, (ts, _) in _recent_posts.items() if now - ts > _DEDUP_TTL_SECONDS]
    for k in stale:
        _recent_posts.pop(k, None)


# ---------------------------------------------------------------------------
# Direct LinkedIn REST client (bypasses Nango proxy for /rest/ endpoints)
# ---------------------------------------------------------------------------

class _LinkedInRestError(RuntimeError):
    """Error from a direct LinkedIn REST API call."""

    def __init__(self, status_code: int, body: str, url: str) -> None:
        self.status_code = status_code
        self.body = body
        super().__init__(f"LinkedIn REST {status_code} for {url}: {body}")


async def _linkedin_rest_request(
    method: str,
    path: str,
    access_token: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    """Make a direct authenticated request to LinkedIn's REST API.

    Includes the ``LinkedIn-Version`` and ``X-Restli-Protocol-Version``
    headers that the Nango proxy does not forward.
    """
    url = f"{_LINKEDIN_API_BASE}{path}"
    headers = {
        **_REST_HEADERS,
        "Authorization": f"Bearer {access_token}",
    }
    async with httpx.AsyncClient(timeout=_REST_TIMEOUT) as client:
        resp = await client.request(
            method, url,
            headers=headers,
            json=json_body,
            params=params,
        )
        if not resp.is_success:
            body = resp.text[:2000]
            raise _LinkedInRestError(resp.status_code, body, url)
        return resp


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class GetProfileInput(BaseModel):
    pass


class CreateTextPostInput(BaseModel):
    text: str = Field(..., description="The text content of the LinkedIn post")
    visibility: str = Field(
        default="PUBLIC",
        description="Post visibility: PUBLIC or CONNECTIONS",
    )


class CreateImagePostInput(BaseModel):
    text: str = Field(..., description="Caption / commentary text for the image post")
    image_url: str = Field(
        ...,
        description=(
            "Public URL of the image to post. The image will be downloaded "
            "and uploaded to LinkedIn."
        ),
    )
    alt_text: Optional[str] = Field(
        default=None,
        description="Accessibility alt-text describing the image",
    )
    visibility: str = Field(
        default="PUBLIC",
        description="Post visibility: PUBLIC or CONNECTIONS",
    )


class CreateArticlePostInput(BaseModel):
    text: str = Field(..., description="Commentary text for the shared article")
    url: str = Field(..., description="URL of the article to share")
    title: Optional[str] = Field(default=None, description="Title for the article preview")
    description: Optional[str] = Field(default=None, description="Description for the article preview")
    visibility: str = Field(default="PUBLIC", description="Post visibility: PUBLIC or CONNECTIONS")


class DeletePostInput(BaseModel):
    post_urn: str = Field(..., description="The LinkedIn post URN (e.g. 'urn:li:share:12345')")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_member_urn(userinfo_client: NangoProxyClient) -> str:
    """Fetch the authenticated member's URN via ``/v2/userinfo`` (openid)."""
    try:
        result = await userinfo_client.get("/v2/userinfo")
        sub = result.get("sub", "")
        if sub:
            return f"urn:li:person:{sub}"
    except Exception:
        pass

    try:
        result = await userinfo_client.get("/v2/me")
        member_id = result.get("id", "")
        if member_id:
            return f"urn:li:person:{member_id}"
    except Exception:
        pass

    return ""


def _summarize_profile(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "sub": data.get("sub"),
        "name": data.get("name"),
        "given_name": data.get("given_name"),
        "family_name": data.get("family_name"),
        "email": data.get("email"),
        "picture": data.get("picture"),
    }


def _build_post_payload(
    author: str,
    commentary: str,
    visibility: str,
    content: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the ``/rest/posts`` CREATE body (versioned API 202401)."""
    payload: dict[str, Any] = {
        "author": author,
        "commentary": commentary,
        "visibility": visibility,
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if content:
        payload["content"] = content
    return payload


def _extract_post_id(resp: httpx.Response) -> str:
    """Extract the post ID from the ``X-RestLi-Id`` response header."""
    return (
        resp.headers.get("x-restli-id")
        or resp.headers.get("X-RestLi-Id")
        or ""
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_profile(userinfo_client: NangoProxyClient) -> StructuredTool:

    async def _get_profile() -> str:
        result = await userinfo_client.get("/v2/userinfo")
        return json.dumps(_summarize_profile(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_profile,
        name="nango_linkedin_get_profile",
        description="Get the authenticated LinkedIn user's profile information (name, email, picture).",
        args_schema=GetProfileInput,
    )


def _make_create_text_post(
    token_source: NangoProxyClient,
    userinfo_client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _create_text_post(
        text: str = "",
        visibility: str = "PUBLIC",
    ) -> str:
        dk = _dedup_key(connection_id, text)
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate text post detected — returning cached result")
            return cached

        author = await _get_member_urn(userinfo_client)
        if not author:
            return json.dumps({"error": "Could not determine LinkedIn member URN. Ensure the 'openid' scope is granted."})

        payload = _build_post_payload(author, text, visibility)
        try:
            access_token = await token_source.get_access_token()
            resp = await _linkedin_rest_request(
                "POST", "/rest/posts", access_token, json_body=payload,
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        post_id = _extract_post_id(resp)
        result = json.dumps({"id": post_id, "status": "published"}, indent=2)
        _record_post(dk, result)
        return result

    return StructuredTool.from_function(
        coroutine=_create_text_post,
        name="nango_linkedin_create_text_post",
        description="Create a text post on LinkedIn.",
        args_schema=CreateTextPostInput,
    )


def _make_create_article_post(
    token_source: NangoProxyClient,
    userinfo_client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _create_article_post(
        text: str = "",
        url: str = "",
        title: Optional[str] = None,
        description: Optional[str] = None,
        visibility: str = "PUBLIC",
    ) -> str:
        dk = _dedup_key(connection_id, text, url)
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate article post detected — returning cached result")
            return cached

        author = await _get_member_urn(userinfo_client)
        if not author:
            return json.dumps({"error": "Could not determine LinkedIn member URN. Ensure the 'openid' scope is granted."})

        article: dict[str, Any] = {"source": url}
        if title:
            article["title"] = title
        if description:
            article["description"] = description

        payload = _build_post_payload(
            author, text, visibility,
            content={"article": article},
        )
        try:
            access_token = await token_source.get_access_token()
            resp = await _linkedin_rest_request(
                "POST", "/rest/posts", access_token, json_body=payload,
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        post_id = _extract_post_id(resp)
        result = json.dumps({"id": post_id, "status": "published"}, indent=2)
        _record_post(dk, result)
        return result

    return StructuredTool.from_function(
        coroutine=_create_article_post,
        name="nango_linkedin_create_article_post",
        description="Share an article URL on LinkedIn with commentary text.",
        args_schema=CreateArticlePostInput,
    )


# ---------------------------------------------------------------------------
# Image upload helpers
# ---------------------------------------------------------------------------

async def _download_image(url: str) -> tuple[bytes, str]:
    """Download an image from *url* and return ``(bytes, content_type)``."""
    async with httpx.AsyncClient(timeout=_IMAGE_UPLOAD_TIMEOUT, follow_redirects=True) as client:
        resp = await client.get(url)
        if not resp.is_success:
            body_hint = resp.text[:300] if resp.text else "(empty)"
            raise RuntimeError(
                f"HTTP {resp.status_code} downloading image: {body_hint}"
            )
        if not resp.content:
            raise ValueError(f"Empty response body when downloading image from {url}")
        content_type = resp.headers.get("content-type", "application/octet-stream")
        return resp.content, content_type


async def _initialize_image_upload(
    access_token: str,
    owner_urn: str,
) -> tuple[str, str]:
    """Register an image upload with LinkedIn.

    Returns ``(upload_url, image_urn)``.
    """
    body = {
        "initializeUploadRequest": {
            "owner": owner_urn,
        },
    }
    resp = await _linkedin_rest_request(
        "POST", "/rest/images", access_token,
        json_body=body,
        params={"action": "initializeUpload"},
    )
    data = resp.json()
    value = data.get("value", data)
    upload_url = value.get("uploadUrl", "")
    image_urn = value.get("image", "")
    if not upload_url or not image_urn:
        raise RuntimeError(
            f"LinkedIn initializeUpload returned incomplete data: {data}"
        )
    return upload_url, image_urn


async def _upload_image_binary(
    upload_url: str,
    image_bytes: bytes,
    content_type: str,
    access_token: str,
) -> None:
    """PUT raw image bytes to LinkedIn's upload URL."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": content_type,
    }
    async with httpx.AsyncClient(timeout=_IMAGE_UPLOAD_TIMEOUT) as client:
        resp = await client.put(upload_url, content=image_bytes, headers=headers)
        resp.raise_for_status()


def _make_create_image_post(
    token_source: NangoProxyClient,
    userinfo_client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _create_image_post(
        text: str = "",
        image_url: str = "",
        alt_text: Optional[str] = None,
        visibility: str = "PUBLIC",
    ) -> str:
        dk = _dedup_key(connection_id, text, image_url)
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate image post detected — returning cached result")
            return cached

        author = await _get_member_urn(userinfo_client)
        if not author:
            return json.dumps({"error": "Could not determine LinkedIn member URN. Ensure the 'openid' scope is granted."})

        try:
            image_bytes, content_type = await _download_image(image_url)
        except Exception as exc:
            return json.dumps({"error": f"Failed to download image from {image_url}: {exc}"})

        try:
            access_token = await token_source.get_access_token()
        except Exception as exc:
            return json.dumps({"error": f"Failed to get LinkedIn access token: {exc}"})

        try:
            upload_url, image_urn = await _initialize_image_upload(access_token, author)
        except Exception as exc:
            return json.dumps({"error": f"Failed to initialize LinkedIn image upload: {exc}"})

        try:
            await _upload_image_binary(upload_url, image_bytes, content_type, access_token)
        except Exception as exc:
            return json.dumps({"error": f"Failed to upload image to LinkedIn: {exc}"})

        media_content: dict[str, Any] = {"id": image_urn}
        if alt_text:
            media_content["altText"] = alt_text

        payload = _build_post_payload(
            author, text, visibility,
            content={"media": media_content},
        )
        try:
            resp = await _linkedin_rest_request(
                "POST", "/rest/posts", access_token, json_body=payload,
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error creating image post: {exc}"})

        post_id = _extract_post_id(resp)
        result = json.dumps({
            "id": post_id,
            "image_urn": image_urn,
            "status": "published",
        }, indent=2)
        _record_post(dk, result)
        return result

    return StructuredTool.from_function(
        coroutine=_create_image_post,
        name="nango_linkedin_create_image_post",
        description=(
            "Create a LinkedIn post with an image. Downloads the image from "
            "the provided URL, uploads it to LinkedIn, and publishes the post."
        ),
        args_schema=CreateImagePostInput,
    )


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------

def _make_delete_post(token_source: NangoProxyClient) -> StructuredTool:

    async def _delete_post(post_urn: str = "") -> str:
        encoded_urn = post_urn.replace(":", "%3A")
        try:
            access_token = await token_source.get_access_token()
            await _linkedin_rest_request(
                "DELETE", f"/rest/posts/{encoded_urn}", access_token,
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})
        return json.dumps({"status": "deleted", "post_urn": post_urn}, indent=2)

    return StructuredTool.from_function(
        coroutine=_delete_post,
        name="nango_linkedin_delete_post",
        description="Delete a LinkedIn post by its URN.",
        args_schema=DeletePostInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_linkedin_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed LinkedIn tools.

    * *userinfo_client* -- Nango proxy client for ``/v2/userinfo`` (OpenID)
    * *token_source* -- same client, used only for ``get_access_token()``
      so that ``/rest/`` calls can go direct to LinkedIn with version headers
    """
    userinfo_client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    token_source = userinfo_client
    return [
        _make_get_profile(userinfo_client),
        _make_create_text_post(token_source, userinfo_client, connection_id),
        _make_create_image_post(token_source, userinfo_client, connection_id),
        _make_create_article_post(token_source, userinfo_client, connection_id),
        _make_delete_post(token_source),
    ]
