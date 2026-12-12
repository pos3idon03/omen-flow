"""TriggerManager: register, activate, deactivate, and renew external event watches.

Telegram uses bot_token-based authentication.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.dal import trigger_dal, node_dal
from app.utils.errors import TriggerActivationError, TriggerNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)

WEBHOOK_BASE_URL = os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8000")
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
    if service == "telegram":
        return await _register_telegram_webhook(workflow_id, tool_id, config or {})
    else:
        raise TriggerActivationError(f"Unsupported trigger service: {service}")


async def _unregister_watch(service: str, trigger: dict[str, Any]) -> None:
    """Best-effort removal of the external watch."""
    try:
        if service == "telegram":
            await _delete_telegram_webhook(trigger)
    except Exception as exc:
        logger.warning("Failed to unregister %s watch: %s", service, exc)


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
