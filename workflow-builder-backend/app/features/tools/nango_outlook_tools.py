"""Microsoft Outlook / Graph API tools backed by Nango proxy.

Each tool wraps a Microsoft Graph API endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
Covers both Mail and Calendar operations.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "outlook"
_GRAPH_BASE = "/v1.0"


# ---------------------------------------------------------------------------
# Pydantic input schemas — Mail
# ---------------------------------------------------------------------------

class ListMailFoldersInput(BaseModel):
    top: int = Field(default=25, description="Maximum folders to return")


class ListMessagesInput(BaseModel):
    folder_id: str = Field(default="inbox", description="Mail folder ID or well-known name (inbox, sentitems, drafts)")
    top: int = Field(default=10, description="Maximum messages to return")
    search: Optional[str] = Field(default=None, description="Search query (OData $search)")
    filter_query: Optional[str] = Field(default=None, description="OData $filter expression")


class GetMessageInput(BaseModel):
    message_id: str = Field(..., description="The message ID to retrieve")


class SendMessageInput(BaseModel):
    to: str = Field(..., description="Recipient email address(es), comma-separated")
    subject: str = Field(..., description="Email subject")
    body: str = Field(..., description="Email body (HTML supported)")
    cc: Optional[str] = Field(default=None, description="CC recipients, comma-separated")
    is_html: bool = Field(default=True, description="Whether body is HTML (default true)")


class CreateDraftInput(BaseModel):
    to: str = Field(..., description="Recipient email address(es), comma-separated")
    subject: str = Field(..., description="Email subject")
    body: str = Field(..., description="Email body (HTML supported)")
    cc: Optional[str] = Field(default=None, description="CC recipients, comma-separated")
    is_html: bool = Field(default=True, description="Whether body is HTML")


class ReplyMessageInput(BaseModel):
    message_id: str = Field(..., description="The message ID to reply to")
    comment: str = Field(..., description="Reply body text (HTML supported)")


class SearchMessagesInput(BaseModel):
    query: str = Field(..., description="Search query for messages")
    top: int = Field(default=10, description="Maximum results to return")


# ---------------------------------------------------------------------------
# Pydantic input schemas — Calendar
# ---------------------------------------------------------------------------

class ListEventsInput(BaseModel):
    top: int = Field(default=10, description="Maximum events to return")
    start_datetime: Optional[str] = Field(default=None, description="Start of time range (ISO 8601, e.g. '2026-04-15T00:00:00Z')")
    end_datetime: Optional[str] = Field(default=None, description="End of time range (ISO 8601)")


class GetEventInput(BaseModel):
    event_id: str = Field(..., description="The calendar event ID")


class CreateEventInput(BaseModel):
    subject: str = Field(..., description="Event subject/title")
    start: str = Field(..., description="Start datetime in ISO 8601 format (e.g. '2026-04-16T10:00:00')")
    end: str = Field(..., description="End datetime in ISO 8601 format")
    timezone: str = Field(default="UTC", description="Timezone for start/end (e.g. 'Europe/Athens')")
    body: Optional[str] = Field(default=None, description="Event body/description (HTML)")
    location: Optional[str] = Field(default=None, description="Event location")
    attendees: Optional[str] = Field(default=None, description="Attendee emails, comma-separated")
    is_online_meeting: bool = Field(default=False, description="Create as Teams meeting")


class UpdateEventInput(BaseModel):
    event_id: str = Field(..., description="The calendar event ID to update")
    subject: Optional[str] = Field(default=None, description="Updated subject")
    start: Optional[str] = Field(default=None, description="Updated start datetime (ISO 8601)")
    end: Optional[str] = Field(default=None, description="Updated end datetime (ISO 8601)")
    timezone: str = Field(default="UTC", description="Timezone for start/end")
    body: Optional[str] = Field(default=None, description="Updated body (HTML)")
    location: Optional[str] = Field(default=None, description="Updated location")


class DeleteEventInput(BaseModel):
    event_id: str = Field(..., description="The calendar event ID to delete")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_recipient_list(addresses: str) -> list[dict[str, Any]]:
    return [
        {"emailAddress": {"address": a.strip()}}
        for a in addresses.split(",")
        if a.strip()
    ]


def _summarize_message(msg: dict[str, Any]) -> dict[str, Any]:
    body = msg.get("body", {})
    return {
        "id": msg.get("id"),
        "subject": msg.get("subject"),
        "from": msg.get("from", {}).get("emailAddress", {}).get("address"),
        "toRecipients": [r.get("emailAddress", {}).get("address") for r in msg.get("toRecipients", [])],
        "ccRecipients": [r.get("emailAddress", {}).get("address") for r in msg.get("ccRecipients", [])],
        "receivedDateTime": msg.get("receivedDateTime"),
        "isRead": msg.get("isRead"),
        "hasAttachments": msg.get("hasAttachments"),
        "bodyPreview": msg.get("bodyPreview", "")[:500],
        "body": body.get("content", "")[:3000] if body else "",
        "webLink": msg.get("webLink"),
    }


def _summarize_event(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ev.get("id"),
        "subject": ev.get("subject"),
        "start": ev.get("start"),
        "end": ev.get("end"),
        "location": ev.get("location", {}).get("displayName"),
        "organizer": ev.get("organizer", {}).get("emailAddress", {}).get("address"),
        "attendees": [
            a.get("emailAddress", {}).get("address")
            for a in ev.get("attendees", [])
        ],
        "isOnlineMeeting": ev.get("isOnlineMeeting"),
        "onlineMeetingUrl": ev.get("onlineMeetingUrl"),
        "bodyPreview": ev.get("bodyPreview", "")[:500],
        "webLink": ev.get("webLink"),
    }


# ---------------------------------------------------------------------------
# Mail tool implementations
# ---------------------------------------------------------------------------

def _make_list_mail_folders(client: NangoProxyClient) -> StructuredTool:

    async def _list_mail_folders(top: int = 25) -> str:
        result = await client.get(
            f"{_GRAPH_BASE}/me/mailFolders",
            params={"$top": top},
        )
        folders = result.get("value", [])
        return json.dumps([
            {"id": f.get("id"), "displayName": f.get("displayName"), "totalItemCount": f.get("totalItemCount"), "unreadItemCount": f.get("unreadItemCount")}
            for f in folders
        ], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_mail_folders,
        name="nango_outlook_list_mail_folders",
        description="List Outlook mail folders (inbox, sent, drafts, etc.).",
        args_schema=ListMailFoldersInput,
    )


def _make_list_messages(client: NangoProxyClient) -> StructuredTool:

    async def _list_messages(
        folder_id: str = "inbox",
        top: int = 10,
        search: Optional[str] = None,
        filter_query: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"$top": top}
        if search:
            params["$search"] = f'"{search}"'
        if filter_query:
            params["$filter"] = filter_query

        result = await client.get(
            f"{_GRAPH_BASE}/me/mailFolders/{folder_id}/messages",
            params=params,
        )
        messages = result.get("value", [])
        return json.dumps([_summarize_message(m) for m in messages], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_messages,
        name="nango_outlook_list_messages",
        description="List messages in an Outlook mail folder with optional search and filter.",
        args_schema=ListMessagesInput,
    )


def _make_get_message(client: NangoProxyClient) -> StructuredTool:

    async def _get_message(message_id: str = "") -> str:
        result = await client.get(f"{_GRAPH_BASE}/me/messages/{message_id}")
        return json.dumps(_summarize_message(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_message,
        name="nango_outlook_get_message",
        description="Get the full details of a specific Outlook message by ID.",
        args_schema=GetMessageInput,
    )


def _make_send_message(client: NangoProxyClient) -> StructuredTool:

    async def _send_message(
        to: str = "",
        subject: str = "",
        body: str = "",
        cc: Optional[str] = None,
        is_html: bool = True,
    ) -> str:
        payload: dict[str, Any] = {
            "message": {
                "subject": subject,
                "body": {
                    "contentType": "HTML" if is_html else "Text",
                    "content": body,
                },
                "toRecipients": _build_recipient_list(to),
            },
        }
        if cc:
            payload["message"]["ccRecipients"] = _build_recipient_list(cc)

        await client.post(f"{_GRAPH_BASE}/me/sendMail", json_body=payload)
        return json.dumps({"status": "sent", "to": to, "subject": subject}, indent=2)

    return StructuredTool.from_function(
        coroutine=_send_message,
        name="nango_outlook_send_message",
        description="Send an email via Outlook. Supports HTML body, CC, and multiple recipients.",
        args_schema=SendMessageInput,
    )


def _make_create_draft(client: NangoProxyClient) -> StructuredTool:

    async def _create_draft(
        to: str = "",
        subject: str = "",
        body: str = "",
        cc: Optional[str] = None,
        is_html: bool = True,
    ) -> str:
        payload: dict[str, Any] = {
            "subject": subject,
            "body": {
                "contentType": "HTML" if is_html else "Text",
                "content": body,
            },
            "toRecipients": _build_recipient_list(to),
        }
        if cc:
            payload["ccRecipients"] = _build_recipient_list(cc)

        result = await client.post(f"{_GRAPH_BASE}/me/messages", json_body=payload)
        return json.dumps({
            "id": result.get("id"),
            "subject": result.get("subject"),
            "status": "draft_created",
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_draft,
        name="nango_outlook_create_draft",
        description="Create a draft email in Outlook without sending it.",
        args_schema=CreateDraftInput,
    )


def _make_reply_message(client: NangoProxyClient) -> StructuredTool:

    async def _reply_message(message_id: str = "", comment: str = "") -> str:
        await client.post(
            f"{_GRAPH_BASE}/me/messages/{message_id}/reply",
            json_body={"comment": comment},
        )
        return json.dumps({"status": "replied", "message_id": message_id}, indent=2)

    return StructuredTool.from_function(
        coroutine=_reply_message,
        name="nango_outlook_reply_message",
        description="Reply to an Outlook message.",
        args_schema=ReplyMessageInput,
    )


def _make_search_messages(client: NangoProxyClient) -> StructuredTool:

    async def _search_messages(query: str = "", top: int = 10) -> str:
        result = await client.get(
            f"{_GRAPH_BASE}/me/messages",
            params={"$search": f'"{query}"', "$top": top},
        )
        messages = result.get("value", [])
        return json.dumps([_summarize_message(m) for m in messages], indent=2)

    return StructuredTool.from_function(
        coroutine=_search_messages,
        name="nango_outlook_search_messages",
        description="Search Outlook messages across all folders using a keyword query.",
        args_schema=SearchMessagesInput,
    )


# ---------------------------------------------------------------------------
# Calendar tool implementations
# ---------------------------------------------------------------------------

def _make_list_events(client: NangoProxyClient) -> StructuredTool:

    async def _list_events(
        top: int = 10,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
    ) -> str:
        if start_datetime and end_datetime:
            result = await client.get(
                f"{_GRAPH_BASE}/me/calendarView",
                params={
                    "startDateTime": start_datetime,
                    "endDateTime": end_datetime,
                    "$top": top,
                    "$orderby": "start/dateTime",
                },
            )
        else:
            result = await client.get(
                f"{_GRAPH_BASE}/me/events",
                params={"$top": top, "$orderby": "start/dateTime"},
            )
        events = result.get("value", [])
        return json.dumps([_summarize_event(e) for e in events], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_events,
        name="nango_outlook_list_events",
        description="List upcoming calendar events. Optionally filter by a date range.",
        args_schema=ListEventsInput,
    )


def _make_get_event(client: NangoProxyClient) -> StructuredTool:

    async def _get_event(event_id: str = "") -> str:
        result = await client.get(f"{_GRAPH_BASE}/me/events/{event_id}")
        return json.dumps(_summarize_event(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_event,
        name="nango_outlook_get_event",
        description="Get details of a specific calendar event by ID.",
        args_schema=GetEventInput,
    )


def _make_create_event(client: NangoProxyClient) -> StructuredTool:

    async def _create_event(
        subject: str = "",
        start: str = "",
        end: str = "",
        timezone: str = "UTC",
        body: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[str] = None,
        is_online_meeting: bool = False,
    ) -> str:
        payload: dict[str, Any] = {
            "subject": subject,
            "start": {"dateTime": start, "timeZone": timezone},
            "end": {"dateTime": end, "timeZone": timezone},
        }
        if body:
            payload["body"] = {"contentType": "HTML", "content": body}
        if location:
            payload["location"] = {"displayName": location}
        if attendees:
            payload["attendees"] = [
                {"emailAddress": {"address": a.strip()}, "type": "required"}
                for a in attendees.split(",")
                if a.strip()
            ]
        if is_online_meeting:
            payload["isOnlineMeeting"] = True
            payload["onlineMeetingProvider"] = "teamsForBusiness"

        result = await client.post(f"{_GRAPH_BASE}/me/events", json_body=payload)
        return json.dumps(_summarize_event(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_create_event,
        name="nango_outlook_create_event",
        description="Create a new calendar event in Outlook. Supports attendees, location, and Teams meetings.",
        args_schema=CreateEventInput,
    )


def _make_update_event(client: NangoProxyClient) -> StructuredTool:

    async def _update_event(
        event_id: str = "",
        subject: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        timezone: str = "UTC",
        body: Optional[str] = None,
        location: Optional[str] = None,
    ) -> str:
        payload: dict[str, Any] = {}
        if subject:
            payload["subject"] = subject
        if start:
            payload["start"] = {"dateTime": start, "timeZone": timezone}
        if end:
            payload["end"] = {"dateTime": end, "timeZone": timezone}
        if body:
            payload["body"] = {"contentType": "HTML", "content": body}
        if location:
            payload["location"] = {"displayName": location}

        result = await client.patch(
            f"{_GRAPH_BASE}/me/events/{event_id}",
            json_body=payload,
        )
        return json.dumps(_summarize_event(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_update_event,
        name="nango_outlook_update_event",
        description="Update an existing calendar event (subject, time, location, body).",
        args_schema=UpdateEventInput,
    )


def _make_delete_event(client: NangoProxyClient) -> StructuredTool:

    async def _delete_event(event_id: str = "") -> str:
        await client.delete(f"{_GRAPH_BASE}/me/events/{event_id}")
        return json.dumps({"status": "deleted", "event_id": event_id}, indent=2)

    return StructuredTool.from_function(
        coroutine=_delete_event,
        name="nango_outlook_delete_event",
        description="Delete a calendar event from Outlook.",
        args_schema=DeleteEventInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_outlook_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Outlook (Microsoft Graph) tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_mail_folders(client),
        _make_list_messages(client),
        _make_get_message(client),
        _make_send_message(client),
        _make_create_draft(client),
        _make_reply_message(client),
        _make_search_messages(client),
        _make_list_events(client),
        _make_get_event(client),
        _make_create_event(client),
        _make_update_event(client),
        _make_delete_event(client),
    ]
