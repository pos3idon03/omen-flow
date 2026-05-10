"""Confluence tools backed by Nango proxy.

Each tool wraps a Confluence Cloud REST API v1 endpoint, routing the call
through the Nango proxy so that OAuth token management is handled entirely
by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "confluence-lzjj"
_API_BASE = "wiki/rest/api"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class SearchInput(BaseModel):
    cql: str = Field(
        ...,
        description=(
            "Confluence Query Language string. "
            "Example: 'type=page AND space=DEV AND title~\"meeting\"'"
        ),
    )
    limit: int = Field(
        default=25,
        description="Maximum number of results (max 100, default 25)",
    )
    start: int = Field(
        default=0,
        description="Index of the first result to return (for pagination)",
    )
    expand: Optional[str] = Field(
        default=None,
        description=(
            "Comma-separated properties to expand on each result "
            "(e.g. 'content.body.storage,content.version')"
        ),
    )


class GetPageInput(BaseModel):
    page_id: str = Field(..., description="Confluence content ID of the page")
    expand: Optional[str] = Field(
        default="body.storage,version,space",
        description=(
            "Comma-separated properties to expand "
            "(default: 'body.storage,version,space')"
        ),
    )


class CreatePageInput(BaseModel):
    space_key: str = Field(..., description="Space key where the page will be created (e.g. 'DEV')")
    title: str = Field(..., description="Title of the new page")
    body: str = Field(
        default="",
        description="Page body in Confluence storage format (XHTML). Plain text is also accepted.",
    )
    parent_id: Optional[str] = Field(
        default=None,
        description="Content ID of the parent page. Omit to create at the space root.",
    )


class UpdatePageInput(BaseModel):
    page_id: str = Field(..., description="Confluence content ID of the page to update")
    title: str = Field(..., description="New title for the page")
    body: str = Field(..., description="New page body in Confluence storage format (XHTML)")
    version_number: int = Field(
        ...,
        description=(
            "Current version number of the page (required by Confluence for "
            "optimistic locking). Retrieve it first with nango_confluence_get_page."
        ),
    )


class DeletePageInput(BaseModel):
    page_id: str = Field(..., description="Confluence content ID of the page to delete/trash")


class ListSpacesInput(BaseModel):
    limit: int = Field(default=25, description="Maximum number of spaces (max 100, default 25)")
    start: int = Field(default=0, description="Index of the first space to return")
    type: Optional[str] = Field(
        default=None,
        description="Filter by space type: 'global' or 'personal'. Omit for all.",
    )


class GetSpaceInput(BaseModel):
    space_key: str = Field(..., description="Space key (e.g. 'DEV')")
    expand: Optional[str] = Field(
        default="description.plain",
        description="Comma-separated properties to expand (default: 'description.plain')",
    )


class GetPageChildrenInput(BaseModel):
    page_id: str = Field(..., description="Content ID of the parent page")
    limit: int = Field(default=25, description="Maximum number of child pages (max 100, default 25)")
    start: int = Field(default=0, description="Index of the first child to return")


class GetCommentsInput(BaseModel):
    page_id: str = Field(..., description="Content ID of the page to list comments for")
    limit: int = Field(default=25, description="Maximum number of comments (max 100, default 25)")
    start: int = Field(default=0, description="Index of the first comment to return")
    expand: Optional[str] = Field(
        default="body.storage",
        description="Comma-separated properties to expand (default: 'body.storage')",
    )


class AddCommentInput(BaseModel):
    page_id: str = Field(..., description="Content ID of the page to comment on")
    body: str = Field(..., description="Comment body in Confluence storage format (XHTML) or plain text")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _summarize_content(c: dict[str, Any]) -> dict[str, Any]:
    """Extract key fields from a Confluence content object."""
    version = c.get("version") or {}
    space = c.get("space") or {}
    body_storage = ((c.get("body") or {}).get("storage") or {}).get("value", "")
    return {
        "id": c.get("id"),
        "type": c.get("type"),
        "title": c.get("title"),
        "space_key": space.get("key"),
        "space_name": space.get("name"),
        "version": version.get("number"),
        "status": c.get("status"),
        "body_excerpt": body_storage[:2000] if body_storage else None,
        "_links": {
            "webui": (c.get("_links") or {}).get("webui"),
        },
    }


def _summarize_space(s: dict[str, Any]) -> dict[str, Any]:
    desc = (s.get("description") or {}).get("plain", {})
    return {
        "id": s.get("id"),
        "key": s.get("key"),
        "name": s.get("name"),
        "type": s.get("type"),
        "status": s.get("status"),
        "description": desc.get("value", "") if isinstance(desc, dict) else "",
    }


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_search(client: NangoProxyClient) -> StructuredTool:

    async def _search(
        cql: str = "",
        limit: int = 25,
        start: int = 0,
        expand: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "cql": cql,
            "limit": min(limit, 100),
            "start": start,
        }
        if expand:
            params["expand"] = expand

        result = await client.get(f"{_API_BASE}/content/search", params=params)
        results = result.get("results", [])
        return json.dumps(
            {
                "results": [_summarize_content(r) for r in results],
                "size": result.get("size", 0),
                "start": result.get("start", 0),
                "limit": result.get("limit", 0),
                "totalSize": result.get("totalSize"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search,
        name="nango_confluence_search",
        description=(
            "Search Confluence content using CQL (Confluence Query Language). "
            "Example: type=page AND space=DEV AND title~\"meeting\""
        ),
        args_schema=SearchInput,
    )


def _make_get_page(client: NangoProxyClient) -> StructuredTool:

    async def _get_page(
        page_id: str = "",
        expand: Optional[str] = "body.storage,version,space",
    ) -> str:
        params: dict[str, Any] = {}
        if expand:
            params["expand"] = expand
        result = await client.get(f"{_API_BASE}/content/{page_id}", params=params)
        return json.dumps(_summarize_content(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_page,
        name="nango_confluence_get_page",
        description="Get a Confluence page by its content ID, including body, version, and space info.",
        args_schema=GetPageInput,
    )


def _make_create_page(client: NangoProxyClient) -> StructuredTool:

    async def _create_page(
        space_key: str = "",
        title: str = "",
        body: str = "",
        parent_id: Optional[str] = None,
    ) -> str:
        payload: dict[str, Any] = {
            "type": "page",
            "title": title,
            "space": {"key": space_key},
            "body": {
                "storage": {
                    "value": body,
                    "representation": "storage",
                },
            },
        }
        if parent_id:
            payload["ancestors"] = [{"id": parent_id}]

        result = await client.post(f"{_API_BASE}/content", json_body=payload)
        return json.dumps(
            {
                "id": result.get("id"),
                "title": result.get("title"),
                "type": result.get("type"),
                "status": result.get("status"),
                "_links": {
                    "webui": (result.get("_links") or {}).get("webui"),
                },
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_create_page,
        name="nango_confluence_create_page",
        description=(
            "Create a new Confluence page in a space. "
            "Optionally specify a parent_id to nest under an existing page."
        ),
        args_schema=CreatePageInput,
    )


def _make_update_page(client: NangoProxyClient) -> StructuredTool:

    async def _update_page(
        page_id: str = "",
        title: str = "",
        body: str = "",
        version_number: int = 1,
    ) -> str:
        payload: dict[str, Any] = {
            "type": "page",
            "title": title,
            "body": {
                "storage": {
                    "value": body,
                    "representation": "storage",
                },
            },
            "version": {"number": version_number + 1},
        }

        result = await client.put(
            f"{_API_BASE}/content/{page_id}",
            json_body=payload,
        )
        return json.dumps(
            {
                "id": result.get("id"),
                "title": result.get("title"),
                "version": (result.get("version") or {}).get("number"),
                "updated": True,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_update_page,
        name="nango_confluence_update_page",
        description=(
            "Update an existing Confluence page's title and body. "
            "Requires the current version_number (use nango_confluence_get_page to retrieve it)."
        ),
        args_schema=UpdatePageInput,
    )


def _make_delete_page(client: NangoProxyClient) -> StructuredTool:

    async def _delete_page(page_id: str = "") -> str:
        await client.delete(f"{_API_BASE}/content/{page_id}")
        return json.dumps(
            {"id": page_id, "deleted": True},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_page,
        name="nango_confluence_delete_page",
        description="Delete (move to trash) a Confluence page by its content ID.",
        args_schema=DeletePageInput,
    )


def _make_list_spaces(client: NangoProxyClient) -> StructuredTool:

    async def _list_spaces(
        limit: int = 25,
        start: int = 0,
        type: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "limit": min(limit, 100),
            "start": start,
        }
        if type in ("global", "personal"):
            params["type"] = type

        result = await client.get(f"{_API_BASE}/space", params=params)
        spaces = result.get("results", [])
        return json.dumps(
            {
                "results": [_summarize_space(s) for s in spaces],
                "size": result.get("size", 0),
                "start": result.get("start", 0),
                "limit": result.get("limit", 0),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_spaces,
        name="nango_confluence_list_spaces",
        description="List Confluence spaces. Optionally filter by type ('global' or 'personal').",
        args_schema=ListSpacesInput,
    )


def _make_get_space(client: NangoProxyClient) -> StructuredTool:

    async def _get_space(
        space_key: str = "",
        expand: Optional[str] = "description.plain",
    ) -> str:
        params: dict[str, Any] = {}
        if expand:
            params["expand"] = expand
        result = await client.get(f"{_API_BASE}/space/{space_key}", params=params)
        return json.dumps(_summarize_space(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_space,
        name="nango_confluence_get_space",
        description="Get details of a specific Confluence space by its key.",
        args_schema=GetSpaceInput,
    )


def _make_get_page_children(client: NangoProxyClient) -> StructuredTool:

    async def _get_page_children(
        page_id: str = "",
        limit: int = 25,
        start: int = 0,
    ) -> str:
        params: dict[str, Any] = {
            "limit": min(limit, 100),
            "start": start,
        }
        result = await client.get(
            f"{_API_BASE}/content/{page_id}/child/page",
            params=params,
        )
        children = result.get("results", [])
        return json.dumps(
            {
                "results": [
                    {
                        "id": c.get("id"),
                        "title": c.get("title"),
                        "type": c.get("type"),
                        "status": c.get("status"),
                    }
                    for c in children
                ],
                "size": result.get("size", 0),
                "start": result.get("start", 0),
                "limit": result.get("limit", 0),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_page_children,
        name="nango_confluence_get_page_children",
        description="List child pages of a given Confluence page.",
        args_schema=GetPageChildrenInput,
    )


def _make_get_comments(client: NangoProxyClient) -> StructuredTool:

    async def _get_comments(
        page_id: str = "",
        limit: int = 25,
        start: int = 0,
        expand: Optional[str] = "body.storage",
    ) -> str:
        params: dict[str, Any] = {
            "limit": min(limit, 100),
            "start": start,
        }
        if expand:
            params["expand"] = expand

        result = await client.get(
            f"{_API_BASE}/content/{page_id}/child/comment",
            params=params,
        )
        comments = result.get("results", [])
        return json.dumps(
            {
                "results": [
                    {
                        "id": c.get("id"),
                        "title": c.get("title"),
                        "body": ((c.get("body") or {}).get("storage") or {}).get("value", ""),
                        "version": (c.get("version") or {}).get("number"),
                    }
                    for c in comments
                ],
                "size": result.get("size", 0),
                "start": result.get("start", 0),
                "limit": result.get("limit", 0),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_comments,
        name="nango_confluence_get_comments",
        description="List comments on a Confluence page.",
        args_schema=GetCommentsInput,
    )


def _make_add_comment(client: NangoProxyClient) -> StructuredTool:

    async def _add_comment(
        page_id: str = "",
        body: str = "",
    ) -> str:
        payload: dict[str, Any] = {
            "type": "comment",
            "container": {"id": page_id, "type": "page", "status": "current"},
            "body": {
                "storage": {
                    "value": body,
                    "representation": "storage",
                },
            },
        }
        result = await client.post(f"{_API_BASE}/content", json_body=payload)
        return json.dumps(
            {
                "id": result.get("id"),
                "type": result.get("type"),
                "title": result.get("title"),
                "created": True,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_add_comment,
        name="nango_confluence_add_comment",
        description="Add a comment to a Confluence page.",
        args_schema=AddCommentInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_confluence_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Confluence tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_search(client),
        _make_get_page(client),
        _make_create_page(client),
        _make_update_page(client),
        _make_delete_page(client),
        _make_list_spaces(client),
        _make_get_space(client),
        _make_get_page_children(client),
        _make_get_comments(client),
        _make_add_comment(client),
    ]
