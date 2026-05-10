"""Instagram tools backed by Nango-managed OAuth.

Uses the Instagram Graph API (``graph.instagram.com``):
- ``GET /me`` for user profile information
- ``GET /me/media`` for listing user media
- ``POST /{ig-user-id}/media`` + ``POST /{ig-user-id}/media_publish`` for publishing
- ``GET /{media-id}/comments`` and ``POST /{media-id}/comments`` for comment management
- ``GET /me/insights`` and ``GET /{media-id}/insights`` for analytics

All calls route through the Nango proxy which injects the OAuth bearer token.
Publishing follows a two-step container flow: create a media container, then
publish it.  The container must reach ``FINISHED`` status before publishing;
this module polls the status with exponential backoff.
"""

import asyncio
import hashlib
import json
import time
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "instagram"

_PROFILE_FIELDS = (
    "id,username,name,biography,followers_count,follows_count,"
    "media_count,profile_picture_url,website"
)
_MEDIA_FIELDS = (
    "id,caption,media_type,media_url,permalink,thumbnail_url,"
    "timestamp,like_count,comments_count"
)
_COMMENT_FIELDS = "id,text,username,timestamp,like_count"

_CONTAINER_POLL_INTERVAL = 2.0
_CONTAINER_POLL_MAX_ATTEMPTS = 30
_DEDUP_TTL_SECONDS = 600

_recent_publishes: dict[str, tuple[float, str]] = {}


def _dedup_key(connection_id: str, content_hash: str) -> str:
    raw = f"{connection_id}|{content_hash}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _check_dedup(key: str) -> str | None:
    entry = _recent_publishes.get(key)
    if entry is None:
        return None
    ts, result_json = entry
    if time.monotonic() - ts > _DEDUP_TTL_SECONDS:
        _recent_publishes.pop(key, None)
        return None
    return result_json


def _record_publish(key: str, result_json: str) -> None:
    _recent_publishes[key] = (time.monotonic(), result_json)
    now = time.monotonic()
    stale = [k for k, (ts, _) in _recent_publishes.items() if now - ts > _DEDUP_TTL_SECONDS]
    for k in stale:
        _recent_publishes.pop(k, None)


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class GetProfileInput(BaseModel):
    pass


class ListMediaInput(BaseModel):
    limit: int = Field(default=25, description="Number of media items to return (max 100)")
    after: Optional[str] = Field(default=None, description="Pagination cursor for next page")


class GetMediaInput(BaseModel):
    media_id: str = Field(..., description="The Instagram media ID")


class PublishImageInput(BaseModel):
    image_url: str = Field(
        ...,
        description="Public URL of the JPEG image to publish. Must be accessible via HTTP.",
    )
    caption: Optional[str] = Field(default=None, description="Caption text for the post")
    alt_text: Optional[str] = Field(default=None, description="Accessibility alt-text for the image")


class PublishReelInput(BaseModel):
    video_url: str = Field(
        ...,
        description="Public URL of the video to publish as a Reel.",
    )
    caption: Optional[str] = Field(default=None, description="Caption text for the reel")
    share_to_feed: bool = Field(default=True, description="Whether to also share the reel to the main feed")


class PublishCarouselInput(BaseModel):
    items: str = Field(
        ...,
        description=(
            'JSON array of carousel items. Each item is an object with '
            '"type" ("IMAGE" or "VIDEO") and "url" (public media URL). '
            'Example: [{"type":"IMAGE","url":"https://..."},{"type":"VIDEO","url":"https://..."}]'
        ),
    )
    caption: Optional[str] = Field(default=None, description="Caption text for the carousel post")


class GetCommentsInput(BaseModel):
    media_id: str = Field(..., description="The Instagram media ID to get comments for")
    limit: int = Field(default=25, description="Number of comments to return")
    after: Optional[str] = Field(default=None, description="Pagination cursor for next page")


class ReplyCommentInput(BaseModel):
    media_id: str = Field(..., description="The Instagram media ID the comment belongs to")
    message: str = Field(..., description="The reply text")


class DeleteCommentInput(BaseModel):
    comment_id: str = Field(..., description="The Instagram comment ID to delete")


class AccountInsightsInput(BaseModel):
    metric: str = Field(
        default="impressions,reach,profile_views",
        description=(
            "Comma-separated metrics. Available: impressions, reach, "
            "profile_views, accounts_engaged, total_interactions, likes, "
            "comments, shares, saves, replies, follows_and_unfollows"
        ),
    )
    period: str = Field(
        default="day",
        description="Aggregation period: day, week, days_28, month, lifetime",
    )
    since: Optional[str] = Field(
        default=None,
        description="Start date in Unix timestamp or ISO 8601 format",
    )
    until: Optional[str] = Field(
        default=None,
        description="End date in Unix timestamp or ISO 8601 format",
    )


class MediaInsightsInput(BaseModel):
    media_id: str = Field(..., description="The Instagram media ID")
    metric: str = Field(
        default="impressions,reach,likes,comments,shares,saved",
        description=(
            "Comma-separated metrics. Available for images/carousels: "
            "impressions, reach, likes, comments, shares, saved, "
            "total_interactions. For reels: plays, reach, likes, comments, "
            "shares, saved, total_interactions"
        ),
    )


class PublishingLimitInput(BaseModel):
    pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_user_id(client: NangoProxyClient) -> str:
    """Fetch the authenticated Instagram user's numeric ID."""
    result = await client.get("/me", params={"fields": "id"})
    return str(result.get("id", ""))


async def _wait_for_container(
    client: NangoProxyClient,
    container_id: str,
) -> str:
    """Poll a media container until it reaches FINISHED or errors out.

    Returns the status_code on success, raises on timeout or error.
    """
    for attempt in range(_CONTAINER_POLL_MAX_ATTEMPTS):
        result = await client.get(
            f"/{container_id}",
            params={"fields": "status_code"},
        )
        status = result.get("status_code", "IN_PROGRESS")

        if status == "FINISHED":
            return status
        if status == "ERROR":
            raise RuntimeError(
                f"Instagram container {container_id} failed: {result}"
            )
        if status == "EXPIRED":
            raise RuntimeError(
                f"Instagram container {container_id} expired before publishing"
            )

        await asyncio.sleep(_CONTAINER_POLL_INTERVAL)

    raise RuntimeError(
        f"Instagram container {container_id} did not reach FINISHED after "
        f"{_CONTAINER_POLL_MAX_ATTEMPTS} poll attempts"
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_profile(client: NangoProxyClient) -> StructuredTool:

    async def _get_profile() -> str:
        result = await client.get("/me", params={"fields": _PROFILE_FIELDS})
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_profile,
        name="nango_instagram_get_profile",
        description=(
            "Get the authenticated Instagram user's profile information "
            "including username, biography, follower/following counts, and profile picture."
        ),
        args_schema=GetProfileInput,
    )


def _make_list_media(client: NangoProxyClient) -> StructuredTool:

    async def _list_media(
        limit: int = 25,
        after: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"fields": _MEDIA_FIELDS, "limit": limit}
        if after:
            params["after"] = after
        result = await client.get("/me/media", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_media,
        name="nango_instagram_list_media",
        description=(
            "List the authenticated user's Instagram media posts with captions, "
            "media type, URLs, timestamps, and engagement counts. Supports pagination."
        ),
        args_schema=ListMediaInput,
    )


def _make_get_media(client: NangoProxyClient) -> StructuredTool:

    async def _get_media(media_id: str = "") -> str:
        result = await client.get(
            f"/{media_id}",
            params={"fields": _MEDIA_FIELDS},
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_media,
        name="nango_instagram_get_media",
        description="Get details of a specific Instagram media item by ID.",
        args_schema=GetMediaInput,
    )


def _make_publish_image(
    client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _publish_image(
        image_url: str = "",
        caption: Optional[str] = None,
        alt_text: Optional[str] = None,
    ) -> str:
        dk = _dedup_key(connection_id, f"image|{image_url}|{caption or ''}")
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate Instagram image publish detected — returning cached result")
            return cached

        try:
            user_id = await _get_user_id(client)
            if not user_id:
                return json.dumps({"error": "Could not determine Instagram user ID"})

            container_body: dict[str, Any] = {"image_url": image_url}
            if caption:
                container_body["caption"] = caption
            if alt_text:
                container_body["alt_text"] = alt_text

            container = await client.post(
                f"/{user_id}/media",
                json_body=container_body,
            )
            container_id = container.get("id", "")
            if not container_id:
                return json.dumps({"error": f"Failed to create media container: {container}"})

            await _wait_for_container(client, container_id)

            published = await client.post(
                f"/{user_id}/media_publish",
                json_body={"creation_id": container_id},
            )
            result = json.dumps({
                "id": published.get("id"),
                "status": "published",
            }, indent=2)
            _record_publish(dk, result)
            return result
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_publish_image,
        name="nango_instagram_publish_image",
        description=(
            "Publish a single image post to Instagram. Provide a public JPEG image URL. "
            "The image is fetched by Instagram servers from the URL."
        ),
        args_schema=PublishImageInput,
    )


def _make_publish_reel(
    client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _publish_reel(
        video_url: str = "",
        caption: Optional[str] = None,
        share_to_feed: bool = True,
    ) -> str:
        dk = _dedup_key(connection_id, f"reel|{video_url}|{caption or ''}")
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate Instagram reel publish detected — returning cached result")
            return cached

        try:
            user_id = await _get_user_id(client)
            if not user_id:
                return json.dumps({"error": "Could not determine Instagram user ID"})

            container_body: dict[str, Any] = {
                "video_url": video_url,
                "media_type": "REELS",
                "share_to_feed": share_to_feed,
            }
            if caption:
                container_body["caption"] = caption

            container = await client.post(
                f"/{user_id}/media",
                json_body=container_body,
            )
            container_id = container.get("id", "")
            if not container_id:
                return json.dumps({"error": f"Failed to create reel container: {container}"})

            await _wait_for_container(client, container_id)

            published = await client.post(
                f"/{user_id}/media_publish",
                json_body={"creation_id": container_id},
            )
            result = json.dumps({
                "id": published.get("id"),
                "status": "published",
            }, indent=2)
            _record_publish(dk, result)
            return result
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_publish_reel,
        name="nango_instagram_publish_reel",
        description=(
            "Publish a Reel (short-form video) to Instagram. Provide a public video URL. "
            "The video is fetched by Instagram servers from the URL."
        ),
        args_schema=PublishReelInput,
    )


def _make_publish_carousel(
    client: NangoProxyClient,
    connection_id: str = "",
) -> StructuredTool:

    async def _publish_carousel(
        items: str = "[]",
        caption: Optional[str] = None,
    ) -> str:
        dk = _dedup_key(connection_id, f"carousel|{items}|{caption or ''}")
        cached = _check_dedup(dk)
        if cached:
            logger.warning("Duplicate Instagram carousel publish detected — returning cached result")
            return cached

        try:
            parsed_items = json.loads(items)
        except json.JSONDecodeError as exc:
            return json.dumps({"error": f"Invalid JSON for carousel items: {exc}"})

        if not isinstance(parsed_items, list) or len(parsed_items) < 2:
            return json.dumps({"error": "Carousel requires at least 2 items"})
        if len(parsed_items) > 10:
            return json.dumps({"error": "Carousel supports a maximum of 10 items"})

        try:
            user_id = await _get_user_id(client)
            if not user_id:
                return json.dumps({"error": "Could not determine Instagram user ID"})

            child_ids: list[str] = []
            for item in parsed_items:
                item_type = item.get("type", "IMAGE").upper()
                url = item.get("url", "")
                if not url:
                    return json.dumps({"error": f"Missing 'url' in carousel item: {item}"})

                body: dict[str, Any] = {"is_carousel_item": True}
                if item_type == "VIDEO":
                    body["video_url"] = url
                    body["media_type"] = "VIDEO"
                else:
                    body["image_url"] = url

                child = await client.post(f"/{user_id}/media", json_body=body)
                child_id = child.get("id", "")
                if not child_id:
                    return json.dumps({"error": f"Failed to create carousel item container: {child}"})
                child_ids.append(child_id)

            for child_id in child_ids:
                await _wait_for_container(client, child_id)

            carousel_body: dict[str, Any] = {
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
            }
            if caption:
                carousel_body["caption"] = caption

            carousel = await client.post(f"/{user_id}/media", json_body=carousel_body)
            carousel_id = carousel.get("id", "")
            if not carousel_id:
                return json.dumps({"error": f"Failed to create carousel container: {carousel}"})

            published = await client.post(
                f"/{user_id}/media_publish",
                json_body={"creation_id": carousel_id},
            )
            result = json.dumps({
                "id": published.get("id"),
                "children": child_ids,
                "status": "published",
            }, indent=2)
            _record_publish(dk, result)
            return result
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_publish_carousel,
        name="nango_instagram_publish_carousel",
        description=(
            "Publish a carousel post (2-10 images/videos) to Instagram. "
            'Provide items as a JSON array: [{"type":"IMAGE","url":"https://..."}]. '
            "All media URLs must be publicly accessible."
        ),
        args_schema=PublishCarouselInput,
    )


def _make_get_comments(client: NangoProxyClient) -> StructuredTool:

    async def _get_comments(
        media_id: str = "",
        limit: int = 25,
        after: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"fields": _COMMENT_FIELDS, "limit": limit}
        if after:
            params["after"] = after
        result = await client.get(f"/{media_id}/comments", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_comments,
        name="nango_instagram_get_comments",
        description="List comments on an Instagram media item. Supports pagination.",
        args_schema=GetCommentsInput,
    )


def _make_reply_comment(client: NangoProxyClient) -> StructuredTool:

    async def _reply_comment(
        media_id: str = "",
        message: str = "",
    ) -> str:
        try:
            result = await client.post(
                f"/{media_id}/comments",
                json_body={"message": message},
            )
            return json.dumps(result, indent=2)
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_reply_comment,
        name="nango_instagram_reply_comment",
        description="Post a comment/reply on an Instagram media item.",
        args_schema=ReplyCommentInput,
    )


def _make_delete_comment(client: NangoProxyClient) -> StructuredTool:

    async def _delete_comment(comment_id: str = "") -> str:
        try:
            await client.delete(f"/{comment_id}")
            return json.dumps({"status": "deleted", "comment_id": comment_id}, indent=2)
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_delete_comment,
        name="nango_instagram_delete_comment",
        description="Delete a comment on an Instagram media item by comment ID.",
        args_schema=DeleteCommentInput,
    )


def _make_get_account_insights(client: NangoProxyClient) -> StructuredTool:

    async def _get_account_insights(
        metric: str = "impressions,reach,profile_views",
        period: str = "day",
        since: Optional[str] = None,
        until: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "metric": metric,
            "period": period,
        }
        if since:
            params["since"] = since
        if until:
            params["until"] = until

        try:
            result = await client.get("/me/insights", params=params)
            return json.dumps(result, indent=2)
        except Exception as exc:
            return json.dumps({"error": f"Instagram Insights API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_get_account_insights,
        name="nango_instagram_get_account_insights",
        description=(
            "Get account-level insights/analytics for the Instagram professional account. "
            "Metrics include impressions, reach, profile_views, accounts_engaged, etc."
        ),
        args_schema=AccountInsightsInput,
    )


def _make_get_media_insights(client: NangoProxyClient) -> StructuredTool:

    async def _get_media_insights(
        media_id: str = "",
        metric: str = "impressions,reach,likes,comments,shares,saved",
    ) -> str:
        try:
            result = await client.get(
                f"/{media_id}/insights",
                params={"metric": metric},
            )
            return json.dumps(result, indent=2)
        except Exception as exc:
            return json.dumps({"error": f"Instagram Insights API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_get_media_insights,
        name="nango_instagram_get_media_insights",
        description=(
            "Get insights/analytics for a specific Instagram media item. "
            "Metrics vary by media type (image, video, reel, carousel)."
        ),
        args_schema=MediaInsightsInput,
    )


def _make_check_publishing_limit(client: NangoProxyClient) -> StructuredTool:

    async def _check_publishing_limit() -> str:
        try:
            user_id = await _get_user_id(client)
            if not user_id:
                return json.dumps({"error": "Could not determine Instagram user ID"})
            result = await client.get(
                f"/{user_id}/content_publishing_limit",
                params={"fields": "config,quota_usage"},
            )
            return json.dumps(result, indent=2)
        except Exception as exc:
            return json.dumps({"error": f"Instagram API error: {exc}"})

    return StructuredTool.from_function(
        coroutine=_check_publishing_limit,
        name="nango_instagram_check_publishing_limit",
        description=(
            "Check the current content publishing rate limit usage for the "
            "Instagram account. Accounts are limited to 50 posts per 24 hours."
        ),
        args_schema=PublishingLimitInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_instagram_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Instagram tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_get_profile(client),
        _make_list_media(client),
        _make_get_media(client),
        _make_publish_image(client, connection_id),
        _make_publish_reel(client, connection_id),
        _make_publish_carousel(client, connection_id),
        _make_get_comments(client),
        _make_reply_comment(client),
        _make_delete_comment(client),
        _make_get_account_insights(client),
        _make_get_media_insights(client),
        _make_check_publishing_limit(client),
    ]
