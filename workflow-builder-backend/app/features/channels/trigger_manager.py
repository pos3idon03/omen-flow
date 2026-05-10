"""TriggerManager: register, activate, deactivate, and renew external event watches.

Uses Nango-managed OAuth tokens for Gmail, Outlook, WhatsApp, and Google
Calendar.  Telegram continues to use bot_token-based authentication.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.dal import trigger_dal, node_dal
from app.features.channels.nango_trigger_auth import (
    get_nango_access_token,
    is_nango_backed,
)
from app.utils.errors import TriggerActivationError, TriggerNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WEBHOOK_BASE_URL = os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8000")
GOOGLE_PUBSUB_TOPIC = os.environ.get("GOOGLE_PUBSUB_TOPIC", "")
GOOGLE_PUBSUB_PROJECT_ID = os.environ.get("GOOGLE_PUBSUB_PROJECT_ID", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
TELEGRAM_BOT_API = "https://api.telegram.org"

_HTTP_TIMEOUT = 30.0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def activate_trigger(
    workflow_id: str,
    trigger_node_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Activate a single trigger for a workflow.

    When ``trigger_node_id`` is given, only that trigger is activated.
    Otherwise the first trigger node found is used.
    ``user_id`` is required for Nango-backed services so we can resolve
    the OAuth connection.
    """
    trigger_node = await _resolve_trigger_node(workflow_id, trigger_node_id)
    cfg = trigger_node.get("config", {})
    service = cfg.get("trigger_service", "chat")
    tool_id = cfg.get("tool_id")

    existing = await trigger_dal.get_by_trigger_node(trigger_node["id"])
    if existing and existing.get("is_active"):
        return existing

    event_key, watch_resource, expiration = await _register_watch(
        service, workflow_id, tool_id, cfg, user_id=user_id,
    )

    trigger_config: dict[str, Any] = {**cfg.get("filters", {})}
    if service == "telegram" and cfg.get("bot_token"):
        trigger_config["bot_token"] = cfg["bot_token"]

    data: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "trigger_node_id": trigger_node["id"],
        "trigger_service": service,
        "tool_id": tool_id,
        "event_key": event_key,
        "watch_resource": watch_resource,
        "watch_expiration": expiration.isoformat() if expiration else None,
        "is_active": True,
        "config": trigger_config,
    }

    if existing:
        result = await trigger_dal.update_trigger(existing["id"], {
            "is_active": True,
            "event_key": event_key,
            "watch_resource": watch_resource,
            "watch_expiration": data["watch_expiration"],
            "config": data["config"],
        })
    else:
        result = await trigger_dal.create_trigger(data)

    logger.info("Trigger activated: workflow=%s, service=%s", workflow_id, service)
    return result


async def activate_all_triggers(
    workflow_id: str,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Activate every trigger node in the workflow."""
    trigger_nodes = await _list_trigger_nodes(workflow_id)
    if not trigger_nodes:
        raise TriggerActivationError("Workflow has no trigger nodes")

    results: list[dict[str, Any]] = []
    for node in trigger_nodes:
        result = await activate_trigger(workflow_id, node["id"], user_id=user_id)
        results.append(result)
    return results


async def deactivate_trigger(
    workflow_id: str,
    trigger_node_id: str | None = None,
) -> dict[str, Any]:
    """Deactivate a single trigger for a workflow."""
    if trigger_node_id:
        existing = await trigger_dal.get_by_trigger_node(trigger_node_id)
    else:
        existing = await trigger_dal.get_by_workflow(workflow_id)

    if not existing:
        raise TriggerNotFoundError(workflow_id)

    service = existing.get("trigger_service", "")
    await _unregister_watch(service, existing)

    result = await trigger_dal.update_trigger(existing["id"], {"is_active": False})
    logger.info("Trigger deactivated: workflow=%s, node=%s", workflow_id, existing.get("trigger_node_id"))
    return result


async def deactivate_all_triggers(workflow_id: str) -> list[dict[str, Any]]:
    """Deactivate every active trigger for a workflow."""
    all_triggers = await trigger_dal.list_by_workflow(workflow_id)
    results: list[dict[str, Any]] = []
    for trigger in all_triggers:
        if not trigger.get("is_active"):
            results.append(trigger)
            continue
        service = trigger.get("trigger_service", "")
        await _unregister_watch(service, trigger)
        updated = await trigger_dal.update_trigger(trigger["id"], {"is_active": False})
        results.append(updated)
    logger.info("All triggers deactivated: workflow=%s, count=%d", workflow_id, len(results))
    return results


async def get_trigger_status(workflow_id: str) -> dict[str, Any]:
    """Return the trigger status for all triggers in a workflow."""
    all_triggers = await trigger_dal.list_by_workflow(workflow_id)
    items = []
    for t in all_triggers:
        items.append({
            "trigger_id": t["id"],
            "trigger_node_id": t.get("trigger_node_id"),
            "trigger_service": t.get("trigger_service"),
            "is_active": t.get("is_active", False),
            "event_key": t.get("event_key"),
            "watch_expiration": t.get("watch_expiration"),
        })
    any_active = any(item["is_active"] for item in items)
    return {
        "workflow_id": workflow_id,
        "any_active": any_active,
        "triggers": items,
    }


async def lookup_workflow_for_event(
    service: str, event_key: str,
) -> dict[str, Any] | None:
    """Find the active trigger record for an incoming webhook event."""
    return await trigger_dal.get_by_event_key(service, event_key)


async def renew_expiring_watches(user_id: str | None = None) -> int:
    """Renew watches that expire within the next 12 hours.  Returns count renewed."""
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
    expiring = await trigger_dal.list_expiring(cutoff)
    renewed = 0
    for trigger in expiring:
        try:
            service = trigger["trigger_service"]
            tool_id = trigger.get("tool_id")
            workflow_id = trigger["workflow_id"]
            trigger_cfg = trigger.get("config", {})
            event_key, watch_resource, expiration = await _register_watch(
                service, workflow_id, tool_id, trigger_cfg, user_id=user_id,
            )
            await trigger_dal.update_trigger(trigger["id"], {
                "event_key": event_key,
                "watch_resource": watch_resource,
                "watch_expiration": expiration.isoformat() if expiration else None,
            })
            renewed += 1
        except Exception as exc:
            logger.error("Failed to renew trigger %s: %s", trigger["id"], exc)
    logger.info("Renewed %d/%d expiring watches", renewed, len(expiring))
    return renewed


# ---------------------------------------------------------------------------
# Internals: watch registration per service
# ---------------------------------------------------------------------------


async def _list_trigger_nodes(workflow_id: str) -> list[dict[str, Any]]:
    """Return all trigger nodes for a workflow."""
    nodes = await node_dal.list_nodes_by_workflow(workflow_id)
    return [n for n in nodes if n["node_type"] == "trigger"]


async def _resolve_trigger_node(
    workflow_id: str, trigger_node_id: str | None,
) -> dict[str, Any]:
    """Find a specific trigger node, or the first one in the workflow."""
    if trigger_node_id:
        node = await node_dal.get_node(trigger_node_id)
        if node and node.get("node_type") == "trigger":
            return node
        raise TriggerNotFoundError(trigger_node_id)

    trigger_nodes = await _list_trigger_nodes(workflow_id)
    if not trigger_nodes:
        raise TriggerActivationError("Workflow has no trigger nodes")
    return trigger_nodes[0]


async def _register_watch(
    service: str,
    workflow_id: str,
    tool_id: str | None,
    config: dict[str, Any] | None = None,
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    """Dispatch to the service-specific watch registration.

    Returns (event_key, watch_resource, expiration).
    """
    if service == "gmail":
        return await _register_gmail_watch(workflow_id, tool_id, user_id=user_id)
    elif service == "outlook":
        return await _register_outlook_subscription(workflow_id, tool_id, user_id=user_id)
    elif service == "telegram":
        return await _register_telegram_webhook(workflow_id, tool_id, config or {})
    elif service == "whatsapp":
        return await _register_whatsapp_webhook(user_id=user_id)
    elif service == "google_calendar":
        return await _register_google_calendar_watch(user_id=user_id)
    else:
        raise TriggerActivationError(f"Unsupported trigger service: {service}")


async def _unregister_watch(service: str, trigger: dict[str, Any]) -> None:
    """Best-effort removal of the external watch."""
    try:
        if service == "gmail":
            await _stop_gmail_watch(trigger)
        elif service == "outlook":
            await _delete_outlook_subscription(trigger)
        elif service == "telegram":
            await _delete_telegram_webhook(trigger)
        elif service in ("whatsapp", "google_calendar", "chat"):
            pass
    except Exception as exc:
        logger.warning("Failed to unregister %s watch: %s", service, exc)


# ---------------------------------------------------------------------------
# Gmail: Google Pub/Sub watch via Nango OAuth
# ---------------------------------------------------------------------------


async def _register_gmail_watch(
    workflow_id: str,
    tool_id: str | None,
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    if not GOOGLE_PUBSUB_TOPIC:
        raise TriggerActivationError("GOOGLE_PUBSUB_TOPIC not configured")

    access_token = await _resolve_access_token("gmail", tool_id, user_id)

    from google.oauth2.credentials import Credentials as GoogleCredentials
    from googleapiclient.discovery import build as build_google_service

    creds = GoogleCredentials(token=access_token)
    service = build_google_service("gmail", "v1", credentials=creds)
    body = {
        "topicName": f"projects/{GOOGLE_PUBSUB_PROJECT_ID}/topics/{GOOGLE_PUBSUB_TOPIC}",
        "labelIds": ["INBOX"],
    }
    resp = service.users().watch(userId="me", body=body).execute()

    email_address = _extract_gmail_email(service)
    history_id = str(resp.get("historyId", ""))
    expiration_ms = resp.get("expiration", 0)
    expiration = datetime.fromtimestamp(int(expiration_ms) / 1000, tz=timezone.utc) if expiration_ms else None

    logger.info("Gmail watch registered: email=%s, historyId=%s", email_address, history_id)
    return email_address, history_id, expiration


def _extract_gmail_email(service: Any) -> str:
    profile = service.users().getProfile(userId="me").execute()
    return profile.get("emailAddress", "")


async def _stop_gmail_watch(trigger: dict[str, Any]) -> None:
    access_token = await _resolve_access_token_from_trigger(trigger)
    if not access_token:
        logger.warning("Cannot stop Gmail watch: no credentials available")
        return

    from google.oauth2.credentials import Credentials as GoogleCredentials
    from googleapiclient.discovery import build as build_google_service

    creds = GoogleCredentials(token=access_token)
    service = build_google_service("gmail", "v1", credentials=creds)
    service.users().stop(userId="me").execute()
    logger.info("Gmail watch stopped for trigger %s", trigger["id"])


# ---------------------------------------------------------------------------
# Outlook: Microsoft Graph subscriptions via Nango OAuth
# ---------------------------------------------------------------------------


async def _register_outlook_subscription(
    workflow_id: str,
    tool_id: str | None,
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    access_token = await _resolve_access_token("outlook", tool_id, user_id)
    notification_url = f"{WEBHOOK_BASE_URL}/webhooks/outlook"
    expiration = datetime.now(timezone.utc) + timedelta(days=2)

    body = {
        "changeType": "created",
        "notificationUrl": notification_url,
        "resource": "me/mailFolders('Inbox')/messages",
        "expirationDateTime": expiration.isoformat(),
        "clientState": workflow_id,
    }

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            "https://graph.microsoft.com/v1.0/subscriptions",
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()

    subscription_id = data.get("id", "")
    email = await _get_outlook_email(access_token)
    logger.info("Outlook subscription created: id=%s, email=%s", subscription_id, email)
    return email, subscription_id, expiration


async def _get_outlook_email(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.get(
            "https://graph.microsoft.com/v1.0/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.is_success:
            return resp.json().get("mail", resp.json().get("userPrincipalName", ""))
    return ""


async def _delete_outlook_subscription(trigger: dict[str, Any]) -> None:
    sub_id = trigger.get("watch_resource", "")
    if not sub_id:
        return
    access_token = await _resolve_access_token_from_trigger(trigger)
    if not access_token:
        return
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.delete(
            f"https://graph.microsoft.com/v1.0/subscriptions/{sub_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.is_success:
            logger.info("Outlook subscription deleted: %s", sub_id)


# ---------------------------------------------------------------------------
# Telegram: Bot API webhook
# ---------------------------------------------------------------------------


async def _register_telegram_webhook(
    workflow_id: str,
    tool_id: str | None,
    config: dict[str, Any],
) -> tuple[str, str, datetime | None]:
    bot_token = config.get("bot_token", "")
    if not bot_token:
        raise TriggerActivationError(
            "Telegram trigger requires a bot_token (get one from @BotFather)"
        )

    if not WEBHOOK_BASE_URL.startswith("https://"):
        raise TriggerActivationError(
            "Telegram requires an HTTPS webhook URL. "
            "Set WEBHOOK_BASE_URL to a public HTTPS address in your .env "
            "(e.g. an ngrok or Cloudflare tunnel URL)."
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

    logger.info("Telegram webhook registered for workflow %s", workflow_id)
    return webhook_secret, webhook_secret, None


async def _delete_telegram_webhook(trigger: dict[str, Any]) -> None:
    bot_token = trigger.get("config", {}).get("bot_token", "")
    if not bot_token:
        logger.warning("No bot_token in trigger config, cannot delete webhook")
        return

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/deleteWebhook",
        )
        if resp.is_success:
            logger.info("Telegram webhook removed for trigger %s", trigger["id"])


# ---------------------------------------------------------------------------
# WhatsApp Business: Cloud API webhook
# ---------------------------------------------------------------------------


async def _register_whatsapp_webhook(
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    """Register WhatsApp webhook subscription.

    WhatsApp webhooks are configured at the Meta App Dashboard level,
    not via API.  This method verifies the Nango connection exists and
    returns the phone number as the event_key for routing.
    """
    if not user_id:
        raise TriggerActivationError("WhatsApp trigger requires a user_id for Nango credentials")

    from app.features.channels.nango_trigger_auth import get_nango_proxy_client
    client = await get_nango_proxy_client(user_id, "whatsapp")

    try:
        resp = await client.get("v21.0/me/phone_numbers")
        phone_numbers = resp.get("data", [])
        if not phone_numbers:
            raise TriggerActivationError(
                "No phone numbers found for this WhatsApp Business account"
            )
        phone_number = phone_numbers[0].get("display_phone_number", "")
        phone_id = phone_numbers[0].get("id", "")
    except TriggerActivationError:
        raise
    except Exception as exc:
        raise TriggerActivationError(f"Failed to verify WhatsApp connection: {exc}")

    webhook_secret = uuid.uuid4().hex
    logger.info("WhatsApp trigger registered: phone=%s", phone_number)
    return phone_number, webhook_secret, None


# ---------------------------------------------------------------------------
# Google Calendar: push notifications
# ---------------------------------------------------------------------------


async def _register_google_calendar_watch(
    user_id: str | None = None,
) -> tuple[str, str, datetime | None]:
    """Register a Google Calendar push notification channel."""
    if not user_id:
        raise TriggerActivationError("Google Calendar trigger requires a user_id for Nango credentials")

    if not WEBHOOK_BASE_URL.startswith("https://"):
        raise TriggerActivationError(
            "Google Calendar push notifications require an HTTPS webhook URL. "
            "Set WEBHOOK_BASE_URL to a public HTTPS address."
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

    resource_id = resp.get("resourceId", "")

    logger.info("Google Calendar watch registered: channel=%s, resource=%s", channel_id, resource_id)
    return channel_id, resource_id, expiration


# ---------------------------------------------------------------------------
# Token resolution helpers
# ---------------------------------------------------------------------------


async def _resolve_access_token(
    service: str,
    tool_id: str | None,
    user_id: str | None,
) -> str:
    """Get an OAuth access token, preferring Nango when user_id is available."""
    if user_id and is_nango_backed(service):
        return await get_nango_access_token(user_id, service)

    if not tool_id:
        raise TriggerActivationError(
            f"{service} trigger requires either a Nango connection (user_id) "
            "or a tool_id with OAuth credentials"
        )

    from app.dal import tool_dal
    import json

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


async def _resolve_access_token_from_trigger(trigger: dict[str, Any]) -> str | None:
    """Try to get an access token from a trigger record for unregister operations."""
    service = trigger.get("trigger_service", "")
    tool_id = trigger.get("tool_id")

    try:
        return await _resolve_access_token(service, tool_id, user_id=None)
    except Exception:
        return None
