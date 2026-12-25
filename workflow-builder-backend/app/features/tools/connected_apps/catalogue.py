"""The connected apps that an admin can turn on, and what agents may do in each.

What an action does is said here, not by Composio: ``reads`` needs no approval, everything else asks a person first,
and ``ALWAYS`` does so whatever a builder has chosen. ``definitions`` holds the description and the arguments of each
action, as ``scripts/refresh_connected_apps.py`` has read them. The version is fixed, so nothing changes by itself.
"""

import functools
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

Kind = Literal["reads", "writes", "always_asks"]
READS, WRITES, ALWAYS = "reads", "writes", "always_asks"

_DEFINITIONS = Path(__file__).parent / "definitions"
_IDS = uuid.UUID("6f0f2a3e-5d0b-4f0e-9d1c-2b1f7a4c9e10")


@dataclass(frozen=True)
class Action:
    slug: str  # at Composio
    label: str  # for people
    kind: Kind
    only: tuple[str, ...] = ()  # the arguments that agents get, when the app has too many

    @property
    def name(self) -> str:
        """What agents call it."""
        return self.slug.lower()


@dataclass(frozen=True)
class App:
    toolkit: str  # at Composio
    name: str
    description: str  # for agents and people
    version: str  # of its actions
    scopes: tuple[str, ...]  # what a person is asked to allow
    profile: str  # the action that says whose account it is
    profile_keys: tuple[str, ...]  # where its answer says so, the best first
    actions: tuple[Action, ...]

    @property
    def tool_id(self) -> str:
        """Always the same: workflows find the app again when it was turned off and on."""
        return str(uuid.uuid5(_IDS, self.toolkit))

    def action(self, slug: str) -> Action | None:
        return next((action for action in self.actions if action.slug == slug), None)


_GOOGLE = "https://www.googleapis.com/auth/"
_CONTACT = (
    "email", "firstname", "lastname", "phone", "company", "jobtitle", "website", "address", "city", "state", "zip",
    "country", "industry", "lifecyclestage", "hubspot_owner_id", "message", "custom_properties",
)
_DEAL = (
    "dealname", "amount", "dealstage", "pipeline", "closedate", "dealtype", "description", "hs_priority", "hs_next_step",
    "hubspot_owner_id", "deal_currency_code", "associations", "custom_properties",
)

# No action that sends a draft: who approves it would see its id, and neither the recipient nor the text.
_APPS = (
    App(
        toolkit="gmail", name="Gmail", description="Find, read, draft and send e-mail in the person's own Gmail.",
        version="20261216_01", scopes=(f"{_GOOGLE}gmail.modify", f"{_GOOGLE}userinfo.email"),
        profile="GMAIL_GET_PROFILE", profile_keys=("emailAddress",),
        actions=(
            Action("GMAIL_FETCH_EMAILS", "Find e-mails", READS),
            Action("GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", "Read an e-mail", READS),
            Action("GMAIL_FETCH_MESSAGE_BY_THREAD_ID", "Read a conversation", READS),
            Action("GMAIL_LIST_LABELS", "List labels", READS),
            Action("GMAIL_CREATE_EMAIL_DRAFT", "Write a draft", WRITES),
            Action("GMAIL_ADD_LABEL_TO_EMAIL", "Change the labels of an e-mail", WRITES),
            Action("GMAIL_SEND_EMAIL", "Send an e-mail", ALWAYS),
            Action("GMAIL_REPLY_TO_THREAD", "Reply to a conversation", ALWAYS),
        ),
    ),
    App(
        toolkit="googlecalendar", name="Google Calendar",
        description="Read the person's own Google Calendar, find free times and plan meetings.",
        version="20261221_00", scopes=(f"{_GOOGLE}calendar",),
        profile="GOOGLECALENDAR_GET_CURRENT_USER", profile_keys=("email", "account_id"),
        # Every change can send invitations to other people.
        actions=(
            Action("GOOGLECALENDAR_LIST_CALENDARS", "List calendars", READS),
            Action("GOOGLECALENDAR_FIND_EVENT", "Find events", READS),
            Action("GOOGLECALENDAR_EVENTS_GET", "Read an event", READS),
            Action("GOOGLECALENDAR_FIND_FREE_SLOTS", "Find free times", READS),
            Action("GOOGLECALENDAR_GET_CURRENT_DATE_TIME", "Read the date and time", READS),
            Action("GOOGLECALENDAR_CREATE_EVENT", "Create an event", ALWAYS, only=(
                "summary", "description", "location", "timezone", "start_datetime", "end_datetime", "start_date", "end_date",
                "event_duration_hour", "event_duration_minutes", "attendees", "recurrence", "reminders", "calendar_id",
                "send_updates", "create_meeting_room", "visibility", "transparency",
            )),
            Action("GOOGLECALENDAR_PATCH_EVENT", "Change an event", ALWAYS, only=(
                "calendar_id", "event_id", "summary", "description", "location", "timezone", "start_time", "end_time",
                "attendees", "recurrence", "reminders", "send_updates", "visibility", "transparency", "rsvp_response", "status",
            )),
            Action("GOOGLECALENDAR_DELETE_EVENT", "Delete an event", ALWAYS),
        ),
    ),
    App(
        toolkit="outlook", name="Outlook",
        description="Find, read, draft and send e-mail in the person's own Outlook, and use its calendar.",
        version="20261224_00", scopes=("offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send", "Calendars.ReadWrite"),
        profile="OUTLOOK_GET_PROFILE", profile_keys=("mail", "userPrincipalName", "displayName"),
        actions=(
            Action("OUTLOOK_QUERY_EMAILS", "List e-mails", READS),
            Action("OUTLOOK_SEARCH_MESSAGES", "Search e-mails", READS),
            Action("OUTLOOK_GET_MESSAGE", "Read an e-mail", READS),
            Action("OUTLOOK_GET_CALENDAR_VIEW", "List events", READS),
            Action("OUTLOOK_GET_EVENT", "Read an event", READS),
            Action("OUTLOOK_CREATE_DRAFT", "Write a draft", WRITES),
            Action("OUTLOOK_CREATE_DRAFT_REPLY", "Write a draft of a reply", WRITES),
            Action("OUTLOOK_SEND_EMAIL", "Send an e-mail", ALWAYS),
            Action("OUTLOOK_REPLY_EMAIL", "Reply to an e-mail", ALWAYS),
            Action("OUTLOOK_CALENDAR_CREATE_EVENT", "Create an event", ALWAYS),
            Action("OUTLOOK_UPDATE_CALENDAR_EVENT", "Change an event", ALWAYS),
        ),
    ),
    App(
        toolkit="slack", name="Slack", description="Find and read messages in Slack, and send them as the person.",
        version="20261211_01", scopes=(
            "channels:read", "groups:read", "im:read", "mpim:read",
            "channels:history", "groups:history", "im:history", "mpim:history",
            "users:read", "users:read.email", "search:read", "chat:write",
        ),
        profile="SLACK_TEST_AUTH", profile_keys=("user", "team"),
        actions=(
            Action("SLACK_FIND_CHANNELS", "Find channels", READS),
            Action("SLACK_FIND_USERS", "Find people", READS),
            Action("SLACK_FETCH_CONVERSATION_HISTORY", "Read a channel", READS),
            Action("SLACK_FETCH_MESSAGE_THREAD_FROM_A_CONVERSATION", "Read a thread", READS),
            Action("SLACK_SEARCH_MESSAGES", "Search messages", READS),
            Action("SLACK_SEND_MESSAGE", "Send a message", ALWAYS),
        ),
    ),
    App(
        toolkit="hubspot", name="HubSpot", description="Find and change contacts, companies and deals in HubSpot.",
        version="20261211_00", scopes=(
            "oauth", *(f"crm.objects.{what}.{how}" for what in ("contacts", "companies", "deals") for how in ("read", "write")),
            "crm.objects.owners.read", "crm.pipelines.read",
        ),
        profile="HUBSPOT_GET_ACCOUNT_INFO", profile_keys=("portalId",),
        actions=(
            Action("HUBSPOT_SEARCH_CONTACTS_BY_CRITERIA", "Find contacts", READS),
            Action("HUBSPOT_SEARCH_COMPANIES", "Find companies", READS),
            Action("HUBSPOT_SEARCH_DEALS", "Find deals", READS),
            Action("HUBSPOT_READ_CONTACT", "Read a contact", READS),
            Action("HUBSPOT_GET_COMPANY", "Read a company", READS),
            Action("HUBSPOT_GET_DEAL", "Read a deal", READS),
            Action("HUBSPOT_RETRIEVE_OWNERS", "List owners", READS),
            Action("HUBSPOT_RETRIEVE_ALL_PIPELINES_FOR_SPECIFIED_OBJECT_TYPE", "List pipelines", READS),
            Action("HUBSPOT_CREATE_CONTACT", "Create a contact", WRITES, only=_CONTACT),
            Action("HUBSPOT_UPDATE_CONTACT", "Change a contact", WRITES),
            Action("HUBSPOT_CREATE_COMPANY", "Create a company", WRITES),
            Action("HUBSPOT_UPDATE_COMPANY", "Change a company", WRITES),
            Action("HUBSPOT_CREATE_DEAL", "Create a deal", WRITES, only=_DEAL),
            Action("HUBSPOT_UPDATE_DEAL", "Change a deal", WRITES),
            Action("HUBSPOT_CREATE_NOTE", "Add a note", WRITES),
            Action("HUBSPOT_CREATE_TASK", "Add a task", WRITES),
        ),
    ),
)
APPS = {app.toolkit: app for app in _APPS}
_BY_TOOL_ID = {app.tool_id: app for app in _APPS}
ACTION_NAMES = frozenset(action.name for app in _APPS for action in app.actions)


def app_of(tool_id: str) -> App | None:
    """The app whose tool this is. None for every other tool."""
    return _BY_TOOL_ID.get(tool_id)


@functools.cache
def definitions(toolkit: str) -> dict[str, dict[str, Any]]:
    """``description`` and ``input_schema`` of each action of the app, by slug."""
    return json.loads((_DEFINITIONS / f"{toolkit}.json").read_text(encoding="utf-8"))
