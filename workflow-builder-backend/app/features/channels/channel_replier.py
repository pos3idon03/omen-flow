"""ChannelReplier: sends messages directly to trigger channels.

Used to deliver interrupt prompts and workflow results to external
channels (Telegram, Gmail, Outlook) without going through the LLM
agent loop.
"""

import json
from typing import Any

import httpx

from app.dal import tool_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

TELEGRAM_BOT_API = "https://api.telegram.org"
_HTTP_TIMEOUT = 30.0


def extract_sender_key(channel_type: str, event_payload: dict[str, Any]) -> str:
    """Derive a stable sender identifier from the trigger event payload."""
    if channel_type == "telegram":
        return str(event_payload.get("chat_id", ""))
    if channel_type == "gmail":
        return str(event_payload.get("from", ""))
    if channel_type == "outlook":
        return str(event_payload.get("from", "") or event_payload.get("resource", ""))
    return ""


async def send_channel_message(
    channel: dict[str, Any],
    channel_type: str,
    recipient_key: str,
    text: str,
    event_payload: dict[str, Any] | None = None,
) -> bool:
    """Send a plain-text message to the original sender on the trigger channel.

    Returns True on success, False on failure (logged but never raised).
    """
    try:
        if channel_type == "telegram":
            return await _send_telegram(channel, recipient_key, text, event_payload)
        if channel_type == "gmail":
            return await _send_gmail(channel, recipient_key, text, event_payload)
        if channel_type == "outlook":
            return await _send_outlook(channel, recipient_key, text, event_payload)
        logger.warning("Unsupported channel type for replier: %s", channel_type)
        return False
    except Exception as exc:
        logger.error(
            "channel_replier failed: type=%s, recipient=%s, error=%s",
            channel_type, recipient_key, exc,
        )
        return False


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


async def _send_telegram(
    channel: dict[str, Any],
    chat_id: str,
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    bot_token = channel.get("config", {}).get("bot_token", "")
    if not bot_token:
        logger.warning("No bot_token in Telegram channel config")
        return False

    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if event_payload and event_payload.get("message_id"):
        payload["reply_to_message_id"] = int(event_payload["message_id"])

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/sendMessage",
            json=payload,
        )
        body = resp.json()
        if not body.get("ok"):
            logger.error("Telegram sendMessage failed: %s", body.get("description"))
            return False

    logger.info("Telegram reply sent to chat_id=%s", chat_id)
    return True


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


async def _send_gmail(
    channel: dict[str, Any],
    recipient_email: str,
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    tool_id = channel.get("config", {}).get("tool_id")
    if not tool_id:
        logger.warning("No tool_id in Gmail channel config")
        return False

    tool = await tool_dal.get_tool(tool_id)
    if not tool or not tool.get("api_key"):
        logger.warning("Gmail tool %s not found or has no credentials", tool_id)
        return False

    from googleapiclient.discovery import build as build_google_service

    from app.utils.oauth_token_manager import get_valid_google_credentials

    creds = await get_valid_google_credentials(
        tool_id, tool["api_key"], scopes=["https://mail.google.com/"],
    )
    service = build_google_service("gmail", "v1", credentials=creds)

    import base64
    from email.mime.text import MIMEText

    subject = ""
    if event_payload:
        original_subject = event_payload.get("subject", "")
        subject = (
            f"Re: {original_subject}"
            if original_subject and not original_subject.startswith("Re:")
            else original_subject
        )

    msg = MIMEText(text)
    msg["to"] = recipient_email
    msg["subject"] = subject or "Workflow notification"

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(
        userId="me", body={"raw": raw},
    ).execute()

    logger.info("Gmail reply sent to %s", recipient_email)
    return True


# ---------------------------------------------------------------------------
# Outlook (O365)
# ---------------------------------------------------------------------------


async def _send_outlook(
    channel: dict[str, Any],
    recipient_email: str,
    text: str,
    event_payload: dict[str, Any] | None,
) -> bool:
    tool_id = channel.get("config", {}).get("tool_id")
    if not tool_id:
        logger.warning("No tool_id in Outlook channel config")
        return False

    tool = await tool_dal.get_tool(tool_id)
    if not tool or not tool.get("api_key"):
        logger.warning("Outlook tool %s not found or has no credentials", tool_id)
        return False

    from app.utils.o365_account import build_account_from_token

    account = build_account_from_token(tool["api_key"], tool_id=tool_id)
    mailbox = account.mailbox()
    message = mailbox.new_message()
    message.to.add(recipient_email)

    subject = "Workflow notification"
    if event_payload:
        original_subject = event_payload.get("subject", "")
        if original_subject:
            subject = (
                f"Re: {original_subject}"
                if not original_subject.startswith("Re:")
                else original_subject
            )

    message.subject = subject
    message.body = text
    message.send()

    logger.info("Outlook reply sent to %s", recipient_email)
    return True
