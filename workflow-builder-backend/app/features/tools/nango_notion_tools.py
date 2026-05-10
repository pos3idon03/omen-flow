"""Notion tools backed by Nango proxy.

Each tool wraps a Notion API v1 endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "notion-mcp"
_API_VERSION = "2022-06-28"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class SearchInput(BaseModel):
    query: str = Field(
        default="",
        description=(
            "Text to search for in page and database titles. "
            "Leave empty to return all accessible objects."
        ),
    )
    filter_type: Optional[str] = Field(
        default=None,
        description="Filter results by object type: 'page' or 'database'. Omit for both.",
    )
    page_size: Optional[int] = Field(
        default=20,
        description="Number of results to return (max 100, default 20)",
    )
    start_cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response's next_cursor field",
    )


class CreatePageInput(BaseModel):
    parent_id: str = Field(
        ...,
        description=(
            "ID of the parent page or database. "
            "If a database, the page becomes a new row."
        ),
    )
    parent_type: str = Field(
        default="page_id",
        description="Parent type: 'page_id' or 'database_id'",
    )
    title: str = Field(
        ...,
        description="Title of the new page",
    )
    children: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description=(
            "Optional list of Notion block objects to add as page content. "
            "Each block should follow the Notion API block format."
        ),
    )
    properties: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "Optional additional properties (for database parents). "
            "Follows the Notion page properties format."
        ),
    )


class RetrievePageInput(BaseModel):
    page_id: str = Field(..., description="Notion page ID (UUID)")


class UpdatePageInput(BaseModel):
    page_id: str = Field(..., description="Notion page ID (UUID)")
    properties: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "Properties to update, in Notion page properties format. "
            "Example: {'Name': {'title': [{'text': {'content': 'New Title'}}]}}"
        ),
    )
    icon: Optional[dict[str, Any]] = Field(
        default=None,
        description="Icon object, e.g. {'type': 'emoji', 'emoji': '🎯'}",
    )
    cover: Optional[dict[str, Any]] = Field(
        default=None,
        description="Cover object, e.g. {'type': 'external', 'external': {'url': '...'}}",
    )


class ArchivePageInput(BaseModel):
    page_id: str = Field(..., description="Notion page ID (UUID) to archive")


class QueryDatabaseInput(BaseModel):
    database_id: str = Field(..., description="Notion database ID (UUID)")
    filter: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "Notion filter object. Example: "
            "{'property': 'Status', 'select': {'equals': 'Done'}}"
        ),
    )
    sorts: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description=(
            "List of sort objects. Example: "
            "[{'property': 'Created', 'direction': 'descending'}]"
        ),
    )
    page_size: Optional[int] = Field(
        default=20,
        description="Number of results per page (max 100, default 20)",
    )
    start_cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response's next_cursor field",
    )


class CreateDatabaseRowInput(BaseModel):
    database_id: str = Field(..., description="Notion database ID (UUID)")
    properties: dict[str, Any] = Field(
        ...,
        description=(
            "Row properties in Notion format. "
            "Example: {'Name': {'title': [{'text': {'content': 'My Row'}}]}, "
            "'Status': {'select': {'name': 'To Do'}}}"
        ),
    )
    children: Optional[list[dict[str, Any]]] = Field(
        default=None,
        description="Optional list of block objects for the row's page content",
    )


class RetrieveDatabaseInput(BaseModel):
    database_id: str = Field(..., description="Notion database ID (UUID)")


class RetrieveBlockChildrenInput(BaseModel):
    block_id: str = Field(
        ...,
        description="ID of the block or page whose children to retrieve",
    )
    page_size: Optional[int] = Field(
        default=50,
        description="Number of blocks to return (max 100, default 50)",
    )
    start_cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response's next_cursor field",
    )


class AppendBlockChildrenInput(BaseModel):
    block_id: str = Field(
        ...,
        description="ID of the parent block or page to append children to",
    )
    children: list[dict[str, Any]] = Field(
        ...,
        description=(
            "List of block objects to append (max 100). "
            "Example: [{'object': 'block', 'type': 'paragraph', "
            "'paragraph': {'rich_text': [{'type': 'text', 'text': {'content': 'Hello'}}]}}]"
        ),
    )


class ListUsersInput(BaseModel):
    page_size: Optional[int] = Field(
        default=50,
        description="Number of users to return (max 100, default 50)",
    )
    start_cursor: Optional[str] = Field(
        default=None,
        description="Pagination cursor from a previous response's next_cursor field",
    )


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _notion_client(connection_id: str) -> NangoProxyClient:
    return NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
        extra_headers={"Notion-Version": _API_VERSION},
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_search(client: NangoProxyClient) -> StructuredTool:

    async def _search(
        query: str = "",
        filter_type: Optional[str] = None,
        page_size: Optional[int] = 20,
        start_cursor: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if query:
            body["query"] = query
        if filter_type in ("page", "database"):
            body["filter"] = {"value": filter_type, "property": "object"}
        if page_size:
            body["page_size"] = min(page_size, 100)
        if start_cursor:
            body["start_cursor"] = start_cursor

        result = await client.post("v1/search", json_body=body)
        return json.dumps(
            {
                "results": result.get("results", []),
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search,
        name="nango_notion_search",
        description=(
            "Search Notion pages and databases by title. "
            "Optionally filter by 'page' or 'database'."
        ),
        args_schema=SearchInput,
    )


def _make_create_page(client: NangoProxyClient) -> StructuredTool:

    async def _create_page(
        parent_id: str = "",
        parent_type: str = "page_id",
        title: str = "",
        children: Optional[list[dict[str, Any]]] = None,
        properties: Optional[dict[str, Any]] = None,
    ) -> str:
        body: dict[str, Any] = {
            "parent": {parent_type: parent_id},
        }
        if parent_type == "database_id":
            props = properties or {}
            if "Name" not in props and "title" not in props:
                props["Name"] = {
                    "title": [{"text": {"content": title}}],
                }
            body["properties"] = props
        else:
            body["properties"] = properties or {
                "title": [{"text": {"content": title}}],
            }
        if children:
            body["children"] = children

        result = await client.post("v1/pages", json_body=body)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_page,
        name="nango_notion_create_page",
        description=(
            "Create a new Notion page as a child of a page or database. "
            "For databases, the page becomes a new row."
        ),
        args_schema=CreatePageInput,
    )


def _make_retrieve_page(client: NangoProxyClient) -> StructuredTool:

    async def _retrieve_page(page_id: str = "") -> str:
        result = await client.get(f"v1/pages/{page_id}")
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_retrieve_page,
        name="nango_notion_retrieve_page",
        description="Retrieve a Notion page's properties and metadata by its ID.",
        args_schema=RetrievePageInput,
    )


def _make_update_page(client: NangoProxyClient) -> StructuredTool:

    async def _update_page(
        page_id: str = "",
        properties: Optional[dict[str, Any]] = None,
        icon: Optional[dict[str, Any]] = None,
        cover: Optional[dict[str, Any]] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if properties:
            body["properties"] = properties
        if icon:
            body["icon"] = icon
        if cover:
            body["cover"] = cover

        result = await client.patch(f"v1/pages/{page_id}", json_body=body)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_update_page,
        name="nango_notion_update_page",
        description=(
            "Update a Notion page's properties, icon, or cover image."
        ),
        args_schema=UpdatePageInput,
    )


def _make_archive_page(client: NangoProxyClient) -> StructuredTool:

    async def _archive_page(page_id: str = "") -> str:
        result = await client.patch(
            f"v1/pages/{page_id}",
            json_body={"archived": True},
        )
        return json.dumps(
            {"success": True, "id": result.get("id", page_id), "archived": True},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_archive_page,
        name="nango_notion_archive_page",
        description="Archive (move to trash) a Notion page by its ID.",
        args_schema=ArchivePageInput,
    )


def _make_query_database(client: NangoProxyClient) -> StructuredTool:

    async def _query_database(
        database_id: str = "",
        filter: Optional[dict[str, Any]] = None,
        sorts: Optional[list[dict[str, Any]]] = None,
        page_size: Optional[int] = 20,
        start_cursor: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if filter:
            body["filter"] = filter
        if sorts:
            body["sorts"] = sorts
        if page_size:
            body["page_size"] = min(page_size, 100)
        if start_cursor:
            body["start_cursor"] = start_cursor

        result = await client.post(
            f"v1/databases/{database_id}/query",
            json_body=body,
        )
        return json.dumps(
            {
                "results": result.get("results", []),
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_query_database,
        name="nango_notion_query_database",
        description=(
            "Query a Notion database with optional filter and sort conditions. "
            "Returns matching pages (rows) with pagination."
        ),
        args_schema=QueryDatabaseInput,
    )


def _make_create_database_row(client: NangoProxyClient) -> StructuredTool:

    async def _create_database_row(
        database_id: str = "",
        properties: Optional[dict[str, Any]] = None,
        children: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        body: dict[str, Any] = {
            "parent": {"database_id": database_id},
            "properties": properties or {},
        }
        if children:
            body["children"] = children

        result = await client.post("v1/pages", json_body=body)
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_database_row,
        name="nango_notion_create_database_row",
        description=(
            "Add a new row to a Notion database. Provide properties matching "
            "the database schema. Use nango_notion_retrieve_database first to "
            "discover available columns."
        ),
        args_schema=CreateDatabaseRowInput,
    )


def _make_retrieve_database(client: NangoProxyClient) -> StructuredTool:

    async def _retrieve_database(database_id: str = "") -> str:
        result = await client.get(f"v1/databases/{database_id}")
        props = result.get("properties", {})
        schema = {
            name: {
                "id": p.get("id"),
                "type": p.get("type"),
            }
            for name, p in props.items()
        }
        return json.dumps(
            {
                "id": result.get("id"),
                "title": result.get("title"),
                "description": result.get("description"),
                "property_count": len(schema),
                "properties": schema,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_retrieve_database,
        name="nango_notion_retrieve_database",
        description=(
            "Retrieve a Notion database's schema including all properties "
            "(columns) and their types. Useful before querying or adding rows."
        ),
        args_schema=RetrieveDatabaseInput,
    )


def _make_retrieve_block_children(client: NangoProxyClient) -> StructuredTool:

    async def _retrieve_block_children(
        block_id: str = "",
        page_size: Optional[int] = 50,
        start_cursor: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "page_size": min(page_size or 50, 100),
        }
        if start_cursor:
            params["start_cursor"] = start_cursor

        result = await client.get(
            f"v1/blocks/{block_id}/children",
            params=params,
        )
        return json.dumps(
            {
                "results": result.get("results", []),
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_retrieve_block_children,
        name="nango_notion_retrieve_block_children",
        description=(
            "Retrieve the child blocks (content) of a Notion page or block. "
            "Returns paragraphs, headings, lists, and other content blocks."
        ),
        args_schema=RetrieveBlockChildrenInput,
    )


def _make_append_block_children(client: NangoProxyClient) -> StructuredTool:

    async def _append_block_children(
        block_id: str = "",
        children: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        result = await client.patch(
            f"v1/blocks/{block_id}/children",
            json_body={"children": children or []},
        )
        return json.dumps(
            {
                "results": result.get("results", []),
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_append_block_children,
        name="nango_notion_append_block_children",
        description=(
            "Append content blocks to a Notion page or block (max 100 blocks). "
            "Supports paragraphs, headings, to-dos, bulleted lists, code blocks, etc."
        ),
        args_schema=AppendBlockChildrenInput,
    )


def _make_list_users(client: NangoProxyClient) -> StructuredTool:

    async def _list_users(
        page_size: Optional[int] = 50,
        start_cursor: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "page_size": min(page_size or 50, 100),
        }
        if start_cursor:
            params["start_cursor"] = start_cursor

        result = await client.get("v1/users", params=params)
        return json.dumps(
            {
                "results": result.get("results", []),
                "has_more": result.get("has_more", False),
                "next_cursor": result.get("next_cursor"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_users,
        name="nango_notion_list_users",
        description="List all workspace users (people and bots) in the Notion workspace.",
        args_schema=ListUsersInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_notion_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Notion tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = _notion_client(connection_id)
    return [
        _make_search(client),
        _make_create_page(client),
        _make_retrieve_page(client),
        _make_update_page(client),
        _make_archive_page(client),
        _make_query_database(client),
        _make_create_database_row(client),
        _make_retrieve_database(client),
        _make_retrieve_block_children(client),
        _make_append_block_children(client),
        _make_list_users(client),
    ]


# ---------------------------------------------------------------------------
# Official Notion MCP server
# ---------------------------------------------------------------------------

NOTION_MCP_URL = "https://mcp.notion.com/mcp"


async def build_nango_notion_mcp_tools(connection_id: str) -> list[Any]:
    """Discover and create all Notion tools via Notion's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with Notion's MCP endpoint.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "notion": {
            "url": NOTION_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d Notion MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
