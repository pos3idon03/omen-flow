"""ChannelManager: activate, deactivate, and manage trigger channels.

Telegram and Slack both connect with a bot token (Slack also with a signing
secret).
"""

import asyncio
import os
import secrets
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

import httpx
from postgrest.exceptions import APIError

from app.dal import trigger_channel_dal
from app.features.channels import slack_client, telegram_header
from app.features.channels.channel_secrets import (
    SECRET_FIELDS,
    SENDER_FIELD,
    SERVER_FIELDS,
    get_secret,
    merge_config,
    scrub,
)
from app.features.channels.slack_client import SlackError
from app.utils.config import get_telegram_api_url
from app.utils.errors import TriggerActivationError
from app.utils.logger import get_logger

logger = get_logger(__name__)


_HTTP_TIMEOUT = 30.0
_INVALID_UUID = "22P02"  # Postgres: invalid text representation
_HTTP_ERRORS = (httpx.HTTPError, httpx.InvalidURL)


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


def _new_channel_data(data: dict[str, Any]) -> dict[str, Any]:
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
    return channel_data


async def create_channel(data: dict[str, Any]) -> dict[str, Any]:
    return await trigger_channel_dal.create_channel(_new_channel_data(data))


async def create_and_activate_channel(data: dict[str, Any]) -> dict[str, Any]:
    """Verify the credentials, register the webhook, then insert the channel active.

    Nothing is stored when the service refuses the credentials, so a failed
    first try leaves no row behind and cannot disturb a retry.
    """
    channel_data = _new_channel_data(data)
    candidate, update_data = await _prepare_activation(channel_data, {}, stored=False)
    channel_data.update(update_data)
    channel_data["config"] = candidate["config"]
    try:
        created = await trigger_channel_dal.create_channel(channel_data)
    except Exception:
        await _undo_registration(None, candidate)
        raise
    logger.info(
        "Channel activated: id=%s, type=%s", created["id"], channel_data["channel_type"],
    )
    return created


async def update_channel(
    channel_id: str, data: dict[str, Any],
) -> dict[str, Any]:
    update_data: dict[str, Any] = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if "config" in data and data["config"] is not None:
        stored = await trigger_channel_dal.get_channel(channel_id)
        if not stored:
            raise TriggerActivationError(f"Channel {channel_id} not found")
        if stored.get("is_active") and _has_new_secret(stored["channel_type"], data["config"]):
            # A running bot gets a new secret only after the service accepts it.
            await activate_channel(channel_id, config=data["config"])
        else:
            merged = merge_config(
                stored["channel_type"], stored.get("config") or {}, data["config"],
            )
            if stored["channel_type"] == "slack" and _has_new_secret(
                "slack", {"bot_token": data["config"].get("bot_token")},
            ) and _has_new_secret("slack", {"signing_secret": data["config"].get("signing_secret")}):
                # A whole new bot: the next activation records who it is.
                merged = {k: v for k, v in merged.items() if k not in SERVER_FIELDS}
            update_data["config"] = merged
            if stored["channel_type"] == "telegram" and _has_new_secret("telegram", data["config"]):
                new_token = get_secret({"config": merged}, "bot_token")
                if not _same_telegram_bot(get_secret(stored, "bot_token"), new_token):
                    # A different bot, or an unknown one: its old webhook may still
                    # point here, so the old key must not carry over.
                    update_data["event_key"] = None
                    update_data["watch_resource"] = None
    if "name" in data and data["name"] is not None:
        update_data["name"] = data["name"]
    if "llm_config_id" in data:
        update_data["llm_config_id"] = data["llm_config_id"]

    result = await trigger_channel_dal.update_channel(channel_id, update_data)
    if not result:
        raise TriggerActivationError(f"Channel {channel_id} not found")
    return result


async def delete_user_channels(user_id: str, channel_type: str) -> bool:
    """Delete every bot of ``channel_type`` the caller owns, unregistering Telegram first.

    Rows are found by owner and type only; a shared channel (no owner) never
    matches. Returns False when the user has none.
    """
    if not user_id:
        return False
    rows = [
        ch for ch in await trigger_channel_dal.list_by_user(user_id)
        if ch.get("channel_type") == channel_type and ch.get("user_id") == user_id
    ]
    deleted = False
    for channel in rows:
        if channel.get("is_active"):
            await deactivate_channel(channel["id"])
        deleted = await trigger_channel_dal.delete_user_channel(channel["id"], user_id) or deleted
    return deleted


async def delete_channel(channel_id: str) -> bool:
    channel = await trigger_channel_dal.get_channel(channel_id)
    if channel and channel.get("is_active"):
        await deactivate_channel(channel_id)
    return await trigger_channel_dal.delete_channel(channel_id)


async def get_channel(channel_id: str) -> dict[str, Any] | None:
    return await trigger_channel_dal.get_channel(channel_id)


async def get_shared_slack_bot(
    bot_id: str, *, require_active: bool = True,
) -> dict[str, Any] | None:
    """The shared Slack bot ``bot_id``, or None when it may not handle approvals.

    Shared bots have no owner. A bot a user added for themselves never counts.
    """
    try:
        channel = await trigger_channel_dal.get_channel(bot_id)
    except APIError as exc:
        if exc.code == _INVALID_UUID:  # ids come from saved settings and can be anything
            return None
        raise
    if (
        not channel
        or channel.get("channel_type") != "slack"
        or channel.get("user_id") is not None
        or (require_active and not channel.get("is_active"))
    ):
        return None
    return channel


async def list_channels() -> list[dict[str, Any]]:
    return await trigger_channel_dal.list_channels()


def _has_new_secret(channel_type: str, incoming: dict[str, Any]) -> bool:
    return any(
        isinstance(incoming.get(f), str) and incoming[f].strip()
        for f in SECRET_FIELDS.get(channel_type, ())
    )


async def _prepare_activation(
    channel: dict[str, Any], incoming: dict[str, Any], *, stored: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify credentials and register the webhook; store nothing.

    ``stored`` is False for a channel not yet in the database, which has no
    earlier bot to compare with.

    Returns the channel as it would be stored and the columns to write.
    """
    channel_type = channel["channel_type"]
    candidate = {
        **channel,
        "config": merge_config(channel_type, channel.get("config") or {}, incoming),
    }
    if channel_type == "slack":
        identity = await _verify_slack(candidate)
        previous_bot = (channel.get("config") or {}).get("bot_user_id")
        if (
            previous_bot
            and previous_bot != identity.bot_user_id
            and not _has_new_secret("slack", {"signing_secret": incoming.get("signing_secret")})
        ):
            raise TriggerActivationError(
                "This token belongs to a different Slack bot; "
                "send its signing_secret in the same request"
            )
        candidate["config"] = merge_config(
            "slack", candidate["config"], {}, server_values=asdict(identity),
        )
        same_bot = previous_bot == identity.bot_user_id
    else:
        same_bot = _same_telegram_bot(get_secret(channel, "bot_token"), get_secret(candidate, "bot_token"))
    if not same_bot:
        candidate["config"].pop(SENDER_FIELD, None)  # the new one was not paired yet

    event_key, watch_resource = await _register_watch(
        channel_type, candidate, previous=channel if stored else None,
    )
    update_data: dict[str, Any] = {
        "is_active": True,
        "event_key": event_key,
        "watch_resource": watch_resource,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if candidate["config"] != (channel.get("config") or {}):
        update_data["config"] = candidate["config"]
    return candidate, update_data


async def activate_channel(
    channel_id: str, *, config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register the external webhook and mark the channel active.

    ``config`` may carry a new ``bot_token`` (and ``signing_secret``). It is
    stored only after the service has accepted it, so a bad token never
    replaces a working connection. Without a new secret, an already active
    channel is returned as it is, except for an older registration with
    Telegram, which is renewed (see ``telegram_header``).
    """
    channel = await trigger_channel_dal.get_channel(channel_id)
    if not channel:
        raise TriggerActivationError(f"Channel {channel_id} not found")

    channel_type = channel["channel_type"]
    incoming = config or {}
    is_older = channel_type == "telegram" and channel.get("watch_resource") != telegram_header.REGISTERED
    if channel.get("is_active") and not _has_new_secret(channel_type, incoming) and not is_older:
        return channel

    candidate, update_data = await _prepare_activation(channel, incoming)
    try:
        result = await trigger_channel_dal.update_channel(channel_id, update_data)
        if not result:
            raise TriggerActivationError(f"Channel {channel_id} not found")
    except Exception:
        await _undo_registration(channel, candidate)
        raise

    if channel.get("is_active") and _replaced_bot(channel, candidate):
        # A different bot replaced the old one: stop it calling this server.
        await _unregister_watch(channel_type, channel)
    logger.info(
        "Channel activated: id=%s, type=%s", channel_id, channel_type,
    )
    return result


def _telegram_bot_id(token: str) -> str:
    """Telegram's bot id is the part of the token before the colon."""
    return token.partition(":")[0]


def _same_telegram_bot(old_token: str, new_token: str) -> bool:
    """True when both tokens are readable and belong to the same bot."""
    return bool(old_token and new_token) and _telegram_bot_id(old_token) == _telegram_bot_id(new_token)


def _replaced_bot(before: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """True when the candidate is a different, known-before bot than the one running."""
    if candidate["channel_type"] != "telegram":
        return False
    old = get_secret(before, "bot_token")
    return bool(old) and not _same_telegram_bot(old, get_secret(candidate, "bot_token"))


async def _undo_registration(
    before: dict[str, Any] | None, candidate: dict[str, Any],
) -> None:
    """Best effort: after a failed database write, remove a new Telegram bot's webhook.

    The same bot keeps its webhook (same key), so nothing needs undoing for it.
    Slack registers nothing remotely.
    """
    if candidate["channel_type"] != "telegram":
        return
    new_token = get_secret(candidate, "bot_token")
    if before and _same_telegram_bot(get_secret(before, "bot_token"), new_token) and before.get("event_key"):  # same bot, same key
        return
    try:
        await _telegram_call(new_token, "deleteWebhook")
    except Exception as exc:
        logger.warning("Could not undo Telegram webhook: %s", type(exc).__name__)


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
    channel_type: str, channel: dict[str, Any], previous: dict[str, Any] | None = None,
) -> tuple[str, str]:
    if channel_type == "telegram":
        token = get_secret(channel, "bot_token")
        old_token = get_secret(previous, "bot_token") if previous else ""
        same_bot = _same_telegram_bot(old_token, token)
        has_key = bool((previous or {}).get("event_key"))
        return await _register_telegram_webhook(
            channel["id"], token,
            # The same bot keeps its key, so overlapping activations agree on it.
            event_key=(previous or {}).get("event_key") if same_bot else None,
            # Without a stored key, nothing says this bot's webhook is ours yet.
            new_bot=not (same_bot and has_key),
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
        if exc.unreachable:
            raise TriggerActivationError(
                "Slack could not be reached; try again in a moment"
            ) from None
        if exc.code == "not_a_bot_token":
            raise TriggerActivationError(
                "That is not a bot token; use the Bot User OAuth Token (xoxb-...)"
            ) from None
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


class _TelegramUncertain(TriggerActivationError):
    """A Telegram call failed in a way that leaves its outcome unknown."""


def _webhook_payload(event_key: str) -> dict[str, str]:
    return {
        "url": f"{webhook_base_url()}/webhooks/telegram/{event_key}",
        "secret_token": telegram_header.header_secret(event_key),
    }


async def _telegram_call(
    bot_token: str, method: str, payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Call the Telegram Bot API; return the reply, or raise TriggerActivationError.

    Errors name the method and exception type only: httpx messages can embed
    the URL, which holds the token.
    """
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.post(
                f"{get_telegram_api_url()}/bot{bot_token}/{method}", json=payload,
            )
            body = resp.json()
    except (*_HTTP_ERRORS, ValueError) as exc:
        raise _TelegramUncertain(
            f"Telegram {method} request failed: {type(exc).__name__}"
        ) from None
    if not isinstance(body, dict):
        raise _TelegramUncertain(f"Telegram {method} returned an unreadable reply")
    if not body.get("ok"):
        description = scrub(str(body.get("description", "unknown error")), bot_token)
        raise TriggerActivationError(f"Telegram {method} failed: {description}")
    return body


_telegram_names: dict[str, str] = {}  # by bot id, for as long as this process runs
_NAME_TIMEOUT = 5.0  # seconds, for the whole call


async def telegram_bot_name(channel: dict[str, Any]) -> str:
    """The username of the bot, without "@". Empty when Telegram does not say it in time."""
    token = get_secret(channel, "bot_token")
    bot_id = _telegram_bot_id(token)
    if token and bot_id not in _telegram_names:
        try:
            async with asyncio.timeout(_NAME_TIMEOUT):
                name = ((await _telegram_call(token, "getMe")).get("result") or {}).get("username")
        except (TriggerActivationError, TimeoutError) as exc:
            logger.warning("Telegram bot name not read: channel=%s error=%s", channel.get("id"), type(exc).__name__)
            return ""
        if name:
            _telegram_names[bot_id] = name
    return _telegram_names.get(bot_id, "")


async def _register_telegram_webhook(
    channel_id: str,
    bot_token: str,
    *,
    event_key: str | None = None,
    new_bot: bool = True,
) -> tuple[str, str]:
    if not bot_token:
        raise TriggerActivationError(
            "Telegram channel requires a bot_token (get one from @BotFather)"
        )

    _require_public_https_url()
    webhook_secret = event_key or uuid.uuid4().hex
    try:
        await _telegram_call(bot_token, "setWebhook", _webhook_payload(webhook_secret))
    except _TelegramUncertain:
        if new_bot:
            # The call may have gone through: do not leave a webhook behind.
            try:
                await _telegram_call(bot_token, "deleteWebhook")
            except TriggerActivationError as exc:
                logger.warning("Could not clean up Telegram webhook: %s", type(exc).__name__)
        raise

    logger.info("Telegram channel webhook registered: channel=%s", channel_id)
    return webhook_secret, telegram_header.REGISTERED


async def _delete_telegram_webhook(channel: dict[str, Any]) -> None:
    bot_token = get_secret(channel, "bot_token")
    if not bot_token:
        logger.warning(
            "No usable bot_token for channel %s, cannot delete webhook", channel["id"],
        )
        return

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{get_telegram_api_url()}/bot{bot_token}/deleteWebhook",
        )
        if resp.is_success:
            logger.info("Telegram channel webhook removed: %s", channel["id"])
        else:
            logger.warning(
                "Telegram deleteWebhook failed: channel=%s status=%s",
                channel["id"], resp.status_code,
            )
