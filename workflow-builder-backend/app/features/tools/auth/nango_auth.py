"""Business logic for Nango OAuth integration via the Nango REST API."""

import os
from typing import Any

import httpx

from app.dal import nango_connection_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_NANGO_URL = "http://nango-server:3003"
_TIMEOUT = 30.0

NANGO_INTEGRATION_MAP: dict[str, dict[str, str]] = {
    "nango_gmail_toolkit": {
        "integration_id": "google-mail",
        "provider_config_key": "google-mail",
    },
    "nango_google_calendar_toolkit": {
        "integration_id": "google-calendar",
        "provider_config_key": "google-calendar",
    },
    "nango_github_toolkit": {
        "integration_id": "github",
        "provider_config_key": "github",
    },
    "nango_outlook_toolkit": {
        "integration_id": "outlook",
        "provider_config_key": "outlook",
    },
    "nango_linkedin_toolkit": {
        "integration_id": "linkedin",
        "provider_config_key": "linkedin",
    },
    "nango_google_drive_toolkit": {
        "integration_id": "google-drive",
        "provider_config_key": "google-drive",
    },
    "nango_google_sheets_toolkit": {
        "integration_id": "google-drive",
        "provider_config_key": "google-drive",
    },
    "nango_google_docs_toolkit": {
        "integration_id": "google-drive",
        "provider_config_key": "google-drive",
    },
    "nango_google_slides_toolkit": {
        "integration_id": "google-drive",
        "provider_config_key": "google-drive",
    },
    "nango_asana_toolkit": {
        "integration_id": "asana-mcp",
        "provider_config_key": "asana-mcp",
    },
    "nango_telegram_toolkit": {
        "integration_id": "telegram",
        "provider_config_key": "telegram",
    },
    "nango_salesforce_toolkit": {
        "integration_id": "salesforce",
        "provider_config_key": "salesforce",
    },
    "nango_instagram_toolkit": {
        "integration_id": "instagram",
        "provider_config_key": "instagram",
    },
    "nango_zendesk_toolkit": {
        "integration_id": "zendesk",
        "provider_config_key": "zendesk",
    },
    "nango_jira_toolkit": {
        "integration_id": "jira",
        "provider_config_key": "jira",
    },
    "nango_facebook_toolkit": {
        "integration_id": "facebook",
        "provider_config_key": "facebook",
    },
    "nango_notion_toolkit": {
        "integration_id": "notion-mcp",
        "provider_config_key": "notion-mcp",
    },
    "nango_confluence_toolkit": {
        "integration_id": "confluence-lzjj",
        "provider_config_key": "confluence-lzjj",
    },
    "nango_slack_toolkit": {
        "integration_id": "slack-mcp",
        "provider_config_key": "slack-mcp",
    },
    "nango_whatsapp_toolkit": {
        "integration_id": "whatsapp-business",
        "provider_config_key": "whatsapp-business",
    },
    "nango_gitlab_toolkit": {
        "integration_id": "gitlab",
        "provider_config_key": "gitlab",
    },
    "nango_onedrive_toolkit": {
        "integration_id": "one-drive-personal",
        "provider_config_key": "one-drive-personal",
    },
    "nango_twitter_toolkit": {
        "integration_id": "twitter-v2",
        "provider_config_key": "twitter-v2",
    },
    "nango_personio_recruiting_toolkit": {
        "integration_id": "personio-recruiting",
        "provider_config_key": "personio-recruiting",
    },
    "nango_sap_s4hana_toolkit": {
        "integration_id": "sap-odata-basic",
        "provider_config_key": "sap-odata-basic",
    },
    "nango_mailchimp_toolkit": {
        "integration_id": "mailchimp",
        "provider_config_key": "mailchimp",
    },
    "nango_linkedin_org_toolkit": {
        "integration_id": "linkedin-org",
        "provider_config_key": "linkedin-org",
    },
    "nango_atlassian_toolkit": {
        "integration_id": "atlassian-mcp",
        "provider_config_key": "atlassian-mcp",
    },
    "nango_linear_toolkit": {
        "integration_id": "linear",
        "provider_config_key": "linear",
    },
    "nango_figma_toolkit": {
        "integration_id": "figma",
        "provider_config_key": "figma",
    },
    "nango_paypal_toolkit": {
        "integration_id": "paypal",
        "provider_config_key": "paypal",
    },
    "nango_square_toolkit": {
        "integration_id": "squareup",
        "provider_config_key": "squareup",
    },
    "canva_toolkit": {
        "integration_id": "canva",
        "provider_config_key": "canva",
    },
}

VALID_NANGO_SOURCE_TOOLS = frozenset(NANGO_INTEGRATION_MAP.keys())

NANGO_DISPLAY_LABELS: dict[str, str] = {
    "nango_gmail_toolkit": "Gmail",
    "nango_google_calendar_toolkit": "Google Calendar",
    "nango_github_toolkit": "GitHub",
    "nango_outlook_toolkit": "Outlook",
    "nango_linkedin_toolkit": "LinkedIn",
    "nango_google_drive_toolkit": "Google Drive",
    "nango_google_sheets_toolkit": "Google Sheets",
    "nango_google_docs_toolkit": "Google Docs",
    "nango_google_slides_toolkit": "Google Slides",
    "nango_asana_toolkit": "Asana",
    "nango_telegram_toolkit": "Telegram",
    "nango_salesforce_toolkit": "Salesforce",
    "nango_instagram_toolkit": "Instagram",
    "nango_zendesk_toolkit": "Zendesk",
    "nango_jira_toolkit": "Jira",
    "nango_facebook_toolkit": "Facebook",
    "nango_notion_toolkit": "Notion",
    "nango_confluence_toolkit": "Confluence",
    "nango_slack_toolkit": "Slack",
    "nango_whatsapp_toolkit": "WhatsApp",
    "nango_gitlab_toolkit": "GitLab",
    "nango_onedrive_toolkit": "OneDrive",
    "nango_twitter_toolkit": "Twitter / X",
    "nango_personio_recruiting_toolkit": "Personio Recruiting",
    "nango_sap_s4hana_toolkit": "SAP S/4HANA",
    "nango_mailchimp_toolkit": "Mailchimp",
    "nango_linkedin_org_toolkit": "LinkedIn Org",
    "nango_atlassian_toolkit": "Atlassian",
    "nango_linear_toolkit": "Linear",
    "nango_figma_toolkit": "Figma",
    "nango_paypal_toolkit": "PayPal",
    "nango_square_toolkit": "Square",
    "canva_toolkit": "Canva",
}


def _get_server_url() -> str:
    return os.environ.get("NANGO_SERVER_URL", _DEFAULT_NANGO_URL).rstrip("/")


def _get_secret_key() -> str:
    key = os.environ.get("NANGO_SECRET_KEY", "")
    if not key:
        raise RuntimeError("NANGO_SECRET_KEY environment variable is not set")
    return key


def get_integration_info(source_tool: str) -> dict[str, str]:
    """Return integration_id and provider_config_key for a Nango source_tool."""
    info = NANGO_INTEGRATION_MAP.get(source_tool)
    if not info:
        raise ValueError(f"Unknown Nango source_tool: {source_tool}")
    return info


async def create_connect_session(
    user_id: str,
    source_tool: str,
) -> dict[str, Any]:
    """Call Nango's ``POST /connect/sessions`` to create a session token.

    Uses the ``tags`` format required by the Nango API (see
    https://nango.dev/docs/implementation-guides/platform/auth/implement-api-auth).
    Returns the raw response body containing a ``token`` field.
    """
    info = get_integration_info(source_tool)
    base_url = _get_server_url()
    secret = _get_secret_key()

    body: dict[str, Any] = {
        "tags": {"end_user_id": user_id},
        "allowed_integrations": [info["integration_id"]],
    }

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.post(
            f"{base_url}/connect/sessions",
            headers={"Authorization": f"Bearer {secret}"},
            json=body,
        )
        resp.raise_for_status()
        return resp.json()


async def list_connections_for_user(
    user_id: str,
    integration_id: str,
) -> list[dict[str, Any]]:
    """List Nango connections filtered by integration and end-user."""
    base_url = _get_server_url()
    secret = _get_secret_key()

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.get(
            f"{base_url}/connections",
            headers={"Authorization": f"Bearer {secret}"},
            params={
                "integrationId": integration_id,
                "search": user_id,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    connections = data.get("connections", data) if isinstance(data, dict) else data
    if isinstance(connections, list):
        return connections
    return []


async def verify_and_store_connection(
    user_id: str,
    source_tool: str,
) -> dict[str, Any] | None:
    """Verify a Nango connection exists for this user and store it in the DB.

    Returns the stored row on success, or ``None`` if no connection was found.
    """
    info = get_integration_info(source_tool)
    connections = await list_connections_for_user(user_id, info["integration_id"])

    if not connections:
        return None

    conn = connections[0]
    nango_connection_id = conn.get("connection_id") or conn.get("connectionId", "")

    if not nango_connection_id:
        logger.warning(
            "Nango returned a connection without an ID for user=%s source=%s",
            user_id, source_tool,
        )
        return None

    row = await nango_connection_dal.upsert_connection(
        user_id=user_id,
        source_tool=source_tool,
        integration_id=info["integration_id"],
        provider_config_key=info["provider_config_key"],
        connection_id=nango_connection_id,
    )
    logger.info(
        "Stored Nango connection user=%s source=%s connection_id=%s",
        user_id, source_tool, nango_connection_id,
    )
    return row


async def save_connection(
    user_id: str,
    source_tool: str,
    connection_id: str,
) -> dict[str, Any]:
    """Persist a Nango connection ID received from the frontend SDK callback.

    The frontend obtains the ``connectionId`` directly from the Nango
    ``openConnectUI`` ``onEvent`` callback, then sends it here for storage.
    """
    if not connection_id:
        raise ValueError("connection_id must not be empty")
    info = get_integration_info(source_tool)
    row = await nango_connection_dal.upsert_connection(
        user_id=user_id,
        source_tool=source_tool,
        integration_id=info["integration_id"],
        provider_config_key=info["provider_config_key"],
        connection_id=connection_id,
    )
    logger.info(
        "Saved Nango connection user=%s source=%s connection_id=%s",
        user_id, source_tool, connection_id,
    )
    return row


async def delete_nango_connection(
    user_id: str,
    source_tool: str,
) -> bool:
    """Remove a Nango connection from the local DB and optionally from Nango."""
    row = await nango_connection_dal.get_connection(user_id, source_tool)
    if not row:
        return False

    deleted = await nango_connection_dal.delete_connection(user_id, source_tool)

    if deleted:
        try:
            base_url = _get_server_url()
            secret = _get_secret_key()
            info = get_integration_info(source_tool)
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                await client.delete(
                    f"{base_url}/connection/{row['connection_id']}",
                    headers={"Authorization": f"Bearer {secret}"},
                    params={"provider_config_key": info["provider_config_key"]},
                )
        except Exception as exc:
            logger.warning(
                "Failed to delete Nango connection remotely (connection_id=%s): %s",
                row["connection_id"], exc,
            )

    return deleted


async def get_user_nango_status(user_id: str) -> list[dict[str, Any]]:
    """Return connection status for all known Nango integrations."""
    rows = await nango_connection_dal.get_user_connections(user_id)
    connected = {r["source_tool"] for r in rows}
    connected_at = {
        r["source_tool"]: r.get("updated_at") or r.get("created_at")
        for r in rows
    }
    return [
        {
            "source_tool": st,
            "integration_id": info["integration_id"],
            "label": NANGO_DISPLAY_LABELS.get(st, st),
            "connected": st in connected,
            "connected_at": connected_at.get(st),
        }
        for st, info in NANGO_INTEGRATION_MAP.items()
    ]
