"""Twitter / X API v2 tools backed by Nango proxy.

Each tool wraps a Twitter API v2 endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "twitter-v2"

_TWEET_FIELDS = "id,text,author_id,created_at,public_metrics,conversation_id,in_reply_to_user_id,lang"
_USER_FIELDS = "id,name,username,description,public_metrics,profile_image_url,verified,created_at"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class GetMeInput(BaseModel):
    pass


class CreateTweetInput(BaseModel):
    text: str = Field(..., description="The text content of the tweet (max 280 characters)")
    reply_to_tweet_id: Optional[str] = Field(
        default=None,
        description="Tweet ID to reply to (makes this tweet a reply)",
    )
    quote_tweet_id: Optional[str] = Field(
        default=None,
        description="Tweet ID to quote (makes this a quote tweet)",
    )


class DeleteTweetInput(BaseModel):
    tweet_id: str = Field(..., description="The ID of the tweet to delete")


class GetTweetInput(BaseModel):
    tweet_id: str = Field(..., description="The ID of the tweet to retrieve")


class SearchRecentInput(BaseModel):
    query: str = Field(..., description="Search query (see Twitter search operators docs)")
    max_results: int = Field(default=10, description="Number of results (10-100)")
    next_token: Optional[str] = Field(default=None, description="Pagination token for next page")


class GetUserTweetsInput(BaseModel):
    user_id: str = Field(..., description="The Twitter user ID whose tweets to retrieve")
    max_results: int = Field(default=10, description="Number of tweets (5-100)")
    pagination_token: Optional[str] = Field(default=None, description="Pagination token")


class GetUserInput(BaseModel):
    username: str = Field(..., description="Twitter handle without the @ symbol")


class LikeTweetInput(BaseModel):
    user_id: str = Field(..., description="The authenticated user's ID (use get_me to find it)")
    tweet_id: str = Field(..., description="The ID of the tweet to like")


class UnlikeTweetInput(BaseModel):
    user_id: str = Field(..., description="The authenticated user's ID")
    tweet_id: str = Field(..., description="The ID of the tweet to unlike")


class RetweetInput(BaseModel):
    user_id: str = Field(..., description="The authenticated user's ID")
    tweet_id: str = Field(..., description="The ID of the tweet to retweet")


class UnretweetInput(BaseModel):
    user_id: str = Field(..., description="The authenticated user's ID")
    source_tweet_id: str = Field(..., description="The ID of the tweet to un-retweet")


class FollowUserInput(BaseModel):
    user_id: str = Field(..., description="The authenticated user's ID")
    target_user_id: str = Field(..., description="The ID of the user to follow")


class UnfollowUserInput(BaseModel):
    source_user_id: str = Field(..., description="The authenticated user's ID")
    target_user_id: str = Field(..., description="The ID of the user to unfollow")


class GetFollowersInput(BaseModel):
    user_id: str = Field(..., description="The user ID to get followers for")
    max_results: int = Field(default=100, description="Number of followers (1-1000)")
    pagination_token: Optional[str] = Field(default=None, description="Pagination token")


class GetFollowingInput(BaseModel):
    user_id: str = Field(..., description="The user ID to get following list for")
    max_results: int = Field(default=100, description="Number of users (1-1000)")
    pagination_token: Optional[str] = Field(default=None, description="Pagination token")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_me(client: NangoProxyClient) -> StructuredTool:

    async def _get_me() -> str:
        result = await client.get(
            "/2/users/me",
            params={"user.fields": _USER_FIELDS},
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_me,
        name="nango_twitter_get_me",
        description="Get profile information for the authenticated Twitter / X user.",
        args_schema=GetMeInput,
    )


def _make_create_tweet(client: NangoProxyClient) -> StructuredTool:

    async def _create_tweet(
        text: str = "",
        reply_to_tweet_id: Optional[str] = None,
        quote_tweet_id: Optional[str] = None,
    ) -> str:
        payload: dict[str, Any] = {"text": text}
        if reply_to_tweet_id:
            payload["reply"] = {"in_reply_to_tweet_id": reply_to_tweet_id}
        if quote_tweet_id:
            payload["quote_tweet_id"] = quote_tweet_id

        result = await client.post("/2/tweets", json_body=payload)
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_tweet,
        name="nango_twitter_create_tweet",
        description="Post a new tweet. Supports replies and quote tweets.",
        args_schema=CreateTweetInput,
    )


def _make_delete_tweet(client: NangoProxyClient) -> StructuredTool:

    async def _delete_tweet(tweet_id: str = "") -> str:
        result = await client.delete(f"/2/tweets/{tweet_id}")
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_delete_tweet,
        name="nango_twitter_delete_tweet",
        description="Delete a tweet by its ID. Only works for tweets authored by the authenticated user.",
        args_schema=DeleteTweetInput,
    )


def _make_get_tweet(client: NangoProxyClient) -> StructuredTool:

    async def _get_tweet(tweet_id: str = "") -> str:
        result = await client.get(
            f"/2/tweets/{tweet_id}",
            params={
                "tweet.fields": _TWEET_FIELDS,
                "expansions": "author_id",
                "user.fields": "name,username",
            },
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_tweet,
        name="nango_twitter_get_tweet",
        description="Retrieve a single tweet by its ID with author details.",
        args_schema=GetTweetInput,
    )


def _make_search_recent(client: NangoProxyClient) -> StructuredTool:

    async def _search_recent(
        query: str = "",
        max_results: int = 10,
        next_token: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "query": query,
            "max_results": max_results,
            "tweet.fields": _TWEET_FIELDS,
            "expansions": "author_id",
            "user.fields": "name,username",
        }
        if next_token:
            params["next_token"] = next_token

        result = await client.get("/2/tweets/search/recent", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_recent,
        name="nango_twitter_search_recent",
        description="Search recent tweets (last 7 days) using Twitter search query syntax.",
        args_schema=SearchRecentInput,
    )


def _make_get_user_tweets(client: NangoProxyClient) -> StructuredTool:

    async def _get_user_tweets(
        user_id: str = "",
        max_results: int = 10,
        pagination_token: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "max_results": max_results,
            "tweet.fields": _TWEET_FIELDS,
        }
        if pagination_token:
            params["pagination_token"] = pagination_token

        result = await client.get(f"/2/users/{user_id}/tweets", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_user_tweets,
        name="nango_twitter_get_user_tweets",
        description="Get recent tweets posted by a specific user.",
        args_schema=GetUserTweetsInput,
    )


def _make_get_user(client: NangoProxyClient) -> StructuredTool:

    async def _get_user(username: str = "") -> str:
        result = await client.get(
            f"/2/users/by/username/{username}",
            params={"user.fields": _USER_FIELDS},
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_user,
        name="nango_twitter_get_user",
        description="Look up a Twitter user by their username / handle.",
        args_schema=GetUserInput,
    )


def _make_like_tweet(client: NangoProxyClient) -> StructuredTool:

    async def _like_tweet(user_id: str = "", tweet_id: str = "") -> str:
        result = await client.post(
            f"/2/users/{user_id}/likes",
            json_body={"tweet_id": tweet_id},
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_like_tweet,
        name="nango_twitter_like_tweet",
        description="Like a tweet on behalf of the authenticated user.",
        args_schema=LikeTweetInput,
    )


def _make_unlike_tweet(client: NangoProxyClient) -> StructuredTool:

    async def _unlike_tweet(user_id: str = "", tweet_id: str = "") -> str:
        result = await client.delete(f"/2/users/{user_id}/likes/{tweet_id}")
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_unlike_tweet,
        name="nango_twitter_unlike_tweet",
        description="Remove a like from a tweet.",
        args_schema=UnlikeTweetInput,
    )


def _make_retweet(client: NangoProxyClient) -> StructuredTool:

    async def _retweet(user_id: str = "", tweet_id: str = "") -> str:
        result = await client.post(
            f"/2/users/{user_id}/retweets",
            json_body={"tweet_id": tweet_id},
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_retweet,
        name="nango_twitter_retweet",
        description="Retweet a tweet on behalf of the authenticated user.",
        args_schema=RetweetInput,
    )


def _make_unretweet(client: NangoProxyClient) -> StructuredTool:

    async def _unretweet(user_id: str = "", source_tweet_id: str = "") -> str:
        result = await client.delete(
            f"/2/users/{user_id}/retweets/{source_tweet_id}",
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_unretweet,
        name="nango_twitter_unretweet",
        description="Remove a retweet (undo retweet).",
        args_schema=UnretweetInput,
    )


def _make_follow_user(client: NangoProxyClient) -> StructuredTool:

    async def _follow_user(user_id: str = "", target_user_id: str = "") -> str:
        result = await client.post(
            f"/2/users/{user_id}/following",
            json_body={"target_user_id": target_user_id},
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_follow_user,
        name="nango_twitter_follow_user",
        description="Follow a Twitter user.",
        args_schema=FollowUserInput,
    )


def _make_unfollow_user(client: NangoProxyClient) -> StructuredTool:

    async def _unfollow_user(
        source_user_id: str = "",
        target_user_id: str = "",
    ) -> str:
        result = await client.delete(
            f"/2/users/{source_user_id}/following/{target_user_id}",
        )
        data = result.get("data", result)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_unfollow_user,
        name="nango_twitter_unfollow_user",
        description="Unfollow a Twitter user.",
        args_schema=UnfollowUserInput,
    )


def _make_get_followers(client: NangoProxyClient) -> StructuredTool:

    async def _get_followers(
        user_id: str = "",
        max_results: int = 100,
        pagination_token: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "max_results": max_results,
            "user.fields": _USER_FIELDS,
        }
        if pagination_token:
            params["pagination_token"] = pagination_token

        result = await client.get(f"/2/users/{user_id}/followers", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_followers,
        name="nango_twitter_get_followers",
        description="Get a list of users who follow the specified user.",
        args_schema=GetFollowersInput,
    )


def _make_get_following(client: NangoProxyClient) -> StructuredTool:

    async def _get_following(
        user_id: str = "",
        max_results: int = 100,
        pagination_token: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "max_results": max_results,
            "user.fields": _USER_FIELDS,
        }
        if pagination_token:
            params["pagination_token"] = pagination_token

        result = await client.get(f"/2/users/{user_id}/following", params=params)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_following,
        name="nango_twitter_get_following",
        description="Get a list of users the specified user is following.",
        args_schema=GetFollowingInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_twitter_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Twitter / X API v2 tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_get_me(client),
        _make_create_tweet(client),
        _make_delete_tweet(client),
        _make_get_tweet(client),
        _make_search_recent(client),
        _make_get_user_tweets(client),
        _make_get_user(client),
        _make_like_tweet(client),
        _make_unlike_tweet(client),
        _make_retweet(client),
        _make_unretweet(client),
        _make_follow_user(client),
        _make_unfollow_user(client),
        _make_get_followers(client),
        _make_get_following(client),
    ]
