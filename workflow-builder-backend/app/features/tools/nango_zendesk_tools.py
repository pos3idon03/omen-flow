"""Zendesk Helpdesk tools backed by Nango proxy.

Each tool wraps a Zendesk REST API v2 endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "zendesk"
_ZD_BASE = "api/v2"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class SearchTicketsInput(BaseModel):
    query: str = Field(
        ...,
        description=(
            "Zendesk search query string. Supports the Zendesk search syntax, "
            "e.g. 'type:ticket status:open', 'requester:user@example.com', "
            "'subject:billing created>2024-01-01'"
        ),
    )
    per_page: Optional[int] = Field(
        default=25,
        description="Number of results per page (max 100, default 25)",
    )


class ListTicketsInput(BaseModel):
    per_page: Optional[int] = Field(
        default=25,
        description="Number of tickets per page (max 100, default 25)",
    )
    sort_by: Optional[str] = Field(
        default="created_at",
        description="Sort field: 'created_at', 'updated_at', 'priority', 'status', or 'ticket_type'",
    )
    sort_order: Optional[str] = Field(
        default="desc",
        description="Sort order: 'asc' or 'desc'",
    )


class GetTicketInput(BaseModel):
    ticket_id: int = Field(..., description="Zendesk ticket ID")


class CreateTicketInput(BaseModel):
    subject: str = Field(..., description="Ticket subject line")
    description: str = Field(
        ...,
        description="Initial ticket description / comment body",
    )
    priority: Optional[str] = Field(
        default=None,
        description="Ticket priority: 'urgent', 'high', 'normal', or 'low'",
    )
    ticket_type: Optional[str] = Field(
        default=None,
        description="Ticket type: 'problem', 'incident', 'question', or 'task'",
    )
    tags: Optional[list[str]] = Field(
        default=None,
        description="Optional list of tags to apply to the ticket",
    )
    requester_email: Optional[str] = Field(
        default=None,
        description="Email of the requester (creates or finds user automatically)",
    )


class UpdateTicketInput(BaseModel):
    ticket_id: int = Field(..., description="Zendesk ticket ID")
    subject: Optional[str] = Field(default=None, description="New subject")
    status: Optional[str] = Field(
        default=None,
        description="New status: 'new', 'open', 'pending', 'hold', 'solved', or 'closed'",
    )
    priority: Optional[str] = Field(
        default=None,
        description="New priority: 'urgent', 'high', 'normal', or 'low'",
    )
    tags: Optional[list[str]] = Field(
        default=None,
        description="Replace tags with this list",
    )
    assignee_id: Optional[int] = Field(
        default=None,
        description="Zendesk user ID of the new assignee",
    )


class DeleteTicketInput(BaseModel):
    ticket_id: int = Field(..., description="Zendesk ticket ID")


class AddCommentInput(BaseModel):
    ticket_id: int = Field(..., description="Zendesk ticket ID")
    body: str = Field(..., description="Comment text (supports Zendesk markdown)")
    public: Optional[bool] = Field(
        default=True,
        description="True for a public reply, False for an internal note",
    )


class ListUsersInput(BaseModel):
    per_page: Optional[int] = Field(
        default=25,
        description="Number of users per page (max 100, default 25)",
    )


class GetUserInput(BaseModel):
    user_id: int = Field(..., description="Zendesk user ID")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_search_tickets(client: NangoProxyClient) -> StructuredTool:

    async def _search_tickets(
        query: str = "",
        per_page: Optional[int] = 25,
    ) -> str:
        result = await client.get(
            f"{_ZD_BASE}/search",
            params={"query": query, "per_page": per_page or 25},
        )
        return json.dumps(
            {
                "count": result.get("count", 0),
                "results": result.get("results", []),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search_tickets,
        name="nango_zendesk_search_tickets",
        description=(
            "Search Zendesk tickets, users, and organizations using Zendesk search syntax. "
            "Example: 'type:ticket status:open priority:high'"
        ),
        args_schema=SearchTicketsInput,
    )


def _make_list_tickets(client: NangoProxyClient) -> StructuredTool:

    async def _list_tickets(
        per_page: Optional[int] = 25,
        sort_by: Optional[str] = "created_at",
        sort_order: Optional[str] = "desc",
    ) -> str:
        result = await client.get(
            f"{_ZD_BASE}/tickets",
            params={
                "per_page": per_page or 25,
                "sort_by": sort_by or "created_at",
                "sort_order": sort_order or "desc",
            },
        )
        tickets = result.get("tickets", [])
        return json.dumps(
            {"count": len(tickets), "tickets": tickets},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_tickets,
        name="nango_zendesk_list_tickets",
        description="List recent Zendesk tickets with optional sorting.",
        args_schema=ListTicketsInput,
    )


def _make_get_ticket(client: NangoProxyClient) -> StructuredTool:

    async def _get_ticket(ticket_id: int = 0) -> str:
        result = await client.get(f"{_ZD_BASE}/tickets/{ticket_id}")
        return json.dumps(result.get("ticket", result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_ticket,
        name="nango_zendesk_get_ticket",
        description="Get full details of a single Zendesk ticket by its ID.",
        args_schema=GetTicketInput,
    )


def _make_create_ticket(client: NangoProxyClient) -> StructuredTool:

    async def _create_ticket(
        subject: str = "",
        description: str = "",
        priority: Optional[str] = None,
        ticket_type: Optional[str] = None,
        tags: Optional[list[str]] = None,
        requester_email: Optional[str] = None,
    ) -> str:
        ticket_data: dict[str, Any] = {
            "subject": subject,
            "comment": {"body": description},
        }
        if priority:
            ticket_data["priority"] = priority
        if ticket_type:
            ticket_data["type"] = ticket_type
        if tags:
            ticket_data["tags"] = tags
        if requester_email:
            ticket_data["requester"] = {"email": requester_email}

        result = await client.post(
            f"{_ZD_BASE}/tickets",
            json_body={"ticket": ticket_data},
        )
        return json.dumps(result.get("ticket", result), indent=2)

    return StructuredTool.from_function(
        coroutine=_create_ticket,
        name="nango_zendesk_create_ticket",
        description=(
            "Create a new Zendesk support ticket. Provide at least a "
            "subject and description."
        ),
        args_schema=CreateTicketInput,
    )


def _make_update_ticket(client: NangoProxyClient) -> StructuredTool:

    async def _update_ticket(
        ticket_id: int = 0,
        subject: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        tags: Optional[list[str]] = None,
        assignee_id: Optional[int] = None,
    ) -> str:
        ticket_data: dict[str, Any] = {}
        if subject is not None:
            ticket_data["subject"] = subject
        if status is not None:
            ticket_data["status"] = status
        if priority is not None:
            ticket_data["priority"] = priority
        if tags is not None:
            ticket_data["tags"] = tags
        if assignee_id is not None:
            ticket_data["assignee_id"] = assignee_id

        result = await client.put(
            f"{_ZD_BASE}/tickets/{ticket_id}",
            json_body={"ticket": ticket_data},
        )
        return json.dumps(result.get("ticket", result), indent=2)

    return StructuredTool.from_function(
        coroutine=_update_ticket,
        name="nango_zendesk_update_ticket",
        description=(
            "Update an existing Zendesk ticket's subject, status, priority, "
            "tags, or assignee."
        ),
        args_schema=UpdateTicketInput,
    )


def _make_delete_ticket(client: NangoProxyClient) -> StructuredTool:

    async def _delete_ticket(ticket_id: int = 0) -> str:
        await client.delete(f"{_ZD_BASE}/tickets/{ticket_id}")
        return json.dumps(
            {"success": True, "ticket_id": ticket_id},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_ticket,
        name="nango_zendesk_delete_ticket",
        description="Permanently delete a Zendesk ticket by its ID.",
        args_schema=DeleteTicketInput,
    )


def _make_add_comment(client: NangoProxyClient) -> StructuredTool:

    async def _add_comment(
        ticket_id: int = 0,
        body: str = "",
        public: Optional[bool] = True,
    ) -> str:
        result = await client.put(
            f"{_ZD_BASE}/tickets/{ticket_id}",
            json_body={
                "ticket": {
                    "comment": {
                        "body": body,
                        "public": public if public is not None else True,
                    },
                },
            },
        )
        return json.dumps(result.get("ticket", result), indent=2)

    return StructuredTool.from_function(
        coroutine=_add_comment,
        name="nango_zendesk_add_comment",
        description=(
            "Add a comment to a Zendesk ticket. Set public=True for a "
            "customer-visible reply or public=False for an internal note."
        ),
        args_schema=AddCommentInput,
    )


def _make_list_users(client: NangoProxyClient) -> StructuredTool:

    async def _list_users(per_page: Optional[int] = 25) -> str:
        result = await client.get(
            f"{_ZD_BASE}/users",
            params={"per_page": per_page or 25},
        )
        users = result.get("users", [])
        return json.dumps(
            {"count": len(users), "users": users},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_users,
        name="nango_zendesk_list_users",
        description="List Zendesk users (agents, admins, end-users).",
        args_schema=ListUsersInput,
    )


def _make_get_user(client: NangoProxyClient) -> StructuredTool:

    async def _get_user(user_id: int = 0) -> str:
        result = await client.get(f"{_ZD_BASE}/users/{user_id}")
        return json.dumps(result.get("user", result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_user,
        name="nango_zendesk_get_user",
        description="Get details of a single Zendesk user by their ID.",
        args_schema=GetUserInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_zendesk_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Zendesk Helpdesk tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_search_tickets(client),
        _make_list_tickets(client),
        _make_get_ticket(client),
        _make_create_ticket(client),
        _make_update_ticket(client),
        _make_delete_ticket(client),
        _make_add_comment(client),
        _make_list_users(client),
        _make_get_user(client),
    ]
