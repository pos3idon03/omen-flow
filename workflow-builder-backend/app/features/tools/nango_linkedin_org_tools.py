"""LinkedIn Organization tools backed by Nango-managed OAuth.

Uses the LinkedIn Community Management API (``LinkedIn-Version: 202505``)
to manage organization/company pages:

- ``/rest/organizationAcls``   -- discover orgs the user admins
- ``/rest/organizations/{id}`` -- fetch org details
- ``/rest/posts``              -- CRUD for org posts
- ``/rest/images``             -- image upload for org posts
- ``/rest/socialActions``      -- comments on org posts

All versioned REST calls go **directly** to ``https://api.linkedin.com``
using the raw access token from Nango (the Nango proxy strips the
``LinkedIn-Version`` header that these endpoints require).

Required scopes: ``r_organization_social``, ``w_organization_social``,
``openid`` (for member identity used by organizationAcls).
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

PROVIDER_CONFIG_KEY = "linkedin-org"
_LINKEDIN_API_BASE = "https://api.linkedin.com"
_LINKEDIN_VERSION = "202505"
_REST_HEADERS = {
    "LinkedIn-Version": _LINKEDIN_VERSION,
    "X-Restli-Protocol-Version": "2.0.0",
    "Content-Type": "application/json",
}
_IMAGE_UPLOAD_TIMEOUT = 60.0
_REST_TIMEOUT = 30.0
_DEDUP_TTL_SECONDS = 600

_recent_posts: dict[str, tuple[float, str]] = {}


def _dedup_key(connection_id: str, text: str, extra: str = "") -> str:
    raw = f"{connection_id}|{text.strip()[:500]}|{extra.strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _check_dedup(key: str) -> str | None:
    entry = _recent_posts.get(key)
    if entry is None:
        return None
    ts, result_json = entry
    if time.monotonic() - ts > _DEDUP_TTL_SECONDS:
        _recent_posts.pop(key, None)
        return None
    return result_json


def _record_post(key: str, result_json: str) -> None:
    _recent_posts[key] = (time.monotonic(), result_json)
    now = time.monotonic()
    stale = [k for k, (ts, _) in _recent_posts.items() if now - ts > _DEDUP_TTL_SECONDS]
    for k in stale:
        _recent_posts.pop(k, None)


def _encode_urn(urn: str) -> str:
    return urn.replace(":", "%3A")


# ---------------------------------------------------------------------------
# Direct LinkedIn REST client
# ---------------------------------------------------------------------------

class LinkedInOrgRestError(RuntimeError):
    """Error from a direct LinkedIn REST API call."""

    def __init__(self, status_code: int, body: str, url: str) -> None:
        self.status_code = status_code
        self.body = body
        super().__init__(f"LinkedIn REST {status_code} for {url}: {body}")


async def _rest_request(
    method: str,
    path: str,
    access_token: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> httpx.Response:
    url = f"{_LINKEDIN_API_BASE}{path}"
    headers = {
        **_REST_HEADERS,
        "Authorization": f"Bearer {access_token}",
    }
    if extra_headers:
        headers.update(extra_headers)
    async with httpx.AsyncClient(timeout=_REST_TIMEOUT) as client:
        resp = await client.request(
            method, url,
            headers=headers,
            json=json_body,
            params=params,
        )
        if not resp.is_success:
            body = resp.text[:2000]
            raise LinkedInOrgRestError(resp.status_code, body, url)
        return resp


def _extract_post_id(resp: httpx.Response) -> str:
    return (
        resp.headers.get("x-restli-id")
        or resp.headers.get("X-RestLi-Id")
        or ""
    )


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListOrganizationsInput(BaseModel):
    pass


class CreateTextPostInput(BaseModel):
    org_id: str = Field(..., description="Numeric organization ID or full URN (e.g. '123456' or 'urn:li:organization:123456')")
    text: str = Field(..., description="The text content of the post")
    visibility: str = Field(default="PUBLIC", description="Post visibility: PUBLIC or CONNECTIONS")


class CreateImagePostInput(BaseModel):
    org_id: str = Field(..., description="Numeric organization ID or full URN")
    text: str = Field(..., description="Caption / commentary text for the image post")
    image_url: str = Field(..., description="Public URL of the image to post. It will be downloaded and uploaded to LinkedIn.")
    alt_text: Optional[str] = Field(default=None, description="Accessibility alt-text describing the image")
    visibility: str = Field(default="PUBLIC", description="Post visibility: PUBLIC or CONNECTIONS")


class ReadPostsInput(BaseModel):
    org_id: str = Field(..., description="Numeric organization ID or full URN")
    count: int = Field(default=10, description="Number of posts to retrieve (max 100)")
    start: int = Field(default=0, description="Pagination start index")


class EditPostInput(BaseModel):
    post_urn: str = Field(..., description="The post URN to edit (e.g. 'urn:li:share:12345' or 'urn:li:ugcPost:12345')")
    text: str = Field(..., description="The new text content for the post")


class DeletePostInput(BaseModel):
    post_urn: str = Field(..., description="The post URN to delete")


class ReadCommentsInput(BaseModel):
    post_urn: str = Field(..., description="The post URN to read comments for")
    count: int = Field(default=10, description="Number of comments to retrieve")
    start: int = Field(default=0, description="Pagination start index")


class ReplyToCommentInput(BaseModel):
    post_urn: str = Field(..., description="The post URN the comment belongs to")
    org_id: str = Field(..., description="Numeric organization ID or full URN (the org will be shown as the comment author)")
    text: str = Field(..., description="The reply text")
    parent_comment_urn: Optional[str] = Field(default=None, description="Parent comment URN for nested replies. Omit to comment directly on the post.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_org_id(org_id: str) -> str:
    """Extract the numeric ID from a full URN or return as-is."""
    return org_id.split(":")[-1] if ":" in org_id else org_id


def _org_urn(org_id: str) -> str:
    return f"urn:li:organization:{_resolve_org_id(org_id)}"


def _build_post_payload(
    author: str,
    commentary: str,
    visibility: str,
    content: dict[str, Any] | None = None,
) -> dict[str, Any]:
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


async def _fetch_organization_acls(access_token: str) -> list[dict[str, Any]]:
    resp = await _rest_request(
        "GET", "/rest/organizationAcls", access_token,
        params={"q": "roleAssignee"},
    )
    data = resp.json()
    return data.get("elements", [])


async def _fetch_organization_details(
    access_token: str, org_id: str,
) -> dict[str, Any]:
    resp = await _rest_request(
        "GET", f"/rest/organizations/{org_id}", access_token,
    )
    return resp.json()


# ---------------------------------------------------------------------------
# Image upload helpers
# ---------------------------------------------------------------------------

async def _download_image(url: str) -> tuple[bytes, str]:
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
    access_token: str, owner_urn: str,
) -> tuple[str, str]:
    body = {"initializeUploadRequest": {"owner": owner_urn}}
    resp = await _rest_request(
        "POST", "/rest/images", access_token,
        json_body=body,
        params={"action": "initializeUpload"},
    )
    data = resp.json()
    value = data.get("value", data)
    upload_url = value.get("uploadUrl", "")
    image_urn = value.get("image", "")
    if not upload_url or not image_urn:
        raise RuntimeError(f"LinkedIn initializeUpload returned incomplete data: {data}")
    return upload_url, image_urn


async def _upload_image_binary(
    upload_url: str, image_bytes: bytes, content_type: str, access_token: str,
) -> None:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": content_type,
    }
    async with httpx.AsyncClient(timeout=_IMAGE_UPLOAD_TIMEOUT) as client:
        resp = await client.put(upload_url, content=image_bytes, headers=headers)
        resp.raise_for_status()


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_list_organizations(token_source: NangoProxyClient) -> StructuredTool:

    async def _list_organizations() -> str:
        try:
            access_token = await token_source.get_access_token()
        except Exception as exc:
            return json.dumps({"error": f"Failed to get LinkedIn access token: {exc}"})

        try:
            acls = await _fetch_organization_acls(access_token)
        except LinkedInOrgRestError as exc:
            if exc.status_code == 403:
                return json.dumps({
                    "error": (
                        "Access denied. The 'r_organization_social' or "
                        "'rw_organization_admin' scope may not be granted. "
                        "Re-authorize with the required scopes."
                    ),
                })
            return json.dumps({"error": f"LinkedIn API error: {exc}"})
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        if not acls:
            return json.dumps({"organizations": [], "message": "No organization roles found for this account."})

        organizations: list[dict[str, Any]] = []
        for acl in acls:
            org_urn_val = acl.get("organization") or acl.get("organizationTarget", "")
            role = acl.get("role", "")
            state = acl.get("state", "")
            oid = org_urn_val.split(":")[-1] if ":" in org_urn_val else org_urn_val

            org_entry: dict[str, Any] = {
                "org_urn": f"urn:li:organization:{oid}" if oid else org_urn_val,
                "org_id": oid,
                "role": role,
                "state": state,
            }
            try:
                details = await _fetch_organization_details(access_token, oid)
                org_entry["name"] = details.get("localizedName", "")
                org_entry["vanity_name"] = details.get("vanityName", "")
                org_entry["description"] = details.get("localizedDescription", "")
                org_entry["website"] = details.get("websiteUrl", "")
            except Exception:
                logger.debug("Could not fetch details for org %s", oid)

            organizations.append(org_entry)

        return json.dumps({"organizations": organizations}, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_organizations,
        name="nango_linkedin_org_list_organizations",
        description=(
            "List LinkedIn organizations (company pages) that the authenticated "
            "user has access to. Returns each organization's URN, name, and role."
        ),
        args_schema=ListOrganizationsInput,
    )


def _make_create_text_post(
    token_source: NangoProxyClient, connection_id: str = "",
) -> StructuredTool:

    async def _create_text_post(
        org_id: str = "",
        text: str = "",
        visibility: str = "PUBLIC",
    ) -> str:
        dk = _dedup_key(connection_id, text, org_id)
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate org text post detected — returning cached result")
            return cached

        author = _org_urn(org_id)
        payload = _build_post_payload(author, text, visibility)
        try:
            access_token = await token_source.get_access_token()
            resp = await _rest_request("POST", "/rest/posts", access_token, json_body=payload)
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        post_id = _extract_post_id(resp)
        result = json.dumps({"id": post_id, "status": "published", "author": author}, indent=2)
        _record_post(dk, result)
        return result

    return StructuredTool.from_function(
        coroutine=_create_text_post,
        name="nango_linkedin_org_create_text_post",
        description="Create a text post on LinkedIn on behalf of an organization.",
        args_schema=CreateTextPostInput,
    )


def _make_create_image_post(
    token_source: NangoProxyClient, connection_id: str = "",
) -> StructuredTool:

    async def _create_image_post(
        org_id: str = "",
        text: str = "",
        image_url: str = "",
        alt_text: Optional[str] = None,
        visibility: str = "PUBLIC",
    ) -> str:
        dk = _dedup_key(connection_id, text, image_url)
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate org image post detected — returning cached result")
            return cached

        author = _org_urn(org_id)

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

        payload = _build_post_payload(author, text, visibility, content={"media": media_content})
        try:
            resp = await _rest_request("POST", "/rest/posts", access_token, json_body=payload)
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error creating image post: {exc}"})

        post_id = _extract_post_id(resp)
        result = json.dumps({
            "id": post_id, "image_urn": image_urn, "status": "published", "author": author,
        }, indent=2)
        _record_post(dk, result)
        return result

    return StructuredTool.from_function(
        coroutine=_create_image_post,
        name="nango_linkedin_org_create_image_post",
        description=(
            "Create a LinkedIn post with an image on behalf of an organization. "
            "Downloads the image from the provided URL, uploads it to LinkedIn, "
            "and publishes the post."
        ),
        args_schema=CreateImagePostInput,
    )


def _make_read_posts(token_source: NangoProxyClient) -> StructuredTool:

    async def _read_posts(
        org_id: str = "",
        count: int = 10,
        start: int = 0,
    ) -> str:
        author = _org_urn(org_id)
        try:
            access_token = await token_source.get_access_token()
            resp = await _rest_request(
                "GET", "/rest/posts", access_token,
                params={
                    "author": _encode_urn(author),
                    "q": "author",
                    "count": min(count, 100),
                    "start": start,
                },
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        data = resp.json()
        elements = data.get("elements", [])
        posts = []
        for p in elements:
            posts.append({
                "post_urn": p.get("id", ""),
                "author": p.get("author", ""),
                "commentary": p.get("commentary", ""),
                "visibility": p.get("visibility", ""),
                "lifecycle_state": p.get("lifecycleState", ""),
                "created_at": p.get("createdAt", ""),
                "last_modified_at": p.get("lastModifiedAt", ""),
            })
        return json.dumps({"posts": posts, "total": len(posts)}, indent=2)

    return StructuredTool.from_function(
        coroutine=_read_posts,
        name="nango_linkedin_org_read_posts",
        description="Retrieve posts for a LinkedIn organization page.",
        args_schema=ReadPostsInput,
    )


def _make_edit_post(token_source: NangoProxyClient) -> StructuredTool:

    async def _edit_post(
        post_urn: str = "",
        text: str = "",
    ) -> str:
        encoded = _encode_urn(post_urn)
        body = {"patch": {"$set": {"commentary": text}}}
        try:
            access_token = await token_source.get_access_token()
            await _rest_request(
                "POST", f"/rest/posts/{encoded}", access_token,
                json_body=body,
                extra_headers={"X-RestLi-Method": "PARTIAL_UPDATE"},
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})
        return json.dumps({"status": "updated", "post_urn": post_urn}, indent=2)

    return StructuredTool.from_function(
        coroutine=_edit_post,
        name="nango_linkedin_org_edit_post",
        description="Edit the text of an existing LinkedIn organization post.",
        args_schema=EditPostInput,
    )


def _make_delete_post(token_source: NangoProxyClient) -> StructuredTool:

    async def _delete_post(post_urn: str = "") -> str:
        encoded = _encode_urn(post_urn)
        try:
            access_token = await token_source.get_access_token()
            await _rest_request("DELETE", f"/rest/posts/{encoded}", access_token)
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})
        return json.dumps({"status": "deleted", "post_urn": post_urn}, indent=2)

    return StructuredTool.from_function(
        coroutine=_delete_post,
        name="nango_linkedin_org_delete_post",
        description="Delete a LinkedIn organization post by its URN.",
        args_schema=DeletePostInput,
    )


def _make_read_comments(token_source: NangoProxyClient) -> StructuredTool:

    async def _read_comments(
        post_urn: str = "",
        count: int = 10,
        start: int = 0,
    ) -> str:
        encoded = _encode_urn(post_urn)
        try:
            access_token = await token_source.get_access_token()
            resp = await _rest_request(
                "GET", f"/rest/socialActions/{encoded}/comments", access_token,
                params={"count": min(count, 100), "start": start},
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        data = resp.json()
        elements = data.get("elements", [])
        comments = []
        for c in elements:
            message = c.get("message", {})
            comments.append({
                "comment_urn": c.get("$URN", c.get("id", "")),
                "actor": c.get("actor", ""),
                "text": message.get("text", "") if isinstance(message, dict) else str(message),
                "created_at": c.get("created", {}).get("time", ""),
                "parent_comment": c.get("parentComment", None),
            })
        return json.dumps({"comments": comments, "total": len(comments)}, indent=2)

    return StructuredTool.from_function(
        coroutine=_read_comments,
        name="nango_linkedin_org_read_comments",
        description="Read comments on a LinkedIn organization post.",
        args_schema=ReadCommentsInput,
    )


def _make_reply_to_comment(token_source: NangoProxyClient) -> StructuredTool:

    async def _reply_to_comment(
        post_urn: str = "",
        org_id: str = "",
        text: str = "",
        parent_comment_urn: Optional[str] = None,
    ) -> str:
        encoded_post = _encode_urn(post_urn)
        actor = _org_urn(org_id)

        body: dict[str, Any] = {
            "actor": actor,
            "object": post_urn,
            "message": {"text": text},
        }
        if parent_comment_urn:
            body["parentComment"] = parent_comment_urn

        try:
            access_token = await token_source.get_access_token()
            resp = await _rest_request(
                "POST", f"/rest/socialActions/{encoded_post}/comments", access_token,
                json_body=body,
            )
        except Exception as exc:
            return json.dumps({"error": f"LinkedIn API error: {exc}"})

        data = resp.json()
        return json.dumps({
            "status": "created",
            "comment_urn": data.get("$URN", data.get("id", "")),
            "actor": actor,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_reply_to_comment,
        name="nango_linkedin_org_reply_to_comment",
        description=(
            "Reply to a comment on a LinkedIn organization post, or comment "
            "directly on the post. The organization is shown as the author."
        ),
        args_schema=ReplyToCommentInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_linkedin_org_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed LinkedIn Organization tools.

    Uses a single ``NangoProxyClient`` for token retrieval.  All REST calls
    go directly to ``api.linkedin.com`` with the required version headers.
    """
    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_organizations(token_source),
        _make_create_text_post(token_source, connection_id),
        _make_create_image_post(token_source, connection_id),
        _make_read_posts(token_source),
        _make_edit_post(token_source),
        _make_delete_post(token_source),
        _make_read_comments(token_source),
        _make_reply_to_comment(token_source),
    ]
