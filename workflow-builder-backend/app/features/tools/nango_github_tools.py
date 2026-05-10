"""GitHub tools backed by Nango proxy.

Each tool wraps a GitHub REST API v3 endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "github"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListReposInput(BaseModel):
    per_page: int = Field(default=30, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")
    sort: str = Field(default="updated", description="Sort by: created, updated, pushed, full_name")


class GetRepoInput(BaseModel):
    owner: str = Field(..., description="Repository owner (user or org)")
    repo: str = Field(..., description="Repository name")


class SearchCodeInput(BaseModel):
    query: str = Field(..., description="GitHub code search query (e.g. 'addClass in:file language:js repo:owner/name')")
    per_page: int = Field(default=10, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


class ListIssuesInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    state: str = Field(default="open", description="Filter by state: open, closed, all")
    per_page: int = Field(default=10, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


class CreateIssueInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    title: str = Field(..., description="Issue title")
    body: Optional[str] = Field(default=None, description="Issue body (Markdown)")
    labels: Optional[list[str]] = Field(default=None, description="Labels to apply")
    assignees: Optional[list[str]] = Field(default=None, description="Usernames to assign")


class GetIssueInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    issue_number: int = Field(..., description="Issue number")


class ListPRsInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    state: str = Field(default="open", description="Filter by state: open, closed, all")
    per_page: int = Field(default=10, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


class GetPRInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    pull_number: int = Field(..., description="Pull request number")


class CreatePRCommentInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    issue_number: int = Field(..., description="PR or issue number")
    body: str = Field(..., description="Comment body (Markdown)")


class GetFileContentsInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    path: str = Field(..., description="File path within the repo")
    ref: Optional[str] = Field(default=None, description="Branch, tag, or commit SHA (defaults to default branch)")


class ListBranchesInput(BaseModel):
    owner: str = Field(..., description="Repository owner")
    repo: str = Field(..., description="Repository name")
    per_page: int = Field(default=30, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _summarize_repo(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "full_name": r.get("full_name"),
        "description": r.get("description"),
        "html_url": r.get("html_url"),
        "language": r.get("language"),
        "stargazers_count": r.get("stargazers_count"),
        "updated_at": r.get("updated_at"),
        "default_branch": r.get("default_branch"),
        "private": r.get("private"),
    }


def _summarize_issue(i: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": i.get("number"),
        "title": i.get("title"),
        "state": i.get("state"),
        "html_url": i.get("html_url"),
        "user": i.get("user", {}).get("login"),
        "labels": [l.get("name") for l in i.get("labels", [])],
        "created_at": i.get("created_at"),
        "updated_at": i.get("updated_at"),
        "body": (i.get("body") or "")[:2000],
    }


def _summarize_pr(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": p.get("number"),
        "title": p.get("title"),
        "state": p.get("state"),
        "html_url": p.get("html_url"),
        "user": p.get("user", {}).get("login"),
        "head": p.get("head", {}).get("ref"),
        "base": p.get("base", {}).get("ref"),
        "mergeable": p.get("mergeable"),
        "created_at": p.get("created_at"),
        "updated_at": p.get("updated_at"),
        "body": (p.get("body") or "")[:2000],
    }


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_list_repos(client: NangoProxyClient) -> StructuredTool:

    async def _list_repos(
        per_page: int = 30,
        page: int = 1,
        sort: str = "updated",
    ) -> str:
        result = await client.get(
            "/user/repos",
            params={"per_page": per_page, "page": page, "sort": sort},
        )
        repos = result if isinstance(result, list) else []
        return json.dumps([_summarize_repo(r) for r in repos], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_repos,
        name="nango_github_list_repos",
        description="List repositories accessible to the authenticated GitHub user.",
        args_schema=ListReposInput,
    )


def _make_get_repo(client: NangoProxyClient) -> StructuredTool:

    async def _get_repo(owner: str = "", repo: str = "") -> str:
        result = await client.get(f"/repos/{owner}/{repo}")
        return json.dumps(_summarize_repo(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_repo,
        name="nango_github_get_repo",
        description="Get details of a specific GitHub repository.",
        args_schema=GetRepoInput,
    )


def _make_search_code(client: NangoProxyClient) -> StructuredTool:

    async def _search_code(
        query: str = "",
        per_page: int = 10,
        page: int = 1,
    ) -> str:
        result = await client.get(
            "/search/code",
            params={"q": query, "per_page": per_page, "page": page},
        )
        items = result.get("items", [])
        summaries = [
            {
                "name": it.get("name"),
                "path": it.get("path"),
                "repository": it.get("repository", {}).get("full_name"),
                "html_url": it.get("html_url"),
            }
            for it in items
        ]
        return json.dumps({"total_count": result.get("total_count", 0), "items": summaries}, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_code,
        name="nango_github_search_code",
        description="Search code across GitHub repositories using GitHub search syntax.",
        args_schema=SearchCodeInput,
    )


def _make_list_issues(client: NangoProxyClient) -> StructuredTool:

    async def _list_issues(
        owner: str = "",
        repo: str = "",
        state: str = "open",
        per_page: int = 10,
        page: int = 1,
    ) -> str:
        result = await client.get(
            f"/repos/{owner}/{repo}/issues",
            params={"state": state, "per_page": per_page, "page": page},
        )
        issues = result if isinstance(result, list) else []
        return json.dumps([_summarize_issue(i) for i in issues], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_issues,
        name="nango_github_list_issues",
        description="List issues in a GitHub repository, filtered by state.",
        args_schema=ListIssuesInput,
    )


def _make_create_issue(client: NangoProxyClient) -> StructuredTool:

    async def _create_issue(
        owner: str = "",
        repo: str = "",
        title: str = "",
        body: Optional[str] = None,
        labels: Optional[list[str]] = None,
        assignees: Optional[list[str]] = None,
    ) -> str:
        payload: dict[str, Any] = {"title": title}
        if body:
            payload["body"] = body
        if labels:
            payload["labels"] = labels
        if assignees:
            payload["assignees"] = assignees

        result = await client.post(
            f"/repos/{owner}/{repo}/issues",
            json_body=payload,
        )
        return json.dumps(_summarize_issue(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_create_issue,
        name="nango_github_create_issue",
        description="Create a new issue in a GitHub repository.",
        args_schema=CreateIssueInput,
    )


def _make_get_issue(client: NangoProxyClient) -> StructuredTool:

    async def _get_issue(
        owner: str = "",
        repo: str = "",
        issue_number: int = 0,
    ) -> str:
        result = await client.get(
            f"/repos/{owner}/{repo}/issues/{issue_number}",
        )
        return json.dumps(_summarize_issue(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_issue,
        name="nango_github_get_issue",
        description="Get details of a specific issue by number.",
        args_schema=GetIssueInput,
    )


def _make_list_prs(client: NangoProxyClient) -> StructuredTool:

    async def _list_prs(
        owner: str = "",
        repo: str = "",
        state: str = "open",
        per_page: int = 10,
        page: int = 1,
    ) -> str:
        result = await client.get(
            f"/repos/{owner}/{repo}/pulls",
            params={"state": state, "per_page": per_page, "page": page},
        )
        prs = result if isinstance(result, list) else []
        return json.dumps([_summarize_pr(p) for p in prs], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_prs,
        name="nango_github_list_prs",
        description="List pull requests in a GitHub repository, filtered by state.",
        args_schema=ListPRsInput,
    )


def _make_get_pr(client: NangoProxyClient) -> StructuredTool:

    async def _get_pr(
        owner: str = "",
        repo: str = "",
        pull_number: int = 0,
    ) -> str:
        result = await client.get(
            f"/repos/{owner}/{repo}/pulls/{pull_number}",
        )
        return json.dumps(_summarize_pr(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_pr,
        name="nango_github_get_pr",
        description="Get details of a specific pull request by number.",
        args_schema=GetPRInput,
    )


def _make_create_pr_comment(client: NangoProxyClient) -> StructuredTool:

    async def _create_pr_comment(
        owner: str = "",
        repo: str = "",
        issue_number: int = 0,
        body: str = "",
    ) -> str:
        result = await client.post(
            f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
            json_body={"body": body},
        )
        return json.dumps({
            "id": result.get("id"),
            "html_url": result.get("html_url"),
            "created_at": result.get("created_at"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_pr_comment,
        name="nango_github_create_comment",
        description="Add a comment to a GitHub issue or pull request.",
        args_schema=CreatePRCommentInput,
    )


def _make_get_file_contents(client: NangoProxyClient) -> StructuredTool:

    async def _get_file_contents(
        owner: str = "",
        repo: str = "",
        path: str = "",
        ref: Optional[str] = None,
    ) -> str:
        import base64

        params: dict[str, Any] = {}
        if ref:
            params["ref"] = ref
        result = await client.get(
            f"/repos/{owner}/{repo}/contents/{path}",
            params=params or None,
        )
        if isinstance(result, list):
            entries = [{"name": e.get("name"), "type": e.get("type"), "path": e.get("path")} for e in result]
            return json.dumps(entries, indent=2)

        content = result.get("content", "")
        if result.get("encoding") == "base64" and content:
            try:
                content = base64.b64decode(content).decode("utf-8", errors="replace")
            except Exception:
                pass
        return json.dumps({
            "name": result.get("name"),
            "path": result.get("path"),
            "size": result.get("size"),
            "content": content[:10000],
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_file_contents,
        name="nango_github_get_file_contents",
        description="Get contents of a file or directory in a GitHub repository.",
        args_schema=GetFileContentsInput,
    )


def _make_list_branches(client: NangoProxyClient) -> StructuredTool:

    async def _list_branches(
        owner: str = "",
        repo: str = "",
        per_page: int = 30,
        page: int = 1,
    ) -> str:
        result = await client.get(
            f"/repos/{owner}/{repo}/branches",
            params={"per_page": per_page, "page": page},
        )
        branches = result if isinstance(result, list) else []
        return json.dumps([
            {"name": b.get("name"), "protected": b.get("protected")}
            for b in branches
        ], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_branches,
        name="nango_github_list_branches",
        description="List branches in a GitHub repository.",
        args_schema=ListBranchesInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_github_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed GitHub tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_repos(client),
        _make_get_repo(client),
        _make_search_code(client),
        _make_list_issues(client),
        _make_create_issue(client),
        _make_get_issue(client),
        _make_list_prs(client),
        _make_get_pr(client),
        _make_create_pr_comment(client),
        _make_get_file_contents(client),
        _make_list_branches(client),
    ]


# ---------------------------------------------------------------------------
# Official GitHub MCP server
# ---------------------------------------------------------------------------

GITHUB_MCP_URL = "https://api.githubcopilot.com/mcp"


async def build_nango_github_mcp_tools(connection_id: str) -> list[Any]:
    """Discover and create all GitHub tools via GitHub's official MCP server.

    Uses the OAuth access token from the Nango connection to authenticate
    directly with GitHub's MCP endpoint.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    token_source = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    access_token = await token_source.get_access_token()

    client = MultiServerMCPClient({
        "github": {
            "url": GITHUB_MCP_URL,
            "transport": "streamable_http",
            "headers": {
                "Authorization": f"Bearer {access_token}",
            },
        },
    })
    tools = await client.get_tools()
    logger.info(
        "Loaded %d GitHub MCP tools via official server (connection=%s)",
        len(tools), connection_id,
    )
    return tools
