"""Mailchimp Email Marketing tools backed by Nango proxy.

Each tool wraps a Mailchimp Marketing API v3.0 endpoint, routing the call
through the Nango proxy so that OAuth token management is handled entirely
by Nango.
"""

import hashlib
import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "mailchimp"
_MC_BASE = "3.0"


def _email_to_hash(email: str) -> str:
    """Return the MD5 hex digest of a lowercased email (Mailchimp subscriber hash)."""
    return hashlib.md5(email.strip().lower().encode()).hexdigest()


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListAudiencesInput(BaseModel):
    count: Optional[int] = Field(
        default=10,
        description="Number of audiences to return (max 1000, default 10)",
    )
    offset: Optional[int] = Field(
        default=0,
        description="Pagination offset (default 0)",
    )


class GetAudienceInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")


class ListMembersInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    count: Optional[int] = Field(
        default=10,
        description="Number of members to return (max 1000, default 10)",
    )
    offset: Optional[int] = Field(
        default=0,
        description="Pagination offset (default 0)",
    )
    status: Optional[str] = Field(
        default=None,
        description=(
            "Filter by subscription status: 'subscribed', 'unsubscribed', "
            "'cleaned', 'pending', or 'transactional'"
        ),
    )


class GetMemberInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    email: str = Field(..., description="Subscriber email address")


class AddMemberInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    email: str = Field(..., description="Subscriber email address")
    status: str = Field(
        default="subscribed",
        description=(
            "Subscription status: 'subscribed', 'unsubscribed', 'cleaned', "
            "'pending', or 'transactional'"
        ),
    )
    first_name: Optional[str] = Field(default=None, description="First name (FNAME merge field)")
    last_name: Optional[str] = Field(default=None, description="Last name (LNAME merge field)")
    tags: Optional[list[str]] = Field(default=None, description="Tags to assign to the subscriber")


class UpdateMemberInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    email: str = Field(..., description="Subscriber email address")
    status: Optional[str] = Field(
        default=None,
        description="New subscription status: 'subscribed', 'unsubscribed', 'cleaned', or 'pending'",
    )
    first_name: Optional[str] = Field(default=None, description="First name (FNAME merge field)")
    last_name: Optional[str] = Field(default=None, description="Last name (LNAME merge field)")


class DeleteMemberInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    email: str = Field(..., description="Subscriber email address to archive")


class ListCampaignsInput(BaseModel):
    count: Optional[int] = Field(
        default=10,
        description="Number of campaigns to return (max 1000, default 10)",
    )
    offset: Optional[int] = Field(
        default=0,
        description="Pagination offset (default 0)",
    )
    status: Optional[str] = Field(
        default=None,
        description="Filter by status: 'save', 'paused', 'schedule', 'sending', or 'sent'",
    )


class GetCampaignInput(BaseModel):
    campaign_id: str = Field(..., description="Mailchimp campaign ID")


class CreateCampaignInput(BaseModel):
    campaign_type: str = Field(
        default="regular",
        description="Campaign type: 'regular', 'plaintext', 'absplit', 'rss', or 'variate'",
    )
    list_id: str = Field(..., description="Audience/list ID to send to")
    subject: str = Field(..., description="Email subject line")
    from_name: str = Field(..., description="Sender name shown to recipients")
    reply_to: str = Field(..., description="Reply-to email address")
    preview_text: Optional[str] = Field(default=None, description="Preview text shown in inbox")


class UpdateCampaignInput(BaseModel):
    campaign_id: str = Field(..., description="Mailchimp campaign ID")
    subject: Optional[str] = Field(default=None, description="New email subject line")
    from_name: Optional[str] = Field(default=None, description="New sender name")
    reply_to: Optional[str] = Field(default=None, description="New reply-to email address")
    preview_text: Optional[str] = Field(default=None, description="New preview text")


class DeleteCampaignInput(BaseModel):
    campaign_id: str = Field(..., description="Mailchimp campaign ID to delete")


class SendCampaignInput(BaseModel):
    campaign_id: str = Field(..., description="Mailchimp campaign ID to send")


class ListTemplatesInput(BaseModel):
    count: Optional[int] = Field(
        default=10,
        description="Number of templates to return (max 1000, default 10)",
    )
    offset: Optional[int] = Field(
        default=0,
        description="Pagination offset (default 0)",
    )
    template_type: Optional[str] = Field(
        default=None,
        description="Filter by type: 'user', 'base', or 'gallery'",
    )


class SearchMembersInput(BaseModel):
    query: str = Field(
        ...,
        description="Search query string (email address or name to search for)",
    )
    list_id: Optional[str] = Field(
        default=None,
        description="Limit search to a specific audience/list ID",
    )


class ManageTagsInput(BaseModel):
    list_id: str = Field(..., description="Mailchimp audience/list ID")
    email: str = Field(..., description="Subscriber email address")
    tags: list[dict[str, str]] = Field(
        ...,
        description=(
            "List of tag objects. Each must have 'name' (tag name) and 'status' "
            "('active' to add, 'inactive' to remove). "
            "Example: [{'name': 'VIP', 'status': 'active'}]"
        ),
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_ping(client: NangoProxyClient) -> StructuredTool:

    async def _ping() -> str:
        result = await client.get(f"{_MC_BASE}/ping")
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_ping,
        name="nango_mailchimp_ping",
        description="Health check for the Mailchimp API connection.",
    )


def _make_list_audiences(client: NangoProxyClient) -> StructuredTool:

    async def _list_audiences(
        count: Optional[int] = 10,
        offset: Optional[int] = 0,
    ) -> str:
        result = await client.get(
            f"{_MC_BASE}/lists",
            params={"count": count or 10, "offset": offset or 0},
        )
        lists = result.get("lists", [])
        return json.dumps(
            {"total_items": result.get("total_items", len(lists)), "lists": lists},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_audiences,
        name="nango_mailchimp_list_audiences",
        description="List all Mailchimp audiences (lists) in the account.",
        args_schema=ListAudiencesInput,
    )


def _make_get_audience(client: NangoProxyClient) -> StructuredTool:

    async def _get_audience(list_id: str = "") -> str:
        result = await client.get(f"{_MC_BASE}/lists/{list_id}")
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_audience,
        name="nango_mailchimp_get_audience",
        description="Get details of a specific Mailchimp audience/list by its ID.",
        args_schema=GetAudienceInput,
    )


def _make_list_members(client: NangoProxyClient) -> StructuredTool:

    async def _list_members(
        list_id: str = "",
        count: Optional[int] = 10,
        offset: Optional[int] = 0,
        status: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"count": count or 10, "offset": offset or 0}
        if status:
            params["status"] = status
        result = await client.get(
            f"{_MC_BASE}/lists/{list_id}/members",
            params=params,
        )
        members = result.get("members", [])
        return json.dumps(
            {"total_items": result.get("total_items", len(members)), "members": members},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_members,
        name="nango_mailchimp_list_members",
        description=(
            "List members (subscribers) of a Mailchimp audience. "
            "Optionally filter by subscription status."
        ),
        args_schema=ListMembersInput,
    )


def _make_get_member(client: NangoProxyClient) -> StructuredTool:

    async def _get_member(list_id: str = "", email: str = "") -> str:
        subscriber_hash = _email_to_hash(email)
        result = await client.get(
            f"{_MC_BASE}/lists/{list_id}/members/{subscriber_hash}",
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_member,
        name="nango_mailchimp_get_member",
        description="Get details of a specific subscriber by email address in an audience.",
        args_schema=GetMemberInput,
    )


def _make_add_member(client: NangoProxyClient) -> StructuredTool:

    async def _add_member(
        list_id: str = "",
        email: str = "",
        status: str = "subscribed",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> str:
        body: dict[str, Any] = {
            "email_address": email,
            "status": status,
        }
        merge_fields: dict[str, str] = {}
        if first_name:
            merge_fields["FNAME"] = first_name
        if last_name:
            merge_fields["LNAME"] = last_name
        if merge_fields:
            body["merge_fields"] = merge_fields
        if tags:
            body["tags"] = tags

        result = await client.post(
            f"{_MC_BASE}/lists/{list_id}/members",
            json_body=body,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_add_member,
        name="nango_mailchimp_add_member",
        description=(
            "Add a new subscriber to a Mailchimp audience. "
            "Provide at least an email address and subscription status."
        ),
        args_schema=AddMemberInput,
    )


def _make_update_member(client: NangoProxyClient) -> StructuredTool:

    async def _update_member(
        list_id: str = "",
        email: str = "",
        status: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if status is not None:
            body["status"] = status
        merge_fields: dict[str, str] = {}
        if first_name is not None:
            merge_fields["FNAME"] = first_name
        if last_name is not None:
            merge_fields["LNAME"] = last_name
        if merge_fields:
            body["merge_fields"] = merge_fields

        if not body:
            return json.dumps({"error": "No fields provided to update"}, indent=2)

        subscriber_hash = _email_to_hash(email)
        result = await client.patch(
            f"{_MC_BASE}/lists/{list_id}/members/{subscriber_hash}",
            json_body=body,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_update_member,
        name="nango_mailchimp_update_member",
        description=(
            "Update an existing subscriber's details in a Mailchimp audience. "
            "Provide the email to identify the member and any fields to change."
        ),
        args_schema=UpdateMemberInput,
    )


def _make_delete_member(client: NangoProxyClient) -> StructuredTool:

    async def _delete_member(list_id: str = "", email: str = "") -> str:
        subscriber_hash = _email_to_hash(email)
        await client.delete(
            f"{_MC_BASE}/lists/{list_id}/members/{subscriber_hash}",
        )
        return json.dumps(
            {"success": True, "email": email, "action": "archived"},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_member,
        name="nango_mailchimp_delete_member",
        description="Archive (soft-delete) a subscriber from a Mailchimp audience by email.",
        args_schema=DeleteMemberInput,
    )


def _make_list_campaigns(client: NangoProxyClient) -> StructuredTool:

    async def _list_campaigns(
        count: Optional[int] = 10,
        offset: Optional[int] = 0,
        status: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"count": count or 10, "offset": offset or 0}
        if status:
            params["status"] = status
        result = await client.get(f"{_MC_BASE}/campaigns", params=params)
        campaigns = result.get("campaigns", [])
        return json.dumps(
            {"total_items": result.get("total_items", len(campaigns)), "campaigns": campaigns},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_campaigns,
        name="nango_mailchimp_list_campaigns",
        description="List Mailchimp campaigns with optional status filter.",
        args_schema=ListCampaignsInput,
    )


def _make_get_campaign(client: NangoProxyClient) -> StructuredTool:

    async def _get_campaign(campaign_id: str = "") -> str:
        result = await client.get(f"{_MC_BASE}/campaigns/{campaign_id}")
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_campaign,
        name="nango_mailchimp_get_campaign",
        description="Get full details of a single Mailchimp campaign by its ID.",
        args_schema=GetCampaignInput,
    )


def _make_create_campaign(client: NangoProxyClient) -> StructuredTool:

    async def _create_campaign(
        campaign_type: str = "regular",
        list_id: str = "",
        subject: str = "",
        from_name: str = "",
        reply_to: str = "",
        preview_text: Optional[str] = None,
    ) -> str:
        settings: dict[str, Any] = {
            "subject_line": subject,
            "from_name": from_name,
            "reply_to": reply_to,
        }
        if preview_text:
            settings["preview_text"] = preview_text

        body: dict[str, Any] = {
            "type": campaign_type,
            "recipients": {"list_id": list_id},
            "settings": settings,
        }
        result = await client.post(
            f"{_MC_BASE}/campaigns",
            json_body=body,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_campaign,
        name="nango_mailchimp_create_campaign",
        description=(
            "Create a new Mailchimp campaign. Provide the audience list ID, "
            "subject line, sender name, and reply-to address."
        ),
        args_schema=CreateCampaignInput,
    )


def _make_update_campaign(client: NangoProxyClient) -> StructuredTool:

    async def _update_campaign(
        campaign_id: str = "",
        subject: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
        preview_text: Optional[str] = None,
    ) -> str:
        settings: dict[str, Any] = {}
        if subject is not None:
            settings["subject_line"] = subject
        if from_name is not None:
            settings["from_name"] = from_name
        if reply_to is not None:
            settings["reply_to"] = reply_to
        if preview_text is not None:
            settings["preview_text"] = preview_text

        if not settings:
            return json.dumps({"error": "No fields provided to update"}, indent=2)

        result = await client.patch(
            f"{_MC_BASE}/campaigns/{campaign_id}",
            json_body={"settings": settings},
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_update_campaign,
        name="nango_mailchimp_update_campaign",
        description=(
            "Update a Mailchimp campaign's settings (subject, sender name, "
            "reply-to, or preview text)."
        ),
        args_schema=UpdateCampaignInput,
    )


def _make_delete_campaign(client: NangoProxyClient) -> StructuredTool:

    async def _delete_campaign(campaign_id: str = "") -> str:
        await client.delete(f"{_MC_BASE}/campaigns/{campaign_id}")
        return json.dumps(
            {"success": True, "campaign_id": campaign_id},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_campaign,
        name="nango_mailchimp_delete_campaign",
        description="Delete a Mailchimp campaign by its ID.",
        args_schema=DeleteCampaignInput,
    )


def _make_send_campaign(client: NangoProxyClient) -> StructuredTool:

    async def _send_campaign(campaign_id: str = "") -> str:
        await client.post(
            f"{_MC_BASE}/campaigns/{campaign_id}/actions/send",
            json_body={},
        )
        return json.dumps(
            {"success": True, "campaign_id": campaign_id, "action": "sent"},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_send_campaign,
        name="nango_mailchimp_send_campaign",
        description=(
            "Send a Mailchimp campaign immediately. The campaign must be in "
            "'save' status and have content set before sending."
        ),
        args_schema=SendCampaignInput,
    )


def _make_list_templates(client: NangoProxyClient) -> StructuredTool:

    async def _list_templates(
        count: Optional[int] = 10,
        offset: Optional[int] = 0,
        template_type: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"count": count or 10, "offset": offset or 0}
        if template_type:
            params["type"] = template_type
        result = await client.get(f"{_MC_BASE}/templates", params=params)
        templates = result.get("templates", [])
        return json.dumps(
            {"total_items": result.get("total_items", len(templates)), "templates": templates},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_templates,
        name="nango_mailchimp_list_templates",
        description="List Mailchimp email templates. Optionally filter by type: 'user', 'base', or 'gallery'.",
        args_schema=ListTemplatesInput,
    )


def _make_search_members(client: NangoProxyClient) -> StructuredTool:

    async def _search_members(
        query: str = "",
        list_id: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"query": query}
        if list_id:
            params["list_id"] = list_id
        result = await client.get(f"{_MC_BASE}/search-members", params=params)
        matches = result.get("exact_matches", {}).get("members", [])
        full_matches = result.get("full_search", {}).get("members", [])
        return json.dumps(
            {
                "exact_matches": matches,
                "full_search_matches": full_matches,
                "total_exact": len(matches),
                "total_full_search": len(full_matches),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search_members,
        name="nango_mailchimp_search_members",
        description=(
            "Search for Mailchimp subscribers by email or name across all audiences "
            "or within a specific audience."
        ),
        args_schema=SearchMembersInput,
    )


def _make_manage_tags(client: NangoProxyClient) -> StructuredTool:

    async def _manage_tags(
        list_id: str = "",
        email: str = "",
        tags: list[dict[str, str]] | None = None,
    ) -> str:
        subscriber_hash = _email_to_hash(email)
        await client.post(
            f"{_MC_BASE}/lists/{list_id}/members/{subscriber_hash}/tags",
            json_body={"tags": tags or []},
        )
        return json.dumps(
            {"success": True, "email": email, "tags_applied": tags or []},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_manage_tags,
        name="nango_mailchimp_manage_tags",
        description=(
            "Add or remove tags from a Mailchimp subscriber. Each tag needs "
            "'name' and 'status' ('active' to add, 'inactive' to remove)."
        ),
        args_schema=ManageTagsInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_mailchimp_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Mailchimp Email Marketing tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_ping(client),
        _make_list_audiences(client),
        _make_get_audience(client),
        _make_list_members(client),
        _make_get_member(client),
        _make_add_member(client),
        _make_update_member(client),
        _make_delete_member(client),
        _make_list_campaigns(client),
        _make_get_campaign(client),
        _make_create_campaign(client),
        _make_update_campaign(client),
        _make_delete_campaign(client),
        _make_send_campaign(client),
        _make_list_templates(client),
        _make_search_members(client),
        _make_manage_tags(client),
    ]
