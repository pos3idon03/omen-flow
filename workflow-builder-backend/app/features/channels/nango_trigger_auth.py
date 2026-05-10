"""Resolve Nango OAuth credentials for trigger/channel activation.

Maps each TriggerService to its Nango source_tool and provider_config_key,
then fetches a fresh access token via the Nango connection API.
"""

from typing import Any

from app.dal import nango_connection_dal
from app.utils.errors import TriggerActivationError
from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

TRIGGER_SERVICE_TO_NANGO: dict[str, dict[str, str]] = {
    "gmail": {
        "source_tool": "nango_gmail_toolkit",
        "provider_config_key": "google-mail",
    },
    "outlook": {
        "source_tool": "nango_outlook_toolkit",
        "provider_config_key": "outlook",
    },
    "telegram": {
        "source_tool": "nango_telegram_toolkit",
        "provider_config_key": "telegram",
    },
    "whatsapp": {
        "source_tool": "nango_whatsapp_toolkit",
        "provider_config_key": "whatsapp-business",
    },
    "google_calendar": {
        "source_tool": "nango_google_calendar_toolkit",
        "provider_config_key": "google-calendar",
    },
}


async def get_nango_connection(
    user_id: str,
    trigger_service: str,
) -> dict[str, Any]:
    """Return the Nango connection row for a trigger service.

    Raises TriggerActivationError if the service is not Nango-backed
    or no connection exists for the user.
    """
    mapping = TRIGGER_SERVICE_TO_NANGO.get(trigger_service)
    if not mapping:
        raise TriggerActivationError(
            f"Service '{trigger_service}' is not backed by Nango OAuth"
        )

    source_tool = mapping["source_tool"]
    conn = await nango_connection_dal.get_connection(user_id, source_tool)
    if not conn:
        raise TriggerActivationError(
            f"No Nango connection found for {trigger_service}. "
            "Please connect the account in Settings first."
        )
    return conn


async def get_nango_access_token(
    user_id: str,
    trigger_service: str,
) -> str:
    """Fetch a fresh OAuth access token for a trigger service via Nango."""
    conn = await get_nango_connection(user_id, trigger_service)
    mapping = TRIGGER_SERVICE_TO_NANGO[trigger_service]

    client = NangoProxyClient(
        provider_config_key=mapping["provider_config_key"],
        connection_id=conn["connection_id"],
    )
    return await client.get_access_token()


async def get_nango_api_key(
    user_id: str,
    trigger_service: str,
) -> str:
    """Fetch an API key credential (e.g. Telegram bot token) via Nango."""
    conn = await get_nango_connection(user_id, trigger_service)
    mapping = TRIGGER_SERVICE_TO_NANGO[trigger_service]

    client = NangoProxyClient(
        provider_config_key=mapping["provider_config_key"],
        connection_id=conn["connection_id"],
    )
    return await client.get_api_key()


async def get_nango_proxy_client(
    user_id: str,
    trigger_service: str,
) -> NangoProxyClient:
    """Build a NangoProxyClient for a trigger service."""
    conn = await get_nango_connection(user_id, trigger_service)
    mapping = TRIGGER_SERVICE_TO_NANGO[trigger_service]

    return NangoProxyClient(
        provider_config_key=mapping["provider_config_key"],
        connection_id=conn["connection_id"],
    )


def is_nango_backed(trigger_service: str) -> bool:
    """Return True if this trigger service uses Nango for credentials."""
    return trigger_service in TRIGGER_SERVICE_TO_NANGO
