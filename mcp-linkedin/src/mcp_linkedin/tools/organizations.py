"""LinkedIn organization tools: read org details and post on behalf of a company page."""

from __future__ import annotations

from ..client import linkedin_client
from ..server import mcp
from ..types import LinkedInOrganization


@mcp.tool()
async def get_organization(org_id: str) -> dict:
    """Get organization/company page details by ID.

    Args:
        org_id: The numeric organization ID or full URN (e.g. urn:li:organization:12345).
    """
    oid = org_id.split(":")[-1] if ":" in org_id else org_id
    data = await linkedin_client.get(f"/rest/organizations/{oid}")

    org = LinkedInOrganization(
        org_urn=data.get("$URN", f"urn:li:organization:{oid}"),
        name=data.get("localizedName", ""),
        vanity_name=data.get("vanityName", ""),
        description=data.get("localizedDescription", ""),
        website=data.get("websiteUrl", ""),
        logo_url=data.get("logoV2", {}).get("original~", {}).get("elements", [{}])[0].get("identifiers", [{}])[0].get("identifier", ""),
        raw=data,
    )
    return org.model_dump()


@mcp.tool()
async def create_org_post(org_id: str, text: str, visibility: str = "PUBLIC") -> dict:
    """Post on behalf of a LinkedIn organization/company page.

    Args:
        org_id: The numeric organization ID or full URN.
        text: The post content text.
        visibility: Post visibility — PUBLIC or CONNECTIONS.
    """
    oid = org_id.split(":")[-1] if ":" in org_id else org_id
    author = f"urn:li:organization:{oid}"

    body = {
        "author": author,
        "commentary": text,
        "visibility": visibility,
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
    }
    result = await linkedin_client.post("/rest/posts", json_body=body)
    return {"status": "created", "org_id": oid, "post": result}
