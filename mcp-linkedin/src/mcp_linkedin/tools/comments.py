"""LinkedIn comment tools: create, list, and delete comments."""

from __future__ import annotations

from ..client import linkedin_client
from ..server import mcp
from ..types import LinkedInComment


async def _get_actor_urn() -> str:
    profile = await linkedin_client.get("/v2/userinfo")
    return f"urn:li:person:{profile['sub']}"


@mcp.tool()
async def create_comment(post_urn: str, text: str) -> dict:
    """Create a comment on a LinkedIn post.

    Args:
        post_urn: The URN of the post to comment on.
        text: The comment text.
    """
    actor = await _get_actor_urn()
    body = {
        "actor": actor,
        "message": {"text": text},
    }
    result = await linkedin_client.post(
        f"/rest/socialActions/{post_urn}/comments",
        json_body=body,
    )
    return {"status": "created", "comment": result}


@mcp.tool()
async def get_comments(post_urn: str, count: int = 10) -> list[dict]:
    """Get comments on a LinkedIn post.

    Args:
        post_urn: The URN of the post.
        count: Maximum number of comments to return (default 10, max 100).
    """
    count = min(max(count, 1), 100)
    data = await linkedin_client.get(
        f"/rest/socialActions/{post_urn}/comments",
        params={"count": count},
    )
    comments = []
    for item in data.get("elements", []):
        comment = LinkedInComment(
            comment_urn=item.get("$URN", item.get("id", "")),
            author=item.get("actor", ""),
            text=item.get("message", {}).get("text", ""),
            created_at=item.get("created", {}).get("time", 0),
            raw=item,
        )
        comments.append(comment.model_dump())
    return comments


@mcp.tool()
async def delete_comment(comment_urn: str) -> dict:
    """Delete a comment by its URN.

    Args:
        comment_urn: The full URN of the comment.
    """
    await linkedin_client.delete(f"/rest/socialActions/{comment_urn}")
    return {"status": "deleted", "comment_urn": comment_urn}
