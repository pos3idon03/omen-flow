"""Request/Response DTOs of the connected apps. None holds an id of Composio."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AppAction(BaseModel):
    slug: str
    label: str
    kind: Literal["reads", "writes", "always_asks"] = Field(
        ..., description="'writes' asks a person first unless a builder turns that off for a step, 'always_asks' does always",
    )
    chosen: bool = Field(..., description="Whether agents may use it. For an app that is off: whether it would be proposed")


class AppOverview(BaseModel):
    toolkit: str
    name: str
    description: str
    enabled: bool
    connected_people: int
    actions: list[AppAction]


class AppsOverviewResponse(BaseModel):
    available: bool = Field(..., description="Whether this installation has a key of Composio")
    region: str = ""
    verifier_address: str = Field("", description="To be entered in Composio's settings, so that it checks who signed in")
    logs: Literal["", "kept", "not_kept"] = Field("", description="What an admin said about the logs at Composio. Empty: not yet")
    logs_by: str = ""
    logs_at: datetime | None = None
    checked: bool = Field(False, description="Whether an account was connected with that check, so that everybody can connect")
    apps: list[AppOverview] = []


class LogsRequest(BaseModel):
    logs: Literal["kept", "not_kept"]


class TurnOnRequest(BaseModel):
    actions: list[str] = Field(..., min_length=1, max_length=100)


class AppAccount(BaseModel):
    toolkit: str
    name: str
    description: str
    status: Literal["none", "active", "expired"]
    label: str = Field(..., description="Whose account it is, as the app says")
    actions: list[str]


class AppAccountsResponse(BaseModel):
    accounts: list[AppAccount] = []
    region: str = ""
    logs: Literal["", "kept", "not_kept"] = ""
    can_connect: bool = Field(False, description="False until an admin has connected the first account")


class ConnectResponse(BaseModel):
    authorization_url: str = Field(..., description="Where the browser signs in")


class FinishRequest(BaseModel):
    session_uri: str = Field("", max_length=4000, description="What Composio gave the callback page. Empty: it gave none")
    failed: bool = Field(False, description="Whether Composio said that the sign-in failed")


class FinishResponse(BaseModel):
    toolkit: str
    name: str
    label: str
