"""Google Calendar tools backed by Nango proxy.

Each tool wraps a Google Calendar REST API endpoint, routing the call
through the Nango proxy so that OAuth token management is handled entirely
by Nango.
"""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "google-calendar"
_CALENDAR_BASE = "calendar/v3"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListCalendarsInput(BaseModel):
    max_results: int = Field(default=100, description="Maximum calendars to return")


class ListEventsInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID (default: primary)")
    max_results: int = Field(default=10, description="Maximum events to return")
    time_min: Optional[str] = Field(
        default=None,
        description="Lower bound (inclusive) for event start time in RFC3339 format, e.g. '2026-04-15T00:00:00Z'",
    )
    time_max: Optional[str] = Field(
        default=None,
        description="Upper bound (exclusive) for event end time in RFC3339 format",
    )
    query: Optional[str] = Field(
        default=None,
        description="Free text search terms to find events matching these terms",
    )
    order_by: str = Field(
        default="startTime",
        description="Sort order: 'startTime' or 'updated'",
    )
    single_events: bool = Field(
        default=True,
        description="Whether to expand recurring events into instances",
    )


class GetEventInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID")
    event_id: str = Field(..., description="The event ID to retrieve")


class CreateEventInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID")
    summary: str = Field(..., description="Title of the event")
    start_datetime: str = Field(
        ...,
        description="Start date/time in RFC3339 format, e.g. '2026-04-16T10:00:00+03:00'",
    )
    end_datetime: str = Field(
        ...,
        description="End date/time in RFC3339 format, e.g. '2026-04-16T11:00:00+03:00'",
    )
    timezone: str = Field(
        default="UTC",
        description="IANA timezone, e.g. 'Europe/Athens'",
    )
    description: Optional[str] = Field(default=None, description="Event description")
    location: Optional[str] = Field(default=None, description="Event location")
    attendees: Optional[list[str]] = Field(
        default=None,
        description="List of attendee email addresses",
    )
    send_updates: str = Field(
        default="none",
        description="Whether to send update notifications: 'all', 'externalOnly', or 'none'",
    )


class UpdateEventInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID")
    event_id: str = Field(..., description="The event ID to update")
    summary: Optional[str] = Field(default=None, description="New title")
    start_datetime: Optional[str] = Field(default=None, description="New start date/time (RFC3339)")
    end_datetime: Optional[str] = Field(default=None, description="New end date/time (RFC3339)")
    timezone: Optional[str] = Field(default=None, description="IANA timezone")
    description: Optional[str] = Field(default=None, description="New description")
    location: Optional[str] = Field(default=None, description="New location")
    attendees: Optional[list[str]] = Field(default=None, description="Updated attendee emails")
    send_updates: str = Field(default="none", description="Notification preference")


class DeleteEventInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID")
    event_id: str = Field(..., description="The event ID to delete")
    send_updates: str = Field(default="none", description="Notification preference")


class SearchEventsInput(BaseModel):
    calendar_id: str = Field(default="primary", description="Calendar ID")
    query: str = Field(..., description="Free text search query")
    time_min: Optional[str] = Field(default=None, description="Lower time bound (RFC3339)")
    time_max: Optional[str] = Field(default=None, description="Upper time bound (RFC3339)")
    max_results: int = Field(default=10, description="Maximum events to return")


class GetTimezoneInput(BaseModel):
    calendar_id: str = Field(
        default="primary",
        description="Calendar ID to retrieve timezone for (default: primary)",
    )


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _run_async(coro: Any) -> Any:
    """Run an async coroutine from a sync context (LangChain tool invocation)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor() as pool:
        return loop.run_in_executor(pool, asyncio.run, coro).__await__().__next__()


def _make_list_calendars(client: NangoProxyClient) -> StructuredTool:

    async def _list_calendars(max_results: int = 100) -> str:
        result = await client.get(
            f"{_CALENDAR_BASE}/users/me/calendarList",
            params={"maxResults": max_results},
        )
        calendars = result.get("items", [])
        summary = [
            {
                "id": c["id"],
                "summary": c.get("summary", ""),
                "primary": c.get("primary", False),
                "timeZone": c.get("timeZone"),
            }
            for c in calendars
        ]
        return json.dumps(summary, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_calendars,
        name="nango_gcal_list_calendars",
        description="List all Google Calendar calendars accessible to the user.",
        args_schema=ListCalendarsInput,
    )


def _make_list_events(client: NangoProxyClient) -> StructuredTool:

    async def _list_events(
        calendar_id: str = "primary",
        max_results: int = 10,
        time_min: Optional[str] = None,
        time_max: Optional[str] = None,
        query: Optional[str] = None,
        order_by: str = "startTime",
        single_events: bool = True,
    ) -> str:
        params: dict[str, Any] = {
            "maxResults": max_results,
            "singleEvents": single_events,
            "orderBy": order_by,
        }
        if time_min:
            params["timeMin"] = time_min
        if time_max:
            params["timeMax"] = time_max
        if query:
            params["q"] = query
        result = await client.get(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events",
            params=params,
        )
        events = result.get("items", [])
        summary = []
        for e in events:
            start = e.get("start", {})
            end = e.get("end", {})
            summary.append({
                "id": e.get("id"),
                "summary": e.get("summary", "(no title)"),
                "start": start.get("dateTime") or start.get("date"),
                "end": end.get("dateTime") or end.get("date"),
                "location": e.get("location"),
                "status": e.get("status"),
            })
        return json.dumps(summary, indent=2)

    return StructuredTool.from_function(
        coroutine=_list_events,
        name="nango_gcal_list_events",
        description=(
            "List events from a Google Calendar. Supports filtering by time range "
            "and free-text query. Returns event id, summary, start/end times, "
            "location, and status."
        ),
        args_schema=ListEventsInput,
    )


def _make_get_event(client: NangoProxyClient) -> StructuredTool:

    async def _get_event(
        calendar_id: str = "primary",
        event_id: str = "",
    ) -> str:
        result = await client.get(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events/{event_id}",
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_event,
        name="nango_gcal_get_event",
        description="Get the full details of a specific Google Calendar event by its ID.",
        args_schema=GetEventInput,
    )


def _make_create_event(client: NangoProxyClient) -> StructuredTool:

    async def _create_event(
        calendar_id: str = "primary",
        summary: str = "",
        start_datetime: str = "",
        end_datetime: str = "",
        timezone: str = "UTC",
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[list[str]] = None,
        send_updates: str = "none",
    ) -> str:
        body: dict[str, Any] = {
            "summary": summary,
            "start": {"dateTime": start_datetime, "timeZone": timezone},
            "end": {"dateTime": end_datetime, "timeZone": timezone},
        }
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if attendees:
            body["attendees"] = [{"email": email} for email in attendees]

        result = await client.post(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events",
            json_body=body,
            params={"sendUpdates": send_updates},
        )
        return json.dumps({
            "id": result.get("id"),
            "summary": result.get("summary"),
            "htmlLink": result.get("htmlLink"),
            "status": result.get("status"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_event,
        name="nango_gcal_create_event",
        description=(
            "Create a new event on Google Calendar. Requires summary, start, and "
            "end datetimes in RFC3339 format. Optionally set description, location, "
            "attendees, and timezone."
        ),
        args_schema=CreateEventInput,
    )


def _make_update_event(client: NangoProxyClient) -> StructuredTool:

    async def _update_event(
        calendar_id: str = "primary",
        event_id: str = "",
        summary: Optional[str] = None,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        timezone: Optional[str] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[list[str]] = None,
        send_updates: str = "none",
    ) -> str:
        body: dict[str, Any] = {}
        if summary is not None:
            body["summary"] = summary
        if start_datetime is not None:
            body["start"] = {"dateTime": start_datetime}
            if timezone:
                body["start"]["timeZone"] = timezone
        if end_datetime is not None:
            body["end"] = {"dateTime": end_datetime}
            if timezone:
                body["end"]["timeZone"] = timezone
        if description is not None:
            body["description"] = description
        if location is not None:
            body["location"] = location
        if attendees is not None:
            body["attendees"] = [{"email": email} for email in attendees]

        result = await client.patch(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events/{event_id}",
            json_body=body,
        )
        return json.dumps({
            "id": result.get("id"),
            "summary": result.get("summary"),
            "status": result.get("status"),
            "updated": result.get("updated"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_update_event,
        name="nango_gcal_update_event",
        description="Update an existing Google Calendar event. Only fields provided will be changed.",
        args_schema=UpdateEventInput,
    )


def _make_delete_event(client: NangoProxyClient) -> StructuredTool:

    async def _delete_event(
        calendar_id: str = "primary",
        event_id: str = "",
        send_updates: str = "none",
    ) -> str:
        await client.delete(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events/{event_id}",
            params={"sendUpdates": send_updates},
        )
        return json.dumps({"deleted": True, "event_id": event_id})

    return StructuredTool.from_function(
        coroutine=_delete_event,
        name="nango_gcal_delete_event",
        description="Delete a Google Calendar event by its ID.",
        args_schema=DeleteEventInput,
    )


def _make_search_events(client: NangoProxyClient) -> StructuredTool:

    async def _search_events(
        calendar_id: str = "primary",
        query: str = "",
        time_min: Optional[str] = None,
        time_max: Optional[str] = None,
        max_results: int = 10,
    ) -> str:
        params: dict[str, Any] = {
            "q": query,
            "maxResults": max_results,
            "singleEvents": True,
            "orderBy": "startTime",
        }
        if time_min:
            params["timeMin"] = time_min
        if time_max:
            params["timeMax"] = time_max
        result = await client.get(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}/events",
            params=params,
        )
        events = result.get("items", [])
        summary = []
        for e in events:
            start = e.get("start", {})
            end = e.get("end", {})
            summary.append({
                "id": e.get("id"),
                "summary": e.get("summary", "(no title)"),
                "start": start.get("dateTime") or start.get("date"),
                "end": end.get("dateTime") or end.get("date"),
                "location": e.get("location"),
            })
        return json.dumps(summary, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_events,
        name="nango_gcal_search_events",
        description="Search Google Calendar events by free-text query, optionally within a date range.",
        args_schema=SearchEventsInput,
    )


def _make_get_timezone(client: NangoProxyClient) -> StructuredTool:

    async def _get_timezone(calendar_id: str = "primary") -> str:
        result = await client.get(
            f"{_CALENDAR_BASE}/calendars/{calendar_id}",
        )
        return json.dumps({
            "calendar_id": calendar_id,
            "timeZone": result.get("timeZone"),
            "summary": result.get("summary"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_timezone,
        name="nango_gcal_get_timezone",
        description=(
            "Get the IANA timezone configured for a Google Calendar "
            "(e.g. 'Europe/Athens'). Defaults to the primary calendar."
        ),
        args_schema=GetTimezoneInput,
    )


def _make_get_current_datetime(client: NangoProxyClient) -> StructuredTool:

    async def _get_current_datetime() -> str:
        cal_tz = None
        try:
            result = await client.get(f"{_CALENDAR_BASE}/calendars/primary")
            cal_tz = result.get("timeZone")
        except Exception:
            logger.debug("Could not fetch calendar timezone for current_datetime")

        now = datetime.now(timezone.utc)
        return json.dumps({
            "utc": now.isoformat(),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "timezone": "UTC",
            "calendar_timezone": cal_tz,
        })

    return StructuredTool.from_function(
        coroutine=_get_current_datetime,
        name="nango_gcal_get_current_datetime",
        description=(
            "Get the current date and time in UTC along with the user's "
            "calendar timezone. Use this before creating or searching events."
        ),
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_google_calendar_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Google Calendar tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_calendars(client),
        _make_list_events(client),
        _make_get_event(client),
        _make_create_event(client),
        _make_update_event(client),
        _make_delete_event(client),
        _make_search_events(client),
        _make_get_timezone(client),
        _make_get_current_datetime(client),
    ]
