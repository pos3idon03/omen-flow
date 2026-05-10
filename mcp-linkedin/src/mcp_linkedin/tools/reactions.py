"""LinkedIn reaction tools: react to posts and list reactions."""

from __future__ import annotations

from ..client import linkedin_client
from ..server import mcp
from ..types import LinkedInReaction, ReactionType


async def _get_actor_urn() -> str:
    profile = await linkedin_client.get("/v2/userinfo")
    return f"urn:li:person:{profile['sub']}"


@mcp.tool()
async def react_to_post(post_urn: str, reaction_type: str = "LIKE") -> dict:
    """React to a LinkedIn post (like, celebrate, support, love, insightful, funny).

    Args:
        post_urn: The URN of the post to react to.
        reaction_type: The reaction type — LIKE, CELEBRATE, SUPPORT, LOVE, INSIGHTFUL, or FUNNY.
    """
    rtype = ReactionType(reaction_type)
    actor = await _get_actor_urn()

    body = {
        "root": post_urn,
        "reactionType": rtype.value,
        "actor": actor,
    }
    result = await linkedin_client.post(
        f"/rest/socialActions/{post_urn}/likes",
        json_body=body,
    )
    return {"status": "reacted", "reaction_type": rtype.value, "result": result}


@mcp.tool()
async def get_reactions(post_urn: str, count: int = 10) -> list[dict]:
    """Get reactions on a LinkedIn post.

    Args:
        post_urn: The URN of the post.
        count: Maximum number of reactions to return (default 10, max 100).
    """
    count = min(max(count, 1), 100)
    data = await linkedin_client.get(
        f"/rest/socialActions/{post_urn}/likes",
        params={"count": count},
    )
    reactions = []
    for item in data.get("elements", []):
        reaction = LinkedInReaction(
            actor=item.get("actor", ""),
            reaction_type=item.get("reactionType", "LIKE"),
            raw=item,
        )
        reactions.append(reaction.model_dump())
    return reactions
