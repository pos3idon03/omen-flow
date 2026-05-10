"""LinkedIn post tools: create, list, and delete posts."""

from __future__ import annotations

from ..client import linkedin_client
from ..server import mcp
from ..types import LinkedInPost, PostVisibility


async def _get_author_urn() -> str:
    profile = await linkedin_client.get("/v2/userinfo")
    return f"urn:li:person:{profile['sub']}"


@mcp.tool()
async def create_text_post(
    text: str,
    visibility: str = "PUBLIC",
) -> dict:
    """Create a text-only LinkedIn post.

    Args:
        text: The post content text.
        visibility: Post visibility — PUBLIC or CONNECTIONS.
    """
    vis = PostVisibility(visibility)
    author = await _get_author_urn()

    body = {
        "author": author,
        "commentary": text,
        "visibility": vis.value,
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
    }
    result = await linkedin_client.post("/rest/posts", json_body=body)
    return {"status": "created", "post": result}


@mcp.tool()
async def create_article_post(
    text: str,
    article_url: str,
    title: str = "",
    description: str = "",
    visibility: str = "PUBLIC",
) -> dict:
    """Share a link/article on LinkedIn with commentary text.

    Args:
        text: Commentary text for the post.
        article_url: The URL of the article to share.
        title: Optional article title.
        description: Optional article description.
        visibility: Post visibility — PUBLIC or CONNECTIONS.
    """
    vis = PostVisibility(visibility)
    author = await _get_author_urn()

    content: dict = {"article": {"source": article_url}}
    if title:
        content["article"]["title"] = title
    if description:
        content["article"]["description"] = description

    body = {
        "author": author,
        "commentary": text,
        "visibility": vis.value,
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": content,
        "lifecycleState": "PUBLISHED",
    }
    result = await linkedin_client.post("/rest/posts", json_body=body)
    return {"status": "created", "post": result}


@mcp.tool()
async def get_my_posts(count: int = 10) -> list[dict]:
    """Get the authenticated user's recent LinkedIn posts.

    Args:
        count: Maximum number of posts to return (default 10, max 100).
    """
    author = await _get_author_urn()
    count = min(max(count, 1), 100)

    data = await linkedin_client.get(
        "/rest/posts",
        params={"author": author, "q": "author", "count": count},
    )

    posts = []
    for item in data.get("elements", []):
        post = LinkedInPost(
            post_urn=item.get("id", ""),
            author=item.get("author", ""),
            text=item.get("commentary", ""),
            created_at=item.get("createdAt", 0),
            visibility=item.get("visibility", ""),
            lifecycle_state=item.get("lifecycleState", ""),
            raw=item,
        )
        posts.append(post.model_dump())
    return posts


@mcp.tool()
async def delete_post(post_urn: str) -> dict:
    """Delete a LinkedIn post by its URN.

    Args:
        post_urn: The full URN of the post (e.g. urn:li:share:123456).
    """
    await linkedin_client.delete(f"/rest/posts/{post_urn}")
    return {"status": "deleted", "post_urn": post_urn}
