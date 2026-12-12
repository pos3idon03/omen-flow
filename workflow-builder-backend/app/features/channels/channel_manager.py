"""ChannelManager: activate, deactivate, and manage trigger channels.

Telegram and Slack both connect with a bot token (Slack also with a signing
secret).
"""

import os
import secrets
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

import httpx

from app.dal import trigger_channel_dal
from app.features.channels import slack_client
from app.features.channels.channel_secrets import (
    SECRET_FIELDS,
    get_secret,
    merge_config,
    scrub,
)
from app.features.channels.slack_client import SlackError
from app.utils.errors import TriggerActivationError
from app.utils.logger import get_logger

logger = get_logger(__name__)

TELEGRAM_BOT_API = "https://api.telegram.org"

_HTTP_TIMEOUT = 30.0


def webhook_base_url() -> str:
    """The public address of this server, read when needed, without a trailing slash."""
    return os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8000").strip().rstrip("/")


def _require_public_https_url() -> str:
    base = webhook_base_url()
    if not base.startswith("https://"):
        raise TriggerActivationError(
            "Telegram and Slack need an HTTPS webhook URL. "
            "Set WEBHOOK_BASE_URL to a public HTTPS address."
        )
    return base


def setup_urls(channel: dict[str, Any]) -> dict[str, str] | None:
    """The URLs the owner pastes into the Slack app, or None (not Slack, no key yet)."""
    key = channel.get("event_key")
    if channel.get("channel_type") != "slack" or not key:
        return None
    base = webhook_base_url()
    return {
        "events": f"{base}/webhooks/slack/{key}/events",
        "interactivity": f"{base}/webhooks/slack/{key}/interactivity",
    }


def is_connected(channel: dict[str, Any] | None) -> bool:
    """True when every secret the channel type needs is stored and readable."""
    if not channel:
        return False
    fields = SECRET_FIELDS.get(channel["channel_type"], ())
    return bool(fields) and all(get_secret(channel, f) for f in fields)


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


async def delete_user_channel(user_id: str, channel_type: str) -> bool:
    """Delete the caller's own bot of ``channel_type``, unregistering Telegram first.

    The row is found by owner and type only; a shared channel (no owner) never
    matches. Returns False when the user has none.
    """
    if not user_id:
        return False
    channel = await trigger_channel_dal.get_by_user_and_type(user_id, channel_type)
    if not channel or channel.get("user_id") != user_id:
        return False
    if channel.get("is_active"):
        await deactivate_channel(channel["id"])
    return await trigger_channel_dal.delete_user_channel(channel["id"], user_id)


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
    channel_id: str, *, config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register the external webhook and mark the channel active.

    ``config`` may carry a new ``bot_token`` (and ``signing_secret``). It is
    stored only after the service has accepted it, so a bad token never
    replaces a working connection. Without a new secret, an already active
    channel is returned as it is.
    """
    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        raise TriggerActivationError(f"Channel {channel_id} not found")

    channel_type = channel["channel_type"]
    incoming = config or {}
    replaces_secret = any(
        isinstance(incoming.get(f), str) and incoming[f].strip()
        for f in SECRET_FIELDS.get(channel_type, ())
    )
    if channel.get("is_active") and not replaces_secret:
        return channel

    candidate = {
        **channel,
        "config": merge_config(channel_type, channel.get("config") or {}, incoming),
    }
    server_values: dict[str, Any] = {}
    if channel_type == "slack":
        server_values = asdict(await _verify_slack(candidate))
        candidate["config"] = merge_config(
            "slack", candidate["config"], {}, server_values=server_values,
        )

    event_key, watch_resource = await _register_watch(channel_type, candidate)

    update_data: dict[str, Any] = {
        "is_active": True,
        "event_key": event_key,
        "watch_resource": watch_resource,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if candidate["config"] != (channel.get("config") or {}):
        update_data["config"] = candidate["config"]

    result = await trigger_channel_dal.update_channel(channel_id, update_data)
    if channel.get("is_active") and get_secret(channel, "bot_token") != get_secret(
        candidate, "bot_token",
    ):
        # A different bot replaced the old one: stop it calling this server.
        await _unregister_watch(channel_type, channel)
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
    if channel_type == "slack":
        return _register_slack(channel)
    raise TriggerActivationError(
        f"channel type '{channel_type}' cannot be activated; "
        "only telegram and slack are supported"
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
# Slack
# ---------------------------------------------------------------------------


async def _verify_slack(channel: dict[str, Any]) -> slack_client.SlackIdentity:
    """Check the stored Slack secrets and ask Slack who the bot is."""
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        raise TriggerActivationError("Slack channel requires a bot_token (xoxb-...)")
    signing_secret = get_secret(channel, "signing_secret")
    if not signing_secret:
        raise TriggerActivationError(
            "Slack channel requires a signing_secret (Basic Information in the Slack app)"
        )
    _require_public_https_url()
    try:
        return await slack_client.auth_test(bot_token)
    except SlackError as exc:
        raise TriggerActivationError(
            f"Slack rejected the bot token: {scrub(exc.code, bot_token, signing_secret)}"
        ) from None


def _register_slack(channel: dict[str, Any]) -> tuple[str, str]:
    """Slack pushes to URLs the owner pastes in; nothing is registered here.

    The key in those URLs is created once and kept through deactivation, so
    the URLs already pasted into Slack stay valid.
    """
    event_key = channel.get("event_key") or secrets.token_urlsafe(32)
    return event_key, event_key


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

    base_url = _require_public_https_url()

    webhook_secret = uuid.uuid4().hex
    webhook_url = f"{base_url}/webhooks/telegram/{webhook_secret}"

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
