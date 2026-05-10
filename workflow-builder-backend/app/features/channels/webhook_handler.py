"""WebhookHandler: processes inbound webhook payloads from external services.

Routes through the global trigger channel routing agent via a persistent
Redis/arq job queue.  Falls back to legacy per-workflow triggers when no
channel is found.
"""

import base64
import json
import os
import time
from typing import Any

from app.dal import trigger_channel_dal, tool_dal
from app.features.channels import attachment_fetcher, channel_replier, trigger_manager
from app.features.queue import queue_manager
from app.features.workflow import workflow_executor
from app.features.workflow.channel_liaison_flow import start_attachment_summary_gate
from app.features.workflow.workflows_liaison_internal import needs_attachment_summary
from app.utils.errors import BackpressureError, RateLimitExceededError
from app.utils.logger import get_logger

WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")

logger = get_logger(__name__)

_DEDUP_TTL_SECONDS = 300


async def _enqueue_routed_or_attachment_gate(
    channel: dict[str, Any],
    channel_type: str,
    incoming_message: str,
    sender_info: dict[str, Any],
    event_payload: dict[str, Any],
    attachments: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """If attachments lack a user description, ask on-channel; else enqueue routing job."""
    att = attachments or []
    if att and needs_attachment_summary(att, None).needs_context:
        sender_key = channel_replier.extract_sender_key(channel_type, event_payload)
        if sender_key:
            return await start_attachment_summary_gate(
                channel,
                str(channel["id"]),
                channel_type,
                sender_key,
                incoming_message,
                event_payload,
                att,
            )
    try:
        result = await queue_manager.enqueue_workflow_trigger(
            channel["id"], channel_type, incoming_message,
            sender_info, event_payload,
            attachments=attachments or None,
        )
    except RateLimitExceededError:
        return {"status": "rate_limited", "channel_id": channel["id"]}
    except BackpressureError:
        return {"status": "overloaded", "detail": "queue is full"}
    return {"status": "accepted", "channel_id": channel["id"], "job_id": result["job_id"]}
_pubsub_processed_ids: dict[str, float] = {}
_gmail_processed_messages: dict[str, float] = {}
_channel_last_history_id: dict[str, str] = {}


def _evict_stale(cache: dict[str, float], ttl: float) -> None:
    """Remove entries older than *ttl* seconds from an in-memory cache."""
    now = time.monotonic()
    stale = [k for k, ts in cache.items() if now - ts > ttl]
    for k in stale:
        del cache[k]


def _is_pubsub_duplicate(message_id: str) -> bool:
    """Return True if this Pub/Sub messageId was already received recently.

    This is the cheapest possible check — runs before any Gmail API call.
    """
    if not message_id:
        return False
    _evict_stale(_pubsub_processed_ids, _DEDUP_TTL_SECONDS)
    if message_id in _pubsub_processed_ids:
        return True
    _pubsub_processed_ids[message_id] = time.monotonic()
    return False


def _is_gmail_duplicate(gmail_message_id: str) -> bool:
    """Return True if this gmail_message_id was already processed recently."""
    if not gmail_message_id:
        return False
    _evict_stale(_gmail_processed_messages, _DEDUP_TTL_SECONDS)
    if gmail_message_id in _gmail_processed_messages:
        return True
    _gmail_processed_messages[gmail_message_id] = time.monotonic()
    return False


def _is_self_sent(email_content: dict[str, Any], channel_email: str) -> bool:
    """Return True if the email was sent from the channel's own address.

    Prevents feedback loops where the workflow's outgoing reply triggers
    a new Pub/Sub notification that re-enters the pipeline.
    """
    if not channel_email:
        return False
    sender = email_content.get("from", "")
    normalized = channel_email.strip().lower()
    return normalized in sender.lower()


async def _fetch_gmail_email_content(
    channel: dict[str, Any],
    history_id: str,
) -> dict[str, Any]:
    """Fetch the latest email subject and snippet from Gmail using the channel credentials.

    Uses a tracked historyId (falling back to the channel's watch_resource)
    so the Gmail history API returns events since the last processed point,
    not since the notification's own historyId which is typically too recent.

    Returns a dict with 'subject', 'snippet', 'from', and also the
    authenticated ``gmail_service`` object and ``gmail_message_id`` so that
    the caller can fetch attachments without re-authenticating.
    Falls back gracefully to empty dict on any error.
    """
    try:
        tool_id = channel.get("config", {}).get("tool_id")
        if not tool_id:
            return {}

        tool = await tool_dal.get_tool(tool_id)
        if not tool or not tool.get("api_key"):
            return {}

        from googleapiclient.discovery import build as build_google_service

        from app.utils.oauth_token_manager import get_valid_google_credentials

        creds = await get_valid_google_credentials(
            tool_id, tool["api_key"], scopes=["https://mail.google.com/"],
        )
        service = build_google_service("gmail", "v1", credentials=creds)

        channel_id = channel.get("id", "")
        query_history_id = _channel_last_history_id.get(channel_id)
        if not query_history_id:
            query_history_id = channel.get("watch_resource", "") or str(history_id)

        history_resp = service.users().history().list(
            userId="me",
            startHistoryId=query_history_id,
            historyTypes=["messageAdded"],
            labelId="INBOX",
        ).execute()

        message_ids: list[str] = []
        for record in history_resp.get("history", []):
            for added in record.get("messagesAdded", []):
                msg = added.get("message", {})
                if "INBOX" in msg.get("labelIds", []):
                    message_ids.append(msg["id"])

        if not message_ids:
            msgs = service.users().messages().list(
                userId="me", labelIds=["INBOX", "UNREAD"], maxResults=1,
            ).execute()
            for m in msgs.get("messages", []):
                message_ids.append(m["id"])

        _channel_last_history_id[channel_id] = str(history_id)

        if not message_ids:
            return {}

        msg_detail = service.users().messages().get(
            userId="me", id=message_ids[0], format="metadata",
            metadataHeaders=["Subject", "From", "Message-ID"],
        ).execute()

        headers = {
            h["name"].lower(): h["value"]
            for h in msg_detail.get("payload", {}).get("headers", [])
        }
        return {
            "subject": headers.get("subject", ""),
            "snippet": msg_detail.get("snippet", ""),
            "from": headers.get("from", ""),
            "message_id": headers.get("message-id", ""),
            "thread_id": msg_detail.get("threadId", ""),
            "gmail_message_id": msg_detail.get("id", ""),
            "gmail_service": service,
        }

    except Exception as exc:
        logger.warning("Failed to fetch Gmail email content for routing: %s", exc)
        return {}


async def handle_gmail_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Process a Google Pub/Sub push notification for Gmail.

    Defence layers (in order):
      0. Pub/Sub messageId dedup — reject redelivered push messages instantly.
      1. Self-send filter — ignore emails from the channel's own address.
      2. Gmail messageId dedup — catch different notifications for the same email.
      3. History-ID tracking keeps the Gmail history API accurate.

    After all checks pass, routes through the global trigger channel routing
    agent.  Falls back to legacy per-workflow triggers when no channel is found.
    """
    message = payload.get("message", {})
    raw_data = message.get("data", "")

    pubsub_msg_id = message.get("message_id") or message.get("messageId", "")
    if _is_pubsub_duplicate(pubsub_msg_id):
        logger.info("Duplicate Pub/Sub message skipped: %s", pubsub_msg_id)
        return {"status": "duplicate_pubsub", "pubsub_message_id": pubsub_msg_id}

    try:
        decoded = json.loads(base64.b64decode(raw_data))
    except Exception as exc:
        logger.error("Failed to decode Gmail Pub/Sub payload: %s", exc)
        return {"status": "error", "detail": "invalid payload"}

    email_address = decoded.get("emailAddress", "")
    history_id = decoded.get("historyId", "")

    channel = await trigger_channel_dal.get_by_event_key("gmail", email_address)
    if channel:
        email_content = await _fetch_gmail_email_content(channel, history_id)

        if _is_self_sent(email_content, email_address):
            logger.info("Self-sent email skipped for %s", email_address)
            return {"status": "self_sent", "email": email_address}

        fetched_gmail_id = email_content.get("gmail_message_id", "")
        if _is_gmail_duplicate(fetched_gmail_id):
            logger.info("Duplicate Gmail message skipped: %s (historyId=%s)", fetched_gmail_id, history_id)
            return {"status": "duplicate", "gmail_message_id": fetched_gmail_id}

        sender_from = email_content.get("from", "")
        sender_info = {
            "email": email_address,
            "from": sender_from,
        }
        event_payload = {
            "emailAddress": email_address,
            "historyId": history_id,
            "from": sender_from,
            "subject": email_content.get("subject", ""),
            "snippet": email_content.get("snippet", ""),
            "thread_id": email_content.get("thread_id", ""),
            "message_id": email_content.get("message_id", ""),
            "gmail_message_id": email_content.get("gmail_message_id", ""),
        }

        attachments: list[dict[str, Any]] = []
        gmail_svc = email_content.get("gmail_service")
        gmail_msg_id = email_content.get("gmail_message_id", "")
        if gmail_svc and gmail_msg_id:
            attachments = await attachment_fetcher.fetch_gmail_attachments(
                gmail_svc, gmail_msg_id,
            )

        if email_content.get("subject") or email_content.get("snippet"):
            incoming_message = (
                f"New email received for {email_address}. "
                f"From: {email_content.get('from', 'unknown')}. "
                f"Subject: {email_content.get('subject', '(no subject)')}. "
                f"Preview: {email_content.get('snippet', '')}"
            )
        else:
            incoming_message = (
                f"New Gmail notification received for {email_address}. "
                f"History ID: {history_id}. "
                "Use your Gmail tools to read the latest unread email and "
                "output its full content."
            )

        return await _enqueue_routed_or_attachment_gate(
            channel, "gmail", incoming_message, sender_info, event_payload, attachments or None,
        )

    trigger = await trigger_manager.lookup_workflow_for_event("gmail", email_address)
    if not trigger:
        logger.warning("No active Gmail trigger/channel for %s", email_address)
        return {"status": "ignored", "detail": "no matching trigger"}

    workflow_id = trigger["workflow_id"]
    event_payload = {"emailAddress": email_address, "historyId": history_id}
    try:
        result = await queue_manager.enqueue_legacy_trigger(workflow_id, "gmail", event_payload)
    except BackpressureError:
        return {"status": "overloaded", "detail": "queue is full"}
    return {"status": "accepted", "workflow_id": workflow_id, "job_id": result["job_id"]}


async def handle_outlook_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Process a Microsoft Graph change notification.

    Checks global trigger channels first, then falls back to legacy triggers.
    """
    notifications = payload.get("value", [])
    triggered: list[str] = []

    for notification in notifications:
        client_state = notification.get("clientState", "")
        resource = notification.get("resource", "")
        change_type = notification.get("changeType", "")

        if change_type != "created":
            continue

        channel = await trigger_channel_dal.get_by_event_key("outlook", client_state)
        if channel:
            sender_info = {"resource": resource}
            event_payload = {
                "resource": resource,
                "changeType": change_type,
                "clientState": client_state,
            }
            incoming_message = (
                f"New Outlook notification received. Resource: {resource}. "
                "Use your Outlook tools to read the latest unread email and "
                "output its full content."
            )

            attachments: list[dict[str, Any]] = []
            try:
                access_token = await _get_outlook_access_token(channel)
                if access_token:
                    attachments = await attachment_fetcher.fetch_outlook_attachments(
                        access_token, resource,
                    )
            except Exception as exc:
                logger.warning("Outlook attachment fetch failed: %s", exc)

            try:
                res = await _enqueue_routed_or_attachment_gate(
                    channel, "outlook", incoming_message,
                    sender_info, event_payload, attachments or None,
                )
                if res.get("status") == "overloaded":
                    logger.warning("Outlook enqueue rejected: queue full")
                    continue
                if res.get("status") == "rate_limited":
                    logger.warning("Outlook rate limited")
                    continue
            except Exception as exc:
                logger.warning("Outlook enqueue failed: %s", exc)
                continue
            triggered.append(channel["id"])
            continue

        trigger = await trigger_manager.lookup_workflow_for_event("outlook", client_state)
        if not trigger and client_state:
            nodes = await _lookup_by_workflow_id(client_state)
            trigger = nodes

        if not trigger:
            logger.warning("No active Outlook trigger for clientState=%s", client_state)
            continue

        workflow_id = trigger["workflow_id"]
        event_payload = {
            "resource": resource,
            "changeType": change_type,
            "clientState": client_state,
        }
        try:
            await queue_manager.enqueue_legacy_trigger(workflow_id, "outlook", event_payload)
        except BackpressureError as exc:
            logger.warning("Outlook legacy enqueue rejected: %s", exc.message)
            continue
        triggered.append(workflow_id)

    return {"status": "accepted", "triggered": triggered}


async def handle_telegram_webhook(
    webhook_secret: str, payload: dict[str, Any],
) -> dict[str, Any]:
    """Process a Telegram Bot API update.

    Handles callback_query (approval button clicks) first, then falls
    through to normal message routing.
    """
    callback_query = payload.get("callback_query")
    if callback_query:
        return await _handle_telegram_callback_query(webhook_secret, callback_query)

    tg_message = payload.get("message", {})
    if not tg_message:
        return {"status": "ignored", "detail": "no message in update"}

    is_bot = tg_message.get("from", {}).get("is_bot", False)
    if is_bot:
        return {"status": "ignored", "detail": "bot message skipped"}

    chat_id = str(tg_message.get("chat", {}).get("id", ""))
    from_user = tg_message.get("from", {}).get("username", "unknown")
    text = tg_message.get("text", "")
    message_id = str(tg_message.get("message_id", ""))

    channel = await trigger_channel_dal.get_by_event_key("telegram", webhook_secret)
    if channel:
        sender_info = {
            "chat_id": chat_id,
            "from": from_user,
            "message_id": message_id,
        }
        event_payload = {
            "chat_id": chat_id,
            "from": from_user,
            "text": text,
            "message_id": message_id,
        }

        tg_attachments: list[dict[str, Any]] = []
        bot_token = channel.get("config", {}).get("bot_token", "")
        if bot_token:
            tg_attachments = await attachment_fetcher.fetch_telegram_attachments(
                bot_token, tg_message,
            )

        return await _enqueue_routed_or_attachment_gate(
            channel, "telegram", text, sender_info, event_payload, tg_attachments or None,
        )

    trigger = await trigger_manager.lookup_workflow_for_event("telegram", webhook_secret)
    if not trigger:
        logger.warning("No active Telegram trigger for secret=%s…", webhook_secret[:8])
        return {"status": "ignored", "detail": "no matching trigger"}

    workflow_id = trigger["workflow_id"]
    event_payload = {
        "chat_id": chat_id,
        "from": from_user,
        "text": text,
        "message_id": message_id,
    }
    try:
        result = await queue_manager.enqueue_legacy_trigger(workflow_id, "telegram", event_payload)
    except BackpressureError:
        return {"status": "overloaded", "detail": "queue is full"}
    return {"status": "accepted", "workflow_id": workflow_id, "job_id": result["job_id"]}


# ---------------------------------------------------------------------------
# Telegram callback query (approval buttons)
# ---------------------------------------------------------------------------


async def _handle_telegram_callback_query(
    webhook_secret: str,
    callback_query: dict[str, Any],
) -> dict[str, Any]:
    """Telegram inline-keyboard callbacks are no longer supported for approvals."""
    logger.info("Telegram callback query received but Telegram approval channel is disabled")
    return {"status": "ignored", "detail": "telegram approval channel is no longer supported"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_outlook_access_token(channel: dict[str, Any]) -> str:
    """Retrieve the Outlook OAuth access token from the channel's tool config."""
    tool_id = channel.get("config", {}).get("tool_id")
    if not tool_id:
        return ""
    tool = await tool_dal.get_tool(tool_id)
    if not tool or not tool.get("api_key"):
        return ""
    token_data = json.loads(tool["api_key"])
    return token_data.get("access_token", "")


async def _lookup_by_workflow_id(workflow_id: str) -> dict[str, Any] | None:
    """Fallback lookup when Outlook uses workflow_id as clientState."""
    from app.dal import trigger_dal
    return await trigger_dal.get_by_workflow(workflow_id)


# ---------------------------------------------------------------------------
# WhatsApp Business Cloud API
# ---------------------------------------------------------------------------


def handle_whatsapp_verification(
    mode: str, token: str, challenge: str,
) -> str | None:
    """Handle Meta webhook verification challenge.

    Returns the challenge string on success, or None on failure.
    """
    if mode == "subscribe" and token == WHATSAPP_VERIFY_TOKEN:
        logger.info("WhatsApp webhook verification succeeded")
        return challenge
    logger.warning("WhatsApp webhook verification failed: mode=%s", mode)
    return None


async def handle_whatsapp_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Process a WhatsApp Business Cloud API webhook payload."""
    triggered: list[str] = []

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if change.get("field") != "messages":
                continue

            messages = value.get("messages", [])
            metadata = value.get("metadata", {})
            phone_number_id = metadata.get("phone_number_id", "")
            display_phone = metadata.get("display_phone_number", "")

            for msg in messages:
                msg_from = msg.get("from", "")
                msg_type = msg.get("type", "")
                msg_id = msg.get("id", "")

                text = ""
                if msg_type == "text":
                    text = msg.get("text", {}).get("body", "")
                elif msg_type == "image":
                    text = msg.get("image", {}).get("caption", "[Image received]")
                elif msg_type == "document":
                    text = msg.get("document", {}).get("caption", "[Document received]")
                else:
                    text = f"[{msg_type} message received]"

                channel = await trigger_channel_dal.get_by_event_key(
                    "whatsapp", display_phone,
                )
                if not channel:
                    channel = await trigger_channel_dal.get_by_event_key(
                        "whatsapp", phone_number_id,
                    )

                if channel:
                    sender_info = {
                        "phone": msg_from,
                        "phone_number_id": phone_number_id,
                        "message_id": msg_id,
                    }
                    event_payload = {
                        "from": msg_from,
                        "phone_number_id": phone_number_id,
                        "display_phone_number": display_phone,
                        "type": msg_type,
                        "text": text,
                        "message_id": msg_id,
                    }
                    incoming_message = (
                        f"New WhatsApp message from {msg_from}: {text}"
                    )

                    try:
                        res = await _enqueue_routed_or_attachment_gate(
                            channel, "whatsapp", incoming_message,
                            sender_info, event_payload, None,
                        )
                        if res.get("status") not in ("overloaded", "rate_limited"):
                            triggered.append(channel["id"])
                    except Exception as exc:
                        logger.warning("WhatsApp enqueue failed: %s", exc)
                    continue

                trigger = await trigger_manager.lookup_workflow_for_event(
                    "whatsapp", display_phone,
                )
                if not trigger:
                    logger.warning(
                        "No active WhatsApp trigger for phone=%s", display_phone,
                    )
                    continue

                workflow_id = trigger["workflow_id"]
                event_payload = {
                    "from": msg_from,
                    "phone_number_id": phone_number_id,
                    "text": text,
                    "message_id": msg_id,
                }
                try:
                    await queue_manager.enqueue_legacy_trigger(
                        workflow_id, "whatsapp", event_payload,
                    )
                    triggered.append(workflow_id)
                except BackpressureError:
                    logger.warning("WhatsApp legacy enqueue rejected: queue full")

    return {"status": "accepted", "triggered": triggered}


# ---------------------------------------------------------------------------
# Google Calendar push notifications
# ---------------------------------------------------------------------------


async def handle_google_calendar_webhook(
    channel_id: str,
    resource_id: str,
    resource_state: str,
) -> dict[str, Any]:
    """Process a Google Calendar push notification.

    Google sends a ``sync`` notification on channel creation and ``exists``
    when events change.  We only process ``exists``.
    """
    if resource_state == "sync":
        logger.info("Google Calendar sync notification for channel=%s", channel_id)
        return {"status": "sync_ack"}

    if resource_state != "exists":
        return {"status": "ignored", "detail": f"unhandled state: {resource_state}"}

    channel = await trigger_channel_dal.get_by_event_key("google_calendar", channel_id)
    if not channel:
        from app.dal import trigger_dal
        trigger = await trigger_dal.get_by_event_key("google_calendar", channel_id)
        if not trigger:
            logger.warning(
                "No active Google Calendar trigger for channel=%s", channel_id,
            )
            return {"status": "ignored", "detail": "no matching trigger"}

        workflow_id = trigger["workflow_id"]
        event_payload = {
            "channel_id": channel_id,
            "resource_id": resource_id,
        }
        try:
            result = await queue_manager.enqueue_legacy_trigger(
                workflow_id, "google_calendar", event_payload,
            )
        except BackpressureError:
            return {"status": "overloaded", "detail": "queue is full"}
        return {"status": "accepted", "workflow_id": workflow_id, "job_id": result["job_id"]}

    sender_info = {"channel_id": channel_id, "resource_id": resource_id}
    event_payload = {
        "channel_id": channel_id,
        "resource_id": resource_id,
        "resource_state": resource_state,
    }
    incoming_message = (
        "Google Calendar event change detected. "
        "Use your Google Calendar tools to check the latest events."
    )

    try:
        result = await _enqueue_routed_or_attachment_gate(
            channel, "google_calendar", incoming_message,
            sender_info, event_payload, None,
        )
    except RateLimitExceededError:
        return {"status": "rate_limited", "channel_id": channel["id"]}
    except BackpressureError:
        return {"status": "overloaded", "detail": "queue is full"}

    return result
