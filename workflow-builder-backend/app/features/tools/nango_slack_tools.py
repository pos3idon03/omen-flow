"""Slack Web API tools backed by Nango proxy.

Each tool wraps a Slack Web API method, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "slack-mcp"
_API_BASE = "api"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListChannelsInput(BaseModel):
    types: Optional[str] = Field(
        default="public_channel,private_channel",
        description=(
            "Comma-separated channel types to include: "
            "public_channel, private_channel, mpim, im"
        ),
    )
    limit: int = Field(default=100, description="Max channels to return (1-1000)")
    cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response",
    )


class SendMessageInput(BaseModel):
    channel: str = Field(..., description="Channel ID, DM ID, or conversation ID to send the message to")
    text: str = Field(..., description="Message text (supports mrkdwn formatting)")
    thread_ts: Optional[str] = Field(
        default=None,
        description="Timestamp of the parent message to reply in a thread",
    )
    unfurl_links: Optional[bool] = Field(
        default=None,
        description="Whether to enable unfurling of primarily text-based content",
    )


class GetHistoryInput(BaseModel):
    channel: str = Field(..., description="Channel ID to fetch history for")
    limit: int = Field(default=20, description="Number of messages to return (1-1000)")
    cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response",
    )
    oldest: Optional[str] = Field(
        default=None,
        description="Only messages after this Unix timestamp",
    )
    latest: Optional[str] = Field(
        default=None,
        description="Only messages before this Unix timestamp",
    )


class GetThreadInput(BaseModel):
    channel: str = Field(..., description="Channel ID containing the thread")
    ts: str = Field(..., description="Timestamp of the parent message")
    limit: int = Field(default=50, description="Number of replies to return (1-1000)")
    cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response",
    )


class SearchMessagesInput(BaseModel):
    query: str = Field(..., description="Search query string (supports Slack search modifiers)")
    count: int = Field(default=20, description="Number of results to return (1-100)")
    sort: Optional[str] = Field(
        default=None,
        description="Sort order: 'score' (relevance) or 'timestamp'",
    )


class ListUsersInput(BaseModel):
    limit: int = Field(default=100, description="Max users to return (1-1000)")
    cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response",
    )


class GetUserInput(BaseModel):
    user: str = Field(..., description="Slack user ID (e.g. U0123456789)")


class UpdateMessageInput(BaseModel):
    channel: str = Field(..., description="Channel ID containing the message")
    ts: str = Field(..., description="Timestamp of the message to update")
    text: str = Field(..., description="New message text")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_list_channels(client: NangoProxyClient) -> StructuredTool:

    async def _list_channels(
        types: Optional[str] = "public_channel,private_channel",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"limit": min(limit, 1000)}
        if types:
            params["types"] = types
        if cursor:
            params["cursor"] = cursor

        result = await client.post(f"{_API_BASE}/conversations.list", json_body=params)
        channels = result.get("channels", [])
        summaries = [
            {
                "id": ch.get("id"),
                "name": ch.get("name"),
                "is_channel": ch.get("is_channel"),
                "is_private": ch.get("is_private"),
                "is_member": ch.get("is_member"),
                "num_members": ch.get("num_members"),
                "topic": (ch.get("topic", {}).get("value") or "")[:200],
                "purpose": (ch.get("purpose", {}).get("value") or "")[:200],
            }
            for ch in channels
        ]
        return json.dumps(
            {
                "channels": summaries,
                "has_more": bool(result.get("response_metadata", {}).get("next_cursor")),
                "next_cursor": result.get("response_metadata", {}).get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_channels,
        name="nango_slack_list_channels",
        description=(
            "List Slack channels the authenticated user has access to. "
            "Returns channel IDs, names, topics, and membership info."
        ),
        args_schema=ListChannelsInput,
    )


def _make_send_message(client: NangoProxyClient) -> StructuredTool:

    async def _send_message(
        channel: str = "",
        text: str = "",
        thread_ts: Optional[str] = None,
        unfurl_links: Optional[bool] = None,
    ) -> str:
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        if unfurl_links is not None:
            payload["unfurl_links"] = unfurl_links

        result = await client.post(f"{_API_BASE}/chat.postMessage", json_body=payload)
        msg = result.get("message", {})
        return json.dumps(
            {
                "ok": result.get("ok"),
                "channel": result.get("channel"),
                "ts": result.get("ts"),
                "message_text": msg.get("text"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_send_message,
        name="nango_slack_send_message",
        description="Send a message to a Slack channel, DM, or thread.",
        args_schema=SendMessageInput,
    )


def _make_get_history(client: NangoProxyClient) -> StructuredTool:

    async def _get_history(
        channel: str = "",
        limit: int = 20,
        cursor: Optional[str] = None,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "channel": channel,
            "limit": min(limit, 1000),
        }
        if cursor:
            params["cursor"] = cursor
        if oldest:
            params["oldest"] = oldest
        if latest:
            params["latest"] = latest

        result = await client.post(f"{_API_BASE}/conversations.history", json_body=params)
        messages = result.get("messages", [])
        summaries = [
            {
                "ts": m.get("ts"),
                "user": m.get("user"),
                "text": (m.get("text") or "")[:2000],
                "type": m.get("type"),
                "thread_ts": m.get("thread_ts"),
                "reply_count": m.get("reply_count"),
            }
            for m in messages
        ]
        return json.dumps(
            {
                "messages": summaries,
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("response_metadata", {}).get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_history,
        name="nango_slack_get_history",
        description=(
            "Read message history from a Slack channel. "
            "Returns messages with timestamps, authors, and text."
        ),
        args_schema=GetHistoryInput,
    )


def _make_get_thread(client: NangoProxyClient) -> StructuredTool:

    async def _get_thread(
        channel: str = "",
        ts: str = "",
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "channel": channel,
            "ts": ts,
            "limit": min(limit, 1000),
        }
        if cursor:
            params["cursor"] = cursor

        result = await client.post(f"{_API_BASE}/conversations.replies", json_body=params)
        messages = result.get("messages", [])
        summaries = [
            {
                "ts": m.get("ts"),
                "user": m.get("user"),
                "text": (m.get("text") or "")[:2000],
                "thread_ts": m.get("thread_ts"),
            }
            for m in messages
        ]
        return json.dumps(
            {
                "messages": summaries,
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("response_metadata", {}).get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_thread,
        name="nango_slack_get_thread",
        description="Read replies in a Slack thread by channel and parent message timestamp.",
        args_schema=GetThreadInput,
    )


def _make_search_messages(client: NangoProxyClient) -> StructuredTool:

    async def _search_messages(
        query: str = "",
        count: int = 20,
        sort: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "query": query,
            "count": min(count, 100),
        }
        if sort:
            params["sort"] = sort

        result = await client.post(f"{_API_BASE}/search.messages", json_body=params)
        matches_data = result.get("messages", {})
        matches = matches_data.get("matches", []) if isinstance(matches_data, dict) else []
        summaries = [
            {
                "ts": m.get("ts"),
                "channel_id": m.get("channel", {}).get("id"),
                "channel_name": m.get("channel", {}).get("name"),
                "user": m.get("user"),
                "username": m.get("username"),
                "text": (m.get("text") or "")[:2000],
                "permalink": m.get("permalink"),
            }
            for m in matches
        ]
        total = matches_data.get("total", 0) if isinstance(matches_data, dict) else 0
        return json.dumps(
            {
                "total": total,
                "matches": summaries,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search_messages,
        name="nango_slack_search_messages",
        description=(
            "Search Slack messages by keyword or query. "
            "Supports Slack search modifiers like 'in:#channel', 'from:@user'."
        ),
        args_schema=SearchMessagesInput,
    )


def _make_list_users(client: NangoProxyClient) -> StructuredTool:

    async def _list_users(
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"limit": min(limit, 1000)}
        if cursor:
            params["cursor"] = cursor

        result = await client.post(f"{_API_BASE}/users.list", json_body=params)
        members = result.get("members", [])
        summaries = [
            {
                "id": u.get("id"),
                "name": u.get("name"),
                "real_name": u.get("real_name"),
                "display_name": u.get("profile", {}).get("display_name"),
                "email": u.get("profile", {}).get("email"),
                "is_bot": u.get("is_bot"),
                "is_admin": u.get("is_admin"),
                "deleted": u.get("deleted"),
            }
            for u in members
            if not u.get("deleted")
        ]
        return json.dumps(
            {
                "members": summaries,
                "has_more": bool(result.get("response_metadata", {}).get("next_cursor")),
                "next_cursor": result.get("response_metadata", {}).get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_users,
        name="nango_slack_list_users",
        description="List members of the Slack workspace (excludes deleted users).",
        args_schema=ListUsersInput,
    )


def _make_get_user(client: NangoProxyClient) -> StructuredTool:

    async def _get_user(user: str = "") -> str:
        result = await client.post(
            f"{_API_BASE}/users.info",
            json_body={"user": user},
        )
        u = result.get("user", {})
        profile = u.get("profile", {})
        return json.dumps(
            {
                "id": u.get("id"),
                "name": u.get("name"),
                "real_name": u.get("real_name"),
                "display_name": profile.get("display_name"),
                "email": profile.get("email"),
                "title": profile.get("title"),
                "status_text": profile.get("status_text"),
                "is_bot": u.get("is_bot"),
                "is_admin": u.get("is_admin"),
                "tz": u.get("tz"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_user,
        name="nango_slack_get_user",
        description="Get detailed profile information for a Slack user by their user ID.",
        args_schema=GetUserInput,
    )


def _make_update_message(client: NangoProxyClient) -> StructuredTool:

    async def _update_message(
        channel: str = "",
        ts: str = "",
        text: str = "",
    ) -> str:
        payload: dict[str, Any] = {
            "channel": channel,
            "ts": ts,
            "text": text,
        }
        result = await client.post(f"{_API_BASE}/chat.update", json_body=payload)
        return json.dumps(
            {
                "ok": result.get("ok"),
                "channel": result.get("channel"),
                "ts": result.get("ts"),
                "text": result.get("text"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_update_message,
        name="nango_slack_update_message",
        description="Update the text of an existing Slack message.",
        args_schema=UpdateMessageInput,
    )


# ---------------------------------------------------------------------------
# Public builders
# ---------------------------------------------------------------------------

def build_nango_slack_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Slack Web API tools using the REST proxy.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_channels(client),
        _make_send_message(client),
        _make_get_history(client),
        _make_get_thread(client),
        _make_search_messages(client),
        _make_list_users(client),
        _make_get_user(client),
        _make_update_message(client),
    ]


SLACK_MCP_URL = "https://mcp.slack.com/mcp"


async def build_nango_slack_mcp_tools(connection_id: str) -> list[Any]:
    """Discover and create Slack tools via Slack's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with Slack's MCP endpoint at https://mcp.slack.com/mcp.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "slack": {
            "url": SLACK_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d Slack MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
