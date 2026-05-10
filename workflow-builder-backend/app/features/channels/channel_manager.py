"""ChannelManager: activate, deactivate, and manage global trigger channels.

Uses Nango-managed OAuth tokens for Gmail, Outlook, WhatsApp, and Google
Calendar.  Telegram continues to use bot_token-based authentication.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.dal import trigger_channel_dal
from app.features.channels.nango_trigger_auth import (
    get_nango_access_token,
    get_nango_proxy_client,
    is_nango_backed,
)
from app.utils.errors import TriggerActivationError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WEBHOOK_BASE_URL = os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8000")
GOOGLE_PUBSUB_TOPIC = os.environ.get("GOOGLE_PUBSUB_TOPIC", "")
GOOGLE_PUBSUB_PROJECT_ID = os.environ.get("GOOGLE_PUBSUB_PROJECT_ID", "")
TELEGRAM_BOT_API = "https://api.telegram.org"

_HTTP_TIMEOUT = 30.0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def create_channel(data: dict[str, Any]) -> dict[str, Any]:
    channel_data = {
        "id": str(uuid.uuid4()),
        "channel_type": data["channel_type"],
        "name": data["name"],
        "config": data.get("config", {}),
        "llm_config_id": data.get("llm_config_id"),
        "is_active": False,
    }
    if "user_id" in data:
        channel_data["user_id"] = data["user_id"]
    return await trigger_channel_dal.create_channel(channel_data)


async def update_channel(
    channel_id: str, data: dict[str, Any],
) -> dict[str, Any]:
    update_data: dict[str, Any] = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if "name" in data and data["name"] is not None:
        update_data["name"] = data["name"]
    if "config" in data and data["config"] is not None:
        update_data["config"] = data["config"]
    if "llm_config_id" in data:
        update_data["llm_config_id"] = data["llm_config_id"]

    result = await trigger_channel_dal.update_channel(channel_id, update_data)
    if not result:
        raise TriggerActivationError(f"Channel {channel_id} not found")
    return result


async def delete_channel(channel_id: str) -> bool:
    channel = await trigger_channel_dal.get_channel(channel_id)
    if channel and channel.get("is_active"):
        await deactivate_channel(channel_id)
    return await trigger_channel_dal.delete_channel(channel_id)


async def get_channel(channel_id: str) -> dict[str, Any] | None:
    return await trigger_channel_dal.get_channel(channel_id)


async def list_channels() -> list[dict[str, Any]]:
    return await trigger_channel_dal.list_channels()


async def activate_channel(
    channel_id: str,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Register the external webhook/watch and mark channel as active.

    ``user_id`` is required for Nango-backed services.
    """
    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        raise TriggerActivationError(f"Channel {channel_id} not found")

    if channel.get("is_active"):
        return channel

    channel_type = channel["channel_type"]
    config = channel.get("config", {})

    effective_user_id = user_id or channel.get("user_id")

    event_key, watch_resource, expiration = await _register_watch(
        channel_type, channel_id, config, user_id=effective_user_id,
    )

    update_data: dict[str, Any] = {
        "is_active": True,
        "event_key": event_key,
        "watch_resource": watch_resource,
        "watch_expiration": expiration.isoformat() if expiration else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    result = await trigger_channel_dal.update_channel(channel_id, update_data)
    logger.info(
        "Channel activated: id=%s, type=%s", channel_id, channel_type,
    )
    return result


async def deactivate_channel(channel_id: str) -> dict[str, Any]:
    """Unregister the external webhook/watch and mark channel as inactive."""
    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        raise TriggerActivationError(f"Channel {channel_id} not found")

    if channel.get("is_active"):
        await _unregister_watch(channel["channel_type"], channel)

    update_data: dict[str, Any] = {
        "is_active": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    result = await trigger_channel_dal.update_channel(channel_id, update_data)
    logger.info("Channel deactivated: id=%s", channel_id)
    return result


async def renew_expiring_channel_watches() -> int:
    """Renew channel watches that expire within the next 12 hours."""
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
    expiring = await trigger_channel_dal.list_expiring(cutoff)
    renewed = 0
    for channel in expiring:
        try:
            channel_type = channel["channel_type"]
            config = channel.get("config", {})
            user_id = channel.get("user_id")
            event_key, watch_resource, expiration = await _register_watch(
                channel_type, channel["id"], config, user_id=user_id,
            )
            await trigger_channel_dal.update_channel(channel["id"], {
                "event_key": event_key,
                "watch_resource": watch_resource,
                "watch_expiration": expiration.isoformat() if expiration else None,
            })
            renewed += 1
        except Exception as exc:
            logger.error("Failed to renew channel %s: %s", channel["id"], exc)
    logger.info("Renewed %d/%d expiring channel watches", renewed, len(expiring))
    return renewed


# ---------------------------------------------------------------------------
# Internals: watch registration per service
# ---------------------------------------------------------------------------


async def _register_watch(
    channel_type: str,
    channel_id: str,
    config: dict[str, Any],
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    if channel_type == "gmail":
        return await _register_gmail_watch(config, user_id=user_id)
    elif channel_type == "outlook":
        return await _register_outlook_subscription(config, user_id=user_id)
    elif channel_type == "telegram":
        return await _register_telegram_webhook(channel_id, config)
    elif channel_type == "whatsapp":
        return await _register_whatsapp_webhook(config, user_id=user_id)
    elif channel_type == "google_calendar":
        return await _register_google_calendar_watch(config, user_id=user_id)
    else:
        raise TriggerActivationError(f"Unsupported channel type: {channel_type}")


async def _unregister_watch(
    channel_type: str, channel: dict[str, Any],
) -> None:
    try:
        if channel_type == "gmail":
            await _stop_gmail_watch(channel)
        elif channel_type == "outlook":
            await _delete_outlook_subscription(channel)
        elif channel_type == "telegram":
            await _delete_telegram_webhook(channel)
        elif channel_type in ("whatsapp", "google_calendar"):
            pass
    except Exception as exc:
        logger.warning("Failed to unregister %s channel watch: %s", channel_type, exc)


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


async def _register_gmail_watch(
    config: dict[str, Any],
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    if not GOOGLE_PUBSUB_TOPIC:
        raise TriggerActivationError("GOOGLE_PUBSUB_TOPIC not configured")

    access_token = await _resolve_channel_access_token("gmail", config, user_id)

    from google.oauth2.credentials import Credentials as GoogleCredentials
    from googleapiclient.discovery import build as build_google_service

    creds = GoogleCredentials(token=access_token)
    service = build_google_service("gmail", "v1", credentials=creds)
    body = {
        "topicName": f"projects/{GOOGLE_PUBSUB_PROJECT_ID}/topics/{GOOGLE_PUBSUB_TOPIC}",
        "labelIds": ["INBOX"],
    }
    resp = service.users().watch(userId="me", body=body).execute()

    profile = service.users().getProfile(userId="me").execute()
    email_address = profile.get("emailAddress", "")
    history_id = str(resp.get("historyId", ""))
    expiration_ms = resp.get("expiration", 0)
    expiration = (
        datetime.fromtimestamp(int(expiration_ms) / 1000, tz=timezone.utc)
        if expiration_ms else None
    )

    logger.info("Gmail channel watch registered: email=%s", email_address)
    return email_address, history_id, expiration


async def _stop_gmail_watch(channel: dict[str, Any]) -> None:
    access_token = await _resolve_channel_access_token_safe("gmail", channel)
    if not access_token:
        logger.warning("Cannot stop Gmail watch: no credentials available")
        return

    from google.oauth2.credentials import Credentials as GoogleCredentials
    from googleapiclient.discovery import build as build_google_service

    creds = GoogleCredentials(token=access_token)
    service = build_google_service("gmail", "v1", credentials=creds)
    service.users().stop(userId="me").execute()
    logger.info("Gmail channel watch stopped: %s", channel["id"])


# ---------------------------------------------------------------------------
# Outlook
# ---------------------------------------------------------------------------


async def _register_outlook_subscription(
    config: dict[str, Any],
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    access_token = await _resolve_channel_access_token("outlook", config, user_id)
    notification_url = f"{WEBHOOK_BASE_URL}/webhooks/outlook"
    expiration = datetime.now(timezone.utc) + timedelta(days=2)

    body = {
        "changeType": "created",
        "notificationUrl": notification_url,
        "resource": "me/mailFolders('Inbox')/messages",
        "expirationDateTime": expiration.isoformat(),
        "clientState": "channel",
    }

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            "https://graph.microsoft.com/v1.0/subscriptions",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()

    subscription_id = data.get("id", "")
    email = await _get_outlook_email(access_token)
    logger.info("Outlook channel subscription created: email=%s", email)
    return email, subscription_id, expiration


async def _get_outlook_email(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.get(
            "https://graph.microsoft.com/v1.0/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.is_success:
            data = resp.json()
            return data.get("mail", data.get("userPrincipalName", ""))
    return ""


async def _delete_outlook_subscription(channel: dict[str, Any]) -> None:
    sub_id = channel.get("watch_resource", "")
    if not sub_id:
        return
    access_token = await _resolve_channel_access_token_safe("outlook", channel)
    if not access_token:
        return
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.delete(
            f"https://graph.microsoft.com/v1.0/subscriptions/{sub_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.is_success:
            logger.info("Outlook channel subscription deleted: %s", sub_id)


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


async def _register_telegram_webhook(
    channel_id: str,
    config: dict[str, Any],
) -> tuple[str, str, datetime | None]:
    bot_token = config.get("bot_token", "")
    if not bot_token:
        raise TriggerActivationError(
            "Telegram channel requires a bot_token (get one from @BotFather)"
        )

    if not WEBHOOK_BASE_URL.startswith("https://"):
        raise TriggerActivationError(
            "Telegram requires an HTTPS webhook URL. "
            "Set WEBHOOK_BASE_URL to a public HTTPS address."
        )

    webhook_secret = uuid.uuid4().hex
    webhook_url = f"{WEBHOOK_BASE_URL}/webhooks/telegram/{webhook_secret}"

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/setWebhook",
            json={"url": webhook_url, "secret_token": webhook_secret},
        )
        body = resp.json()
        if not body.get("ok"):
            raise TriggerActivationError(
                f"Telegram setWebhook failed: {body.get('description', 'unknown error')}"
            )

    logger.info("Telegram channel webhook registered: channel=%s", channel_id)
    return webhook_secret, webhook_secret, None


async def _delete_telegram_webhook(channel: dict[str, Any]) -> None:
    bot_token = channel.get("config", {}).get("bot_token", "")
    if not bot_token:
        logger.warning("No bot_token in channel config, cannot delete webhook")
        return

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/deleteWebhook",
        )
        if resp.is_success:
            logger.info("Telegram channel webhook removed: %s", channel["id"])


# ---------------------------------------------------------------------------
# WhatsApp Business
# ---------------------------------------------------------------------------


async def _register_whatsapp_webhook(
    config: dict[str, Any],
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    """Verify the WhatsApp Nango connection and return routing keys.

    WhatsApp webhooks are configured at the Meta App Dashboard level.
    """
    if not user_id:
        raise TriggerActivationError(
            "WhatsApp channel requires a user_id for Nango credentials"
        )

    client = await get_nango_proxy_client(user_id, "whatsapp")
    try:
        resp = await client.get("v21.0/me/phone_numbers")
        phone_numbers = resp.get("data", [])
        if not phone_numbers:
            raise TriggerActivationError(
                "No phone numbers found for this WhatsApp Business account"
            )
        phone_number = phone_numbers[0].get("display_phone_number", "")
    except TriggerActivationError:
        raise
    except Exception as exc:
        raise TriggerActivationError(f"Failed to verify WhatsApp connection: {exc}")

    webhook_secret = uuid.uuid4().hex
    logger.info("WhatsApp channel registered: phone=%s", phone_number)
    return phone_number, webhook_secret, None


# ---------------------------------------------------------------------------
# Google Calendar
# ---------------------------------------------------------------------------


async def _register_google_calendar_watch(
    config: dict[str, Any],
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    if not user_id:
        raise TriggerActivationError(
            "Google Calendar channel requires a user_id for Nango credentials"
        )

    if not WEBHOOK_BASE_URL.startswith("https://"):
        raise TriggerActivationError(
            "Google Calendar push notifications require an HTTPS webhook URL."
        )

    access_token = await get_nango_access_token(user_id, "google_calendar")

    from google.oauth2.credentials import Credentials as GoogleCredentials
    from googleapiclient.discovery import build as build_google_service

    creds = GoogleCredentials(token=access_token)
    service = build_google_service("calendar", "v3", credentials=creds)

    channel_id = str(uuid.uuid4())
    webhook_url = f"{WEBHOOK_BASE_URL}/webhooks/google-calendar"
    expiration_ms = int((datetime.now(timezone.utc) + timedelta(days=7)).timestamp() * 1000)

    body = {
        "id": channel_id,
        "type": "web_hook",
        "address": webhook_url,
        "expiration": expiration_ms,
    }

    resp = service.events().watch(calendarId="primary", body=body).execute()

    resource_id = resp.get("resourceId", "")
    exp_ms = resp.get("expiration", 0)
    expiration = datetime.fromtimestamp(int(exp_ms) / 1000, tz=timezone.utc) if exp_ms else None

    logger.info("Google Calendar channel watch registered: channel=%s, resource=%s", channel_id, resource_id)
    return channel_id, resource_id, expiration


# ---------------------------------------------------------------------------
# Token resolution helpers
# ---------------------------------------------------------------------------


async def _resolve_channel_access_token(
    service: str,
    config: dict[str, Any],
    user_id: str | None,
) -> str:
    """Resolve an OAuth token for a channel, preferring Nango."""
    if user_id and is_nango_backed(service):
        return await get_nango_access_token(user_id, service)

    tool_id = config.get("tool_id")
    if not tool_id:
        raise TriggerActivationError(
            f"{service} channel requires either a Nango connection (user_id) "
            "or a tool_id with OAuth credentials"
        )

    import json
    from app.dal import tool_dal

    tool = await tool_dal.get_tool(tool_id)
    if not tool or not tool.get("api_key"):
        raise TriggerActivationError(f"{service} tool has no OAuth token")

    if service == "gmail":
        from app.utils.oauth_token_manager import get_valid_google_credentials
        creds = await get_valid_google_credentials(
            tool_id, tool["api_key"], scopes=["https://mail.google.com/"],
        )
        return creds.token

    token_data = json.loads(tool["api_key"])
    return token_data.get("access_token", "")


async def _resolve_channel_access_token_safe(
    service: str, channel: dict[str, Any],
) -> str | None:
    """Try to get an access token, returning None on failure."""
    config = channel.get("config", {})
    user_id = channel.get("user_id")
    try:
        return await _resolve_channel_access_token(service, config, user_id)
    except Exception:
        return None
