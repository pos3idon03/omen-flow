"""LinkedIn profile tools."""

from __future__ import annotations

from ..client import linkedin_client
from ..server import mcp
from ..types import LinkedInProfile


@mcp.tool()
async def get_my_profile() -> dict:
    """Get the authenticated LinkedIn user's profile including name, email, and picture."""
    data = await linkedin_client.get("/v2/userinfo")
    profile = LinkedInProfile(
        sub=data.get("sub", ""),
        name=data.get("name", ""),
        given_name=data.get("given_name", ""),
        family_name=data.get("family_name", ""),
        picture=data.get("picture", ""),
        email=data.get("email", ""),
        email_verified=data.get("email_verified", False),
        locale=data.get("locale", ""),
    )
    return profile.model_dump()


@mcp.tool()
async def get_profile_by_id(person_id: str) -> dict:
    """Get a LinkedIn profile by person URN or ID.

    Note: Access to other members' profiles is restricted by LinkedIn API
    permissions. This typically requires partner-level access.
    """
    urn = person_id if person_id.startswith("urn:") else f"urn:li:person:{person_id}"
    data = await linkedin_client.get(f"/rest/people/{urn}")
    return data
