"""Telegram Bot API tools backed by Nango proxy.

Each tool wraps a Telegram Bot API endpoint, routing the call through the
Nango proxy so that bot token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "telegram"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class GetMeInput(BaseModel):
    pass


class SendMessageInput(BaseModel):
    chat_id: str = Field(..., description="Unique identifier for the target chat or @channelusername")
    text: str = Field(..., description="Text of the message to be sent (max 4096 characters)")
    parse_mode: Optional[str] = Field(
        default=None,
        description="Mode for parsing entities: MarkdownV2, HTML, or Markdown",
    )
    reply_to_message_id: Optional[int] = Field(
        default=None,
        description="If the message is a reply, ID of the original message",
    )


class GetChatInput(BaseModel):
    chat_id: str = Field(..., description="Unique identifier for the target chat or @channelusername")


class GetUpdatesInput(BaseModel):
    offset: Optional[int] = Field(default=None, description="Identifier of the first update to be returned")
    limit: int = Field(default=10, description="Number of updates to retrieve (1-100)")


class EditMessageInput(BaseModel):
    chat_id: str = Field(..., description="Unique identifier for the target chat or @channelusername")
    message_id: int = Field(..., description="Identifier of the message to edit")
    text: str = Field(..., description="New text of the message (max 4096 characters)")
    parse_mode: Optional[str] = Field(
        default=None,
        description="Mode for parsing entities: MarkdownV2, HTML, or Markdown",
    )


class DeleteMessageInput(BaseModel):
    chat_id: str = Field(..., description="Unique identifier for the target chat or @channelusername")
    message_id: int = Field(..., description="Identifier of the message to delete")


class ForwardMessageInput(BaseModel):
    chat_id: str = Field(..., description="Target chat to forward the message to")
    from_chat_id: str = Field(..., description="Chat where the original message was sent")
    message_id: int = Field(..., description="Message identifier in the chat specified in from_chat_id")


class SendPhotoInput(BaseModel):
    chat_id: str = Field(..., description="Unique identifier for the target chat or @channelusername")
    photo: str = Field(..., description="Photo URL or file_id to send")
    caption: Optional[str] = Field(default=None, description="Photo caption (max 1024 characters)")
    parse_mode: Optional[str] = Field(
        default=None,
        description="Mode for parsing entities in the caption: MarkdownV2, HTML, or Markdown",
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_me(client: NangoProxyClient) -> StructuredTool:

    async def _get_me() -> str:
        result = await client.get("/getMe")
        bot = result.get("result", result)
        return json.dumps({
            "id": bot.get("id"),
            "is_bot": bot.get("is_bot"),
            "first_name": bot.get("first_name"),
            "username": bot.get("username"),
            "can_join_groups": bot.get("can_join_groups"),
            "can_read_all_group_messages": bot.get("can_read_all_group_messages"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_me,
        name="nango_telegram_get_me",
        description="Get basic information about the connected Telegram bot.",
        args_schema=GetMeInput,
    )


def _make_send_message(client: NangoProxyClient) -> StructuredTool:

    async def _send_message(
        chat_id: str = "",
        text: str = "",
        parse_mode: Optional[str] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> str:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_to_message_id:
            payload["reply_to_message_id"] = reply_to_message_id

        result = await client.post("/sendMessage", json_body=payload)
        msg = result.get("result", result)
        return json.dumps({
            "message_id": msg.get("message_id"),
            "chat_id": msg.get("chat", {}).get("id"),
            "text": msg.get("text"),
            "date": msg.get("date"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_send_message,
        name="nango_telegram_send_message",
        description="Send a text message to a Telegram chat, group, or channel.",
        args_schema=SendMessageInput,
    )


def _make_get_chat(client: NangoProxyClient) -> StructuredTool:

    async def _get_chat(chat_id: str = "") -> str:
        result = await client.get("/getChat", params={"chat_id": chat_id})
        chat = result.get("result", result)
        return json.dumps({
            "id": chat.get("id"),
            "type": chat.get("type"),
            "title": chat.get("title"),
            "username": chat.get("username"),
            "first_name": chat.get("first_name"),
            "description": (chat.get("description") or "")[:500],
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_chat,
        name="nango_telegram_get_chat",
        description="Get information about a Telegram chat by chat_id or @username.",
        args_schema=GetChatInput,
    )


def _make_get_updates(client: NangoProxyClient) -> StructuredTool:

    async def _get_updates(
        offset: Optional[int] = None,
        limit: int = 10,
    ) -> str:
        params: dict[str, Any] = {"limit": limit}
        if offset is not None:
            params["offset"] = offset

        result = await client.get("/getUpdates", params=params)
        updates = result.get("result", result)
        if not isinstance(updates, list):
            updates = []

        summaries = []
        for u in updates:
            msg = u.get("message", {})
            summaries.append({
                "update_id": u.get("update_id"),
                "message_id": msg.get("message_id"),
                "from": msg.get("from", {}).get("username"),
                "chat_id": msg.get("chat", {}).get("id"),
                "text": (msg.get("text") or "")[:500],
                "date": msg.get("date"),
            })
        return json.dumps(summaries, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_updates,
        name="nango_telegram_get_updates",
        description="Receive incoming updates (messages) sent to the bot.",
        args_schema=GetUpdatesInput,
    )


def _make_edit_message(client: NangoProxyClient) -> StructuredTool:

    async def _edit_message(
        chat_id: str = "",
        message_id: int = 0,
        text: str = "",
        parse_mode: Optional[str] = None,
    ) -> str:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode

        result = await client.post("/editMessageText", json_body=payload)
        msg = result.get("result", result)
        return json.dumps({
            "message_id": msg.get("message_id"),
            "text": msg.get("text"),
            "date": msg.get("date"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_edit_message,
        name="nango_telegram_edit_message",
        description="Edit the text of a previously sent message.",
        args_schema=EditMessageInput,
    )


def _make_delete_message(client: NangoProxyClient) -> StructuredTool:

    async def _delete_message(
        chat_id: str = "",
        message_id: int = 0,
    ) -> str:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
        }
        result = await client.post("/deleteMessage", json_body=payload)
        ok = result.get("result", result)
        return json.dumps({"ok": ok}, indent=2)

    return StructuredTool.from_function(
        coroutine=_delete_message,
        name="nango_telegram_delete_message",
        description="Delete a message from a chat. The bot must be an admin in groups.",
        args_schema=DeleteMessageInput,
    )


def _make_forward_message(client: NangoProxyClient) -> StructuredTool:

    async def _forward_message(
        chat_id: str = "",
        from_chat_id: str = "",
        message_id: int = 0,
    ) -> str:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "from_chat_id": from_chat_id,
            "message_id": message_id,
        }
        result = await client.post("/forwardMessage", json_body=payload)
        msg = result.get("result", result)
        return json.dumps({
            "message_id": msg.get("message_id"),
            "chat_id": msg.get("chat", {}).get("id"),
            "date": msg.get("date"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_forward_message,
        name="nango_telegram_forward_message",
        description="Forward a message from one chat to another.",
        args_schema=ForwardMessageInput,
    )


def _make_send_photo(client: NangoProxyClient) -> StructuredTool:

    async def _send_photo(
        chat_id: str = "",
        photo: str = "",
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
    ) -> str:
        payload: dict[str, Any] = {"chat_id": chat_id, "photo": photo}
        if caption:
            payload["caption"] = caption
        if parse_mode:
            payload["parse_mode"] = parse_mode

        result = await client.post("/sendPhoto", json_body=payload)
        msg = result.get("result", result)
        return json.dumps({
            "message_id": msg.get("message_id"),
            "chat_id": msg.get("chat", {}).get("id"),
            "date": msg.get("date"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_send_photo,
        name="nango_telegram_send_photo",
        description="Send a photo to a Telegram chat by URL or file_id.",
        args_schema=SendPhotoInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_telegram_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Telegram Bot API tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_get_me(client),
        _make_send_message(client),
        _make_get_chat(client),
        _make_get_updates(client),
        _make_edit_message(client),
        _make_delete_message(client),
        _make_forward_message(client),
        _make_send_photo(client),
    ]
