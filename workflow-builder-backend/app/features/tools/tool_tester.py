"""Live connection testing for tools."""

import json
import os
from typing import Any

from app.dal import tool_dal
from app.features.tracing.tracing_projects import get_playground_project_name, project_scope
from app.utils.errors import ToolNotFoundError
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def test_tool_connection(
    tool_id: str,
    api_key_override: str | None = None,
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Run a live connectivity test for a tool and return the result."""
    tool = await tool_dal.get_tool(tool_id)
    if not tool:
        raise ToolNotFoundError(tool_id)

    effective_key = api_key_override or tool.get("api_key", "")
    tool_type = tool.get("tool_type", "mcp")
    source = tool.get("source_tool", "")

    with project_scope(get_playground_project_name()):
        if tool_type == "library":
            return _success(
                "Library tool — no connection test needed. "
                "Uses your configured Gemini API key at runtime.",
                {"library": True},
            )
        if source:
            return await _dispatch_builtin_test(
                source, effective_key, tool_id, user_id=user_id,
            )
        auth_method = tool.get("auth_method") or "api_key_query"
        return await _test_mcp(
            tool.get("url", ""), tool.get("name", ""), effective_key, auth_method,
        )


_OAUTH_REFRESH_SOURCES: set[str] = set()


_NANGO_TEST_SOURCES = {
    "nango_gmail_toolkit",
    "nango_google_calendar_toolkit",
    "nango_google_drive_toolkit",
    "nango_google_sheets_toolkit",
    "nango_google_docs_toolkit",
    "nango_google_slides_toolkit",
    "nango_asana_toolkit",
    "nango_telegram_toolkit",
    "nango_salesforce_toolkit",
    "nango_zendesk_toolkit",
    "nango_jira_toolkit",
    "nango_facebook_toolkit",
    "nango_notion_toolkit",
    "nango_confluence_toolkit",
    "nango_whatsapp_toolkit",
    "nango_slack_toolkit",
    "nango_twitter_toolkit",
    "nango_gitlab_toolkit",
    "nango_onedrive_toolkit",
    "nango_personio_recruiting_toolkit",
    "nango_sap_s4hana_toolkit",
    "nango_mailchimp_toolkit",
    "nango_linkedin_org_toolkit",
    "canva_toolkit",
}


async def _dispatch_builtin_test(
    source_tool: str,
    api_key: str,
    tool_id: str = "",
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    tester = _BUILTIN_TESTERS.get(source_tool)
    if not tester:
        return _fail(f"No test handler for built-in tool '{source_tool}'")
    if source_tool in _NANGO_TEST_SOURCES:
        return await tester(user_id or "")
    if source_tool in _OAUTH_REFRESH_SOURCES:
        return await tester(api_key, tool_id)
    return await tester(api_key)


async def _test_tavily(api_key: str) -> dict[str, Any]:
    if not api_key:
        return _fail("API key is required for Tavily Web Intelligence")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        from app.features.tools.tool_manager import _tavily_mcp_url_with_key

        client = MultiServerMCPClient({
            "tavily": {
                "url": _tavily_mcp_url_with_key(api_key),
                "transport": "streamable_http",
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Tavily MCP connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Tavily test failed: %s", e)
        return _fail(f"Tavily connection failed: {e}")


async def _test_nango_google_drive(user_id: str) -> dict[str, Any]:
    """Verify Nango Google Drive connection by listing files."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_google_drive_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Google Drive connection found. "
                "Please authorize first."
            )

        client = NangoProxyClient("google-drive", connection_id=row["connection_id"])
        result = await client.get(
            "drive/v3/files",
            params={
                "pageSize": 5,
                "fields": "files(id, name)",
                "supportsAllDrives": True,
                "includeItemsFromAllDrives": True,
            },
        )
        files = result.get("files", [])
        return _success(
            f"Nango Google Drive connected ({len(files)} file(s) found)",
            {"files_found": len(files)},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Google Drive test failed: %s", e)
        return _fail(f"Nango Google Drive connection failed: {e}")


async def _test_nango_outlook(user_id: str) -> dict[str, Any]:
    """Verify Nango Outlook connection by listing mail folders via Graph API."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_outlook_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Outlook connection found. Please authorize first."
            )

        client = NangoProxyClient("outlook", connection_id=row["connection_id"])
        result = await client.get(
            "/v1.0/me/mailFolders",
            params={"$top": 5},
        )
        folders = result.get("value", [])
        return _success(
            f"Nango Outlook connected, found {len(folders)} folder(s)",
            {"folders_found": len(folders)},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Outlook test failed: %s", e)
        return _fail(f"Nango Outlook connection failed: {e}")


async def _test_alphavantage(api_key: str) -> dict[str, Any]:
    """Verify the Alpha Vantage API key by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API key is required for Alpha Vantage")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        url = _build_mcp_url(
            "https://mcp.alphavantage.co/mcp", api_key,
        )
        client = MultiServerMCPClient({
            "alphavantage": {"url": url, "transport": "streamable_http"},
        })
        tools = await client.get_tools()
        return _success(
            f"Alpha Vantage connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Alpha Vantage test failed: %s", e)
        return _fail(f"Alpha Vantage connection failed: {e}")


async def _test_stripe_toolkit(api_key: str) -> dict[str, Any]:
    """Verify the Stripe API key by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API key is required for Stripe")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        conn: dict[str, Any] = {
            "url": "https://mcp.stripe.com",
            "transport": "streamable_http",
            "headers": {"Authorization": f"Bearer {api_key}"},
        }
        client = MultiServerMCPClient({"stripe": conn})
        tools = await client.get_tools()
        return _success(
            f"Stripe connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Stripe test failed: %s", e)
        return _fail(f"Stripe connection failed: {e}")


async def _test_nango_telegram(user_id: str) -> dict[str, Any]:
    """Verify Nango Telegram connection by calling getMe via the proxy."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_telegram_toolkit",
        )
        if not row:
            row = await nango_connection_dal.get_any_connection("nango_telegram_toolkit")
        if not row:
            return _fail(
                "No Nango Telegram connection found. Please authorize first."
            )

        client = NangoProxyClient("telegram", connection_id=row["connection_id"])
        result = await client.get("/getMe")
        bot = result.get("result", result)
        username = bot.get("username", "unknown")
        return _success(
            f"Nango Telegram connected (bot: @{username})",
            {"username": username, "first_name": bot.get("first_name")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Telegram test failed: %s", e)
        return _fail(f"Nango Telegram connection failed: {e}")


async def _test_nango_twitter(user_id: str) -> dict[str, Any]:
    """Verify Nango Twitter / X connection by calling /2/users/me via the proxy."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_twitter_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Twitter connection found. Please authorize first."
            )

        client = NangoProxyClient("twitter-v2", connection_id=row["connection_id"])
        result = await client.get("/2/users/me", params={"user.fields": "username,name"})
        data = result.get("data", result)
        username = data.get("username", "unknown")
        return _success(
            f"Nango Twitter connected (@{username})",
            {"username": username, "name": data.get("name")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Twitter test failed: %s", e)
        return _fail(f"Nango Twitter connection failed: {e}")


async def _test_drawio(_api_key: str) -> dict[str, Any]:
    """Verify Draw.io MCP server connectivity by listing available tools."""
    drawio_url = os.environ.get("DRAWIO_MCP_URL", "http://mcp-drawio:8018")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        mcp_client = MultiServerMCPClient({
            "drawio": {
                "url": f"{drawio_url}/mcp",
                "transport": "streamable_http",
            },
        })
        tools = await mcp_client.get_tools()
        return _success(
            f"Draw.io MCP connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Draw.io test failed: %s", e)
        return _fail(f"Draw.io MCP connection failed: {e}")


async def _test_todoist(api_key: str) -> dict[str, Any]:
    """Verify the Todoist API token by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API token is required for Todoist")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "todoist": {
                "url": "https://ai.todoist.net/mcp",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Todoist connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Todoist test failed: %s", e)
        return _fail(f"Todoist connection failed: {e}")


async def _test_nango_slack(user_id: str) -> dict[str, Any]:
    """Verify Nango Slack connection by calling auth.test."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_slack_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Slack connection found. Please authorize first."
            )

        client = NangoProxyClient("slack-mcp", connection_id=row["connection_id"])
        result = await client.post("api/auth.test")
        team = result.get("team", "unknown")
        user = result.get("user", "unknown")
        return _success(
            f"Slack connected via Nango (team: {team}, user: {user})",
            {"team": team, "user": user},
        )
    except Exception as e:
        logger.warning("Nango Slack test failed: %s", e)
        return _fail(f"Nango Slack connection failed: {e}")


async def _test_nango_salesforce(user_id: str) -> dict[str, Any]:
    """Verify Nango Salesforce connection by listing available objects."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_salesforce_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Salesforce connection found. Please authorize first."
            )

        client = NangoProxyClient("salesforce", connection_id=row["connection_id"])
        result = await client.get("services/data/v58.0/sobjects")
        sobjects = result.get("sobjects", [])
        return _success(
            f"Salesforce connected via Nango, {len(sobjects)} object(s) available",
            {"object_count": len(sobjects)},
        )
    except Exception as e:
        logger.warning("Nango Salesforce test failed: %s", e)
        return _fail(f"Nango Salesforce connection failed: {e}")


async def _test_nango_sap_s4hana(user_id: str) -> dict[str, Any]:
    """Verify Nango SAP S/4HANA connection by fetching a single Business Partner."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_sap_s4hana_toolkit",
        )
        if not row:
            return _fail(
                "No Nango SAP S/4HANA connection found. Please authorize first."
            )

        client = NangoProxyClient(
            "sap-odata-basic",
            connection_id=row["connection_id"],
            extra_headers={"Accept": "application/json"},
        )
        result = await client.get(
            "sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner",
            params={"$top": "1", "$format": "json"},
        )
        d = result.get("d", result)
        results = d.get("results", []) if isinstance(d, dict) else []
        return _success(
            f"SAP S/4HANA connected via Nango, Business Partner API reachable",
            {"sample_count": len(results)},
        )
    except Exception as e:
        logger.warning("Nango SAP S/4HANA test failed: %s", e)
        return _fail(f"Nango SAP S/4HANA connection failed: {e}")


async def _test_nango_mailchimp(user_id: str) -> dict[str, Any]:
    """Verify Nango Mailchimp connection via the /ping endpoint."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_mailchimp_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Mailchimp connection found. Please authorize first."
            )

        client = NangoProxyClient("mailchimp", connection_id=row["connection_id"])
        result = await client.get("3.0/ping")
        health = result.get("health_status", "unknown")
        return _success(
            f"Mailchimp connected via Nango (health: {health})",
            {"health_status": health},
        )
    except Exception as e:
        logger.warning("Nango Mailchimp test failed: %s", e)
        return _fail(f"Nango Mailchimp connection failed: {e}")


async def _test_nango_zendesk(user_id: str) -> dict[str, Any]:
    """Verify Nango Zendesk connection by fetching the authenticated user."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_zendesk_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Zendesk connection found. Please authorize first."
            )

        client = NangoProxyClient("zendesk", connection_id=row["connection_id"])
        result = await client.get("api/v2/users/me")
        user = result.get("user", {})
        name = user.get("name", "unknown")
        return _success(
            f"Zendesk connected via Nango as '{name}'",
            {"user_name": name, "user_id": user.get("id")},
        )
    except Exception as e:
        logger.warning("Nango Zendesk test failed: %s", e)
        return _fail(f"Nango Zendesk connection failed: {e}")


async def _test_nango_jira(user_id: str) -> dict[str, Any]:
    """Verify Nango Jira connection by listing accessible projects."""
    try:
        from app.dal import nango_connection_dal
        from app.features.tools.nango_jira_tools import JIRA_BASE
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_jira_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Jira connection found. Please authorize first."
            )

        client = NangoProxyClient("jira", connection_id=row["connection_id"])
        result = await client.get(
            f"{JIRA_BASE}/project/search",
            params={"maxResults": 5},
        )
        projects = result.get("values", []) if isinstance(result, dict) else result
        return _success(
            f"Jira connected via Nango, found {len(projects)} project(s)",
            {"project_count": len(projects)},
        )
    except Exception as e:
        logger.warning("Nango Jira test failed: %s", e)
        return _fail(f"Nango Jira connection failed: {e}")


async def _test_nango_notion(user_id: str) -> dict[str, Any]:
    """Verify Nango Notion connection by fetching the bot user."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_notion_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Notion connection found. Please authorize first."
            )

        client = NangoProxyClient(
            "notion-mcp",
            connection_id=row["connection_id"],
            extra_headers={"Notion-Version": "2022-06-28"},
        )
        result = await client.get("v1/users/me")
        bot = result.get("bot", {})
        name = result.get("name", "unknown")
        return _success(
            f"Notion connected via Nango as '{name}'",
            {"bot_name": name, "bot_id": result.get("id")},
        )
    except Exception as e:
        logger.warning("Nango Notion test failed: %s", e)
        return _fail(f"Nango Notion connection failed: {e}")


async def _test_nango_confluence(user_id: str) -> dict[str, Any]:
    """Verify Nango Confluence connection by listing spaces."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_confluence_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Confluence connection found. Please authorize first."
            )

        client = NangoProxyClient(
            "confluence-lzjj", connection_id=row["connection_id"],
        )
        result = await client.get(
            "wiki/rest/api/space",
            params={"limit": 5},
        )
        spaces = result.get("results", [])
        return _success(
            f"Confluence connected via Nango, found {len(spaces)} space(s)",
            {"space_count": len(spaces)},
        )
    except Exception as e:
        logger.warning("Nango Confluence test failed: %s", e)
        return _fail(f"Nango Confluence connection failed: {e}")


async def _test_openweathermap(api_key: str) -> dict[str, Any]:
    """Verify the OpenWeatherMap API key by fetching weather for London."""
    if not api_key:
        return _fail("API key is required for OpenWeatherMap")
    try:
        from langchain_community.utilities import OpenWeatherMapAPIWrapper

        wrapper = OpenWeatherMapAPIWrapper(openweathermap_api_key=api_key)
        result = wrapper.run("London,GB")
        return _success(
            "OpenWeatherMap connection successful",
            {"data_returned": bool(result)},
        )
    except Exception as e:
        logger.warning("OpenWeatherMap test failed: %s", e)
        return _fail(f"OpenWeatherMap connection failed: {e}")


async def _test_nango_github(user_id: str) -> dict[str, Any]:
    """Verify Nango GitHub connection by fetching the authenticated user."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_github_toolkit",
        )
        if not row:
            return _fail(
                "No Nango GitHub connection found. Please authorize first."
            )

        client = NangoProxyClient("github", connection_id=row["connection_id"])
        result = await client.get("/user")
        login = result.get("login", "unknown")
        return _success(
            f"Nango GitHub connected (user: {login})",
            {"login": login, "name": result.get("name")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango GitHub test failed: %s", e)
        return _fail(f"Nango GitHub connection failed: {e}")


async def _test_nango_gitlab(user_id: str) -> dict[str, Any]:
    """Verify Nango GitLab connection by listing accessible projects."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_gitlab_toolkit",
        )
        if not row:
            return _fail(
                "No Nango GitLab connection found. Please authorize first."
            )

        client = NangoProxyClient("gitlab", connection_id=row["connection_id"])
        result = await client.get(
            "/api/v4/projects",
            params={"membership": True, "per_page": 5},
        )
        projects = result if isinstance(result, list) else []
        return _success(
            f"GitLab connected via Nango, found {len(projects)} project(s)",
            {"project_count": len(projects)},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango GitLab test failed: %s", e)
        return _fail(f"Nango GitLab connection failed: {e}")


async def _test_nango_onedrive(user_id: str) -> dict[str, Any]:
    """Verify Nango OneDrive Personal connection by fetching the drive info."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_onedrive_toolkit",
        )
        if not row:
            return _fail(
                "No Nango OneDrive connection found. Please authorize first."
            )

        client = NangoProxyClient(
            "one-drive-personal",
            connection_id=row["connection_id"],
        )
        result = await client.get("v1.0/drive")
        drive_type = result.get("driveType", "unknown")
        owner = result.get("owner", {}).get("user", {}).get("displayName", "unknown")
        return _success(
            f"OneDrive connected via Nango (type: {drive_type}, owner: {owner})",
            {"driveType": drive_type, "owner": owner},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango OneDrive test failed: %s", e)
        return _fail(f"Nango OneDrive connection failed: {e}")


async def _test_nango_facebook(
    api_key: str, user_id: str | None = None,
) -> dict[str, Any]:
    """Verify the Nango Facebook (Meta Ads) connection via /me endpoint."""
    if not user_id:
        return _fail("User ID is required for Nango Facebook test")
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        row = await nango_connection_dal.get_connection(user_id, "nango_facebook_toolkit")
        if not row:
            return _fail("No Nango Facebook connection found. Please connect via the Nango OAuth flow.")
        client = NangoProxyClient("facebook", connection_id=row["connection_id"])
        data = await client.get("v24.0/me", params={"fields": "id,name"})
        if "id" in data:
            return _success(
                f"Facebook connected as {data.get('name', 'unknown')} (id={data['id']})",
                {"user_id": data["id"], "user_name": data.get("name")},
            )
        return _fail(f"Facebook /me returned unexpected response: {json.dumps(data)}")
    except Exception as e:
        logger.warning("Nango Facebook test failed: %s", e)
        return _fail(f"Nango Facebook connection failed: {e}")


async def _test_nango_whatsapp(user_id: str) -> dict[str, Any]:
    """Verify Nango WhatsApp Business connection via the /me endpoint."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_whatsapp_toolkit",
        )
        if not row:
            return _fail(
                "No Nango WhatsApp Business connection found. "
                "Please authorize first."
            )

        client = NangoProxyClient("whatsapp-business", connection_id=row["connection_id"])
        result = await client.get("v21.0/me")
        name = result.get("name", "unknown")
        wa_id = result.get("id", "unknown")
        return _success(
            f"WhatsApp Business connected (account: {name}, id: {wa_id})",
            {"name": name, "id": wa_id},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango WhatsApp Business test failed: %s", e)
        return _fail(f"Nango WhatsApp Business connection failed: {e}")


async def _test_firecrawl(api_key: str) -> dict[str, Any]:
    """Verify the Firecrawl API key by connecting to the local MCP server."""
    if not api_key:
        return _fail("API key is required for Firecrawl")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        firecrawl_url = os.environ.get(
            "FIRECRAWL_MCP_URL", "http://mcp-firecrawl:3000"
        )
        client = MultiServerMCPClient({
            "firecrawl": {
                "url": f"{firecrawl_url}/mcp",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Firecrawl connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Firecrawl test failed: %s", e)
        return _fail(f"Firecrawl connection failed: {e}")


async def _test_slidespeak(api_key: str) -> dict[str, Any]:
    """Verify the SlideSpeak API key by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API key is required for SlideSpeak")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "slidespeak": {
                "url": "https://mcp.slidespeak.co/mcp",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        tools = await client.get_tools()
        return _success(
            f"SlideSpeak connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("SlideSpeak test failed: %s", e)
        return _fail(f"SlideSpeak connection failed: {e}")


async def _test_alai(api_key: str) -> dict[str, Any]:
    """Verify the Alai API key by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API key is required for Alai")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "alai": {
                "url": "https://slides-api.getalai.com/mcp/",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Alai connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Alai test failed: %s", e)
        return _fail(f"Alai connection failed: {e}")


async def _test_canva(user_id: str) -> dict[str, Any]:
    """Verify Canva OAuth connection via Nango and the remote MCP server."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "canva_toolkit",
        )
        if not row:
            return _fail(
                "No Canva connection found. Please authorize first."
            )

        client = NangoProxyClient("canva", connection_id=row["connection_id"])
        access_token = await client.get_access_token()

        from langchain_mcp_adapters.client import MultiServerMCPClient

        mcp_client = MultiServerMCPClient({
            "canva": {
                "url": "https://mcp.canva.com/mcp",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {access_token}"},
            },
        })
        tools = await mcp_client.get_tools()
        return _success(
            f"Canva connected via OAuth, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Canva test failed: %s", e)
        return _fail(f"Canva connection failed: {e}")


async def _test_mermaid_chart(api_key: str) -> dict[str, Any]:
    """Verify the Mermaid Chart API key by connecting to the remote MCP server."""
    if not api_key:
        return _fail("API key is required for Mermaid Chart")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "mermaid_chart": {
                "url": "https://mcp.mermaidchart.com/mcp",
                "transport": "streamable_http",
                "headers": {"Authorization": f"Bearer {api_key}"},
            },
        })
        tools = await client.get_tools()
        return _success(
            f"Mermaid Chart connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Mermaid Chart test failed: %s", e)
        return _fail(f"Mermaid Chart connection failed: {e}")


async def _test_markitdown(_api_key: str) -> dict[str, Any]:
    """Verify MarkItDown MCP server connectivity by listing available tools."""
    markitdown_url = os.environ.get(
        "MARKITDOWN_MCP_URL", "http://mcp-markitdown:8024"
    )
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        mcp_client = MultiServerMCPClient({
            "markitdown": {
                "url": f"{markitdown_url}/mcp",
                "transport": "streamable_http",
            },
        })
        tools = await mcp_client.get_tools()
        return _success(
            f"MarkItDown MCP connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("MarkItDown test failed: %s", e)
        return _fail(f"MarkItDown MCP connection failed: {e}")


async def _test_playwright(_api_key: str) -> dict[str, Any]:
    """Verify Playwright MCP server connectivity by listing available tools."""
    playwright_url = os.environ.get(
        "PLAYWRIGHT_MCP_URL", "http://mcp-playwright:8021"
    )
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        mcp_client = MultiServerMCPClient({
            "playwright": {
                "url": f"{playwright_url}/mcp",
                "transport": "streamable_http",
            },
        })
        tools = await mcp_client.get_tools()
        return _success(
            f"Playwright connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("Playwright test failed: %s", e)
        return _fail(f"Playwright connection failed: {e}")


async def _test_mydata(api_key: str) -> dict[str, Any]:
    """Verify myDATA credentials by connecting to the myDATA MCP server."""
    if not api_key:
        return _fail(
            "Credentials are required for myDATA. "
            'Provide JSON: {"user_id": "...", "subscription_key": "..."}'
        )
    try:
        creds = json.loads(api_key)
        user_id = creds.get("user_id", "")
        subscription_key = creds.get("subscription_key", "")
        if not user_id or not subscription_key:
            return _fail("Both user_id and subscription_key are required")

        from langchain_mcp_adapters.client import MultiServerMCPClient

        mydata_url = os.environ.get(
            "MYDATA_MCP_URL", "http://mcp-mydata:8022"
        )
        client = MultiServerMCPClient({
            "mydata": {
                "url": f"{mydata_url}/mcp",
                "transport": "streamable_http",
                "headers": {
                    "x-mydata-user-id": user_id,
                    "x-mydata-subscription-key": subscription_key,
                },
            },
        })
        tools = await client.get_tools()
        return _success(
            f"myDATA connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except KeyError as e:
        return _fail(f"Missing credential field: {e}")
    except Exception as e:
        logger.warning("myDATA test failed: %s", e)
        return _fail(f"myDATA connection failed: {e}")


async def _test_nango_linkedin(user_id: str) -> dict[str, Any]:
    """Verify Nango LinkedIn connection by fetching the user profile."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_linkedin_toolkit",
        )
        if not row:
            return _fail(
                "No Nango LinkedIn connection found. Please authorize first."
            )

        client = NangoProxyClient("linkedin", connection_id=row["connection_id"])
        result = await client.get("/v2/userinfo")
        name = result.get("name", "unknown")
        return _success(
            f"Nango LinkedIn connected (user: {name})",
            {"name": name, "email": result.get("email")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango LinkedIn test failed: %s", e)
        return _fail(f"Nango LinkedIn connection failed: {e}")


async def _test_nango_linkedin_org(user_id: str) -> dict[str, Any]:
    """Verify Nango LinkedIn Org connection by listing organization ACLs."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_linkedin_org_toolkit",
        )
        if not row:
            return _fail(
                "No Nango LinkedIn Org connection found. Please authorize first."
            )

        client = NangoProxyClient("linkedin-org", connection_id=row["connection_id"])
        token = await client.get_access_token()
        import httpx
        async with httpx.AsyncClient(timeout=30.0) as http:
            resp = await http.get(
                "https://api.linkedin.com/rest/organizationAcls",
                headers={
                    "Authorization": f"Bearer {token}",
                    "LinkedIn-Version": "202505",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
                params={"q": "roleAssignee"},
            )
            resp.raise_for_status()
            data = resp.json()
        org_count = len(data.get("elements", []))
        return _success(
            f"Nango LinkedIn Org connected ({org_count} organization(s) found)",
            {"organization_count": org_count},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango LinkedIn Org test failed: %s", e)
        return _fail(f"Nango LinkedIn Org connection failed: {e}")


async def _test_nango_asana(user_id: str) -> dict[str, Any]:
    """Verify Nango Asana MCP connection by discovering available tools."""
    try:
        from app.dal import nango_connection_dal
        from app.features.tools.nango_asana_tools import build_nango_asana_tools

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_asana_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Asana connection found. Please authorize first."
            )

        tools = await build_nango_asana_tools(connection_id=row["connection_id"])
        tool_names = [t.name for t in tools]
        return _success(
            f"Nango Asana MCP connected, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Asana test failed: %s", e)
        return _fail(f"Nango Asana connection failed: {e}")


async def _test_nango_google_calendar(user_id: str) -> dict[str, Any]:
    """Verify Nango Google Calendar connection by fetching the primary calendar."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_google_calendar_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Google Calendar connection found. "
                "Please authorize first."
            )

        client = NangoProxyClient("google-calendar", connection_id=row["connection_id"])
        result = await client.get("calendar/v3/calendars/primary")
        cal_summary = result.get("summary", "unknown")
        return _success(
            f"Nango Google Calendar connected (calendar: {cal_summary})",
            {"calendar": cal_summary, "timezone": result.get("timeZone")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Google Calendar test failed: %s", e)
        return _fail(f"Nango Google Calendar connection failed: {e}")


async def _test_nango_gmail(user_id: str) -> dict[str, Any]:
    """Verify Nango Gmail connection by fetching the user's profile."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_gmail_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Gmail connection found. Please authorize first."
            )

        client = NangoProxyClient("google-mail", connection_id=row["connection_id"])
        result = await client.get("gmail/v1/users/me/profile")
        email = result.get("emailAddress", "unknown")
        return _success(
            f"Nango Gmail connected (account: {email})",
            {"email": email, "messagesTotal": result.get("messagesTotal")},
        )
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:
        logger.warning("Nango Gmail test failed: %s", e)
        return _fail(f"Nango Gmail connection failed: {e}")


async def _test_nango_personio_recruiting(user_id: str) -> dict[str, Any]:
    """Verify Nango Personio Recruiting connection by listing jobs."""
    try:
        from app.dal import nango_connection_dal
        from app.utils.nango_client import NangoProxyClient

        if not user_id:
            return _fail("User context required to test Nango connection")

        row = await nango_connection_dal.get_connection(
            user_id, "nango_personio_recruiting_toolkit",
        )
        if not row:
            return _fail(
                "No Nango Personio Recruiting connection found. "
                "Please authorize first."
            )

        client = NangoProxyClient(
            "personio-recruiting", connection_id=row["connection_id"],
        )
        result = await client.get(
            "v2/recruiting/jobs", params={"limit": 1},
        )
        data = result.get("data", result)
        job_count = len(data) if isinstance(data, list) else 0
        return _success(
            f"Personio Recruiting connected via Nango, "
            f"jobs endpoint reachable ({job_count} returned in probe)",
            {"probe_count": job_count},
        )
    except Exception as e:
        logger.warning("Nango Personio Recruiting test failed: %s", e)
        return _fail(f"Nango Personio Recruiting connection failed: {e}")


async def _test_searxng(_api_key: str) -> dict[str, Any]:
    """Verify SearxNG connectivity by running a simple search query."""
    searxng_url = os.environ.get("SEARXNG_URL", "http://searxng:8080")
    try:
        from langchain_community.utilities import SearxSearchWrapper

        wrapper = SearxSearchWrapper(searx_host=searxng_url)
        raw = wrapper.results("test", num_results=1)
        result_count = len(raw) if raw else 0
        return _success(
            f"SearxNG connected ({result_count} result(s) from probe query)",
            {"host": searxng_url, "result_count": result_count},
        )
    except Exception as e:
        logger.warning("SearxNG test failed: %s", e)
        return _fail(f"SearxNG connection failed: {e}")


_BUILTIN_TESTERS: dict[str, Any] = {
    "tavily_search": _test_tavily,
    "nango_google_drive_toolkit": _test_nango_google_drive,
    "nango_google_sheets_toolkit": _test_nango_google_drive,
    "nango_google_docs_toolkit": _test_nango_google_drive,
    "nango_google_slides_toolkit": _test_nango_google_drive,
    "nango_outlook_toolkit": _test_nango_outlook,
    "alphavantage": _test_alphavantage,
    "nango_telegram_toolkit": _test_nango_telegram,
    "drawio_toolkit": _test_drawio,
    "firecrawl_toolkit": _test_firecrawl,
    "slidespeak_toolkit": _test_slidespeak,
    "canva_toolkit": _test_canva,
    "alai_toolkit": _test_alai,
    "todoist_toolkit": _test_todoist,
    "nango_slack_toolkit": _test_nango_slack,
    "nango_salesforce_toolkit": _test_nango_salesforce,
    "nango_jira_toolkit": _test_nango_jira,
    "openweathermap": _test_openweathermap,
    "nango_github_toolkit": _test_nango_github,
    "playwright_toolkit": _test_playwright,
    "mydata_toolkit": _test_mydata,
    "mermaid_chart_toolkit": _test_mermaid_chart,
    "markitdown_toolkit": _test_markitdown,
    "nango_linkedin_toolkit": _test_nango_linkedin,
    "nango_google_calendar_toolkit": _test_nango_google_calendar,
    "nango_gmail_toolkit": _test_nango_gmail,
    "nango_asana_toolkit": _test_nango_asana,
    "nango_zendesk_toolkit": _test_nango_zendesk,
    "nango_facebook_toolkit": _test_nango_facebook,
    "nango_notion_toolkit": _test_nango_notion,
    "nango_confluence_toolkit": _test_nango_confluence,
    "nango_twitter_toolkit": _test_nango_twitter,
    "nango_whatsapp_toolkit": _test_nango_whatsapp,
    "nango_gitlab_toolkit": _test_nango_gitlab,
    "nango_onedrive_toolkit": _test_nango_onedrive,
    "nango_personio_recruiting_toolkit": _test_nango_personio_recruiting,
    "nango_sap_s4hana_toolkit": _test_nango_sap_s4hana,
    "nango_mailchimp_toolkit": _test_nango_mailchimp,
    "nango_linkedin_org_toolkit": _test_nango_linkedin_org,
    "stripe_toolkit": _test_stripe_toolkit,
    "searxng_search": _test_searxng,
    "searxng_academic_search": _test_searxng,
    "searxng_news_search": _test_searxng,
    "searxng_image_search": _test_searxng,
    "searxng_discussion_search": _test_searxng,
}


def _build_mcp_url(base_url: str, api_key: str = "") -> str:
    """Append an API key as a query parameter when provided."""
    if api_key:
        separator = "&" if "?" in base_url else "?"
        return f"{base_url}{separator}apikey={api_key}"
    return base_url


async def _test_mcp(
    url: str,
    name: str,
    api_key: str = "",
    auth_method: str = "api_key_query",
) -> dict[str, Any]:
    if not url:
        return _fail("MCP tool has no URL configured")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        conn: dict[str, Any] = {"url": url, "transport": "streamable_http"}
        if auth_method == "bearer" and api_key:
            conn["headers"] = {"Authorization": f"Bearer {api_key}"}
        elif auth_method == "api_key_query" and api_key:
            conn["url"] = _build_mcp_url(url, api_key)

        client = MultiServerMCPClient({name: conn})
        tools = await client.get_tools()
        return _success(
            f"Connected to MCP server, found {len(tools)} tool(s)",
            {"tool_count": len(tools), "tools": _tools_info(tools)},
        )
    except Exception as e:
        logger.warning("MCP test failed for '%s': %s", name, e)
        return _fail(f"MCP connection failed: {e}")


def _tools_info(tools: list[Any]) -> list[dict[str, str]]:
    """Extract name and description from langchain tool objects."""
    return [{"name": t.name, "description": t.description} for t in tools]


def _success(message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"success": True, "message": message, "details": details or {}}


def _fail(message: str) -> dict[str, Any]:
    return {"success": False, "message": message, "details": {}}
