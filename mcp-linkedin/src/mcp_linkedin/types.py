from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TokenData(BaseModel):
    access_token: str
    expires_in: int
    refresh_token: str = ""
    refresh_token_expires_in: int = 0
    scope: str = ""
    token_type: str = "Bearer"
    obtained_at: float = 0.0


class LinkedInProfile(BaseModel):
    sub: str = ""
    name: str = ""
    given_name: str = ""
    family_name: str = ""
    picture: str = ""
    email: str = ""
    email_verified: bool = False
    locale: str = ""


class PostVisibility(str, Enum):
    PUBLIC = "PUBLIC"
    CONNECTIONS = "CONNECTIONS"


class ReactionType(str, Enum):
    LIKE = "LIKE"
    CELEBRATE = "CELEBRATE"
    SUPPORT = "SUPPORT"
    LOVE = "LOVE"
    INSIGHTFUL = "INSIGHTFUL"
    FUNNY = "FUNNY"


class LinkedInPost(BaseModel):
    post_urn: str = ""
    author: str = ""
    text: str = ""
    created_at: int = 0
    visibility: str = ""
    lifecycle_state: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class LinkedInComment(BaseModel):
    comment_urn: str = ""
    author: str = ""
    text: str = ""
    created_at: int = 0
    raw: dict[str, Any] = Field(default_factory=dict)


class LinkedInReaction(BaseModel):
    actor: str = ""
    reaction_type: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class LinkedInOrganization(BaseModel):
    org_urn: str = ""
    name: str = ""
    vanity_name: str = ""
    description: str = ""
    website: str = ""
    logo_url: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)
