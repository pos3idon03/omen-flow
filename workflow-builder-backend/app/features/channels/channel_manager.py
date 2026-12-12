"""ChannelManager: activate, deactivate, and manage global trigger channels.

Telegram uses bot_token-based authentication.
"""

import os
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from app.dal import trigger_channel_dal
from app.features.channels.channel_secrets import get_secret, merge_config, scrub
from app.utils.errors import TriggerActivationError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WEBHOOK_BASE_URL = os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8000")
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
        "config": merge_config(data["channel_type"], {}, data.get("config") or {}),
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
        stored = await trigger_channel_dal.get_channel(channel_id)
        if not stored:
            raise TriggerActivationError(f"Channel {channel_id} not found")
        update_data["config"] = merge_config(
            stored["channel_type"], stored.get("config") or {}, data["config"],
        )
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


async def activate_channel(channel_id: str) -> dict[str, Any]:
    """Register the external webhook/watch and mark channel as active."""
    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        raise TriggerActivationError(f"Channel {channel_id} not found")

    if channel.get("is_active"):
        return channel

    channel_type = channel["channel_type"]

    event_key, watch_resource = await _register_watch(channel_type, channel)

    update_data: dict[str, Any] = {
        "is_active": True,
        "event_key": event_key,
        "watch_resource": watch_resource,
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


# ---------------------------------------------------------------------------
# Internals: watch registration per service
# ---------------------------------------------------------------------------


async def _register_watch(
    channel_type: str, channel: dict[str, Any],
) -> tuple[str, str]:
    if channel_type == "telegram":
        return await _register_telegram_webhook(
            channel["id"], get_secret(channel, "bot_token"),
        )
    raise TriggerActivationError(
        f"channel type '{channel_type}' cannot be activated; only telegram is supported"
    )


async def _unregister_watch(
    channel_type: str, channel: dict[str, Any],
) -> None:
    try:
        if channel_type == "telegram":
            await _delete_telegram_webhook(channel)
    except Exception as exc:
        # The exception text can embed the request URL, which holds the token.
        logger.warning(
            "Failed to unregister %s channel watch: %s",
            channel_type, type(exc).__name__,
        )


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


async def _register_telegram_webhook(
    channel_id: str,
    bot_token: str,
) -> tuple[str, str]:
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

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.post(
                f"{TELEGRAM_BOT_API}/bot{bot_token}/setWebhook",
                json={"url": webhook_url, "secret_token": webhook_secret},
            )
            body = resp.json()
    except httpx.HTTPError as exc:
        # httpx puts the request URL, and so the token, in its messages.
        raise TriggerActivationError(
            f"Telegram setWebhook request failed: {type(exc).__name__}"
        ) from None
    if not body.get("ok"):
        description = scrub(str(body.get("description", "unknown error")), bot_token)
        raise TriggerActivationError(f"Telegram setWebhook failed: {description}")

    logger.info("Telegram channel webhook registered: channel=%s", channel_id)
    return webhook_secret, webhook_secret


async def _delete_telegram_webhook(channel: dict[str, Any]) -> None:
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning(
            "No usable bot_token for channel %s, cannot delete webhook", channel["id"],
        )
        return

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{TELEGRAM_BOT_API}/bot{bot_token}/deleteWebhook",
        )
        if resp.is_success:
            logger.info("Telegram channel webhook removed: %s", channel["id"])
