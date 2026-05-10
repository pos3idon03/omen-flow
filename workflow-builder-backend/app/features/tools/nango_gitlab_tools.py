"""GitLab tools backed by Nango proxy.

Each tool wraps a GitLab REST API v4 endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional
from urllib.parse import quote

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "gitlab"
GITLAB_BASE = "/api/v4"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListProjectsInput(BaseModel):
    per_page: int = Field(default=20, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")
    order_by: str = Field(default="last_activity_at", description="Order by: id, name, path, created_at, updated_at, last_activity_at")
    sort: str = Field(default="desc", description="Sort direction: asc or desc")


class GetProjectInput(BaseModel):
    project_id: str = Field(..., description="Project ID (numeric) or URL-encoded path (e.g. 'group%2Fproject')")


class SearchCodeInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    search: str = Field(..., description="Search query string")
    ref: Optional[str] = Field(default=None, description="Branch or tag name to search in (defaults to default branch)")


class ListIssuesInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    state: str = Field(default="opened", description="Filter by state: opened, closed, all")
    per_page: int = Field(default=20, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


class CreateIssueInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    title: str = Field(..., description="Issue title")
    description: Optional[str] = Field(default=None, description="Issue description (Markdown)")
    labels: Optional[str] = Field(default=None, description="Comma-separated label names")
    assignee_ids: Optional[list[int]] = Field(default=None, description="List of user IDs to assign")
    milestone_id: Optional[int] = Field(default=None, description="Milestone ID to associate")


class GetIssueInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    issue_iid: int = Field(..., description="Internal issue ID (the number shown in the UI)")


class ListMergeRequestsInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    state: str = Field(default="opened", description="Filter by state: opened, closed, merged, all")
    per_page: int = Field(default=20, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")


class GetMergeRequestInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    merge_request_iid: int = Field(..., description="Internal merge request ID")


class CreateMRNoteInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    merge_request_iid: int = Field(..., description="Internal merge request ID")
    body: str = Field(..., description="Note body (Markdown)")


class ListBranchesInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    per_page: int = Field(default=20, description="Results per page (max 100)")
    page: int = Field(default=1, description="Page number")
    search: Optional[str] = Field(default=None, description="Filter branches by name substring")


class GetFileInput(BaseModel):
    project_id: str = Field(..., description="Project ID or URL-encoded path")
    file_path: str = Field(..., description="URL-encoded full path to the file (e.g. 'src%2Fmain.py')")
    ref: str = Field(default="main", description="Branch, tag, or commit SHA")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _project_path(project_id: str) -> str:
    return f"{GITLAB_BASE}/projects/{quote(str(project_id), safe='')}"


def _summarize_project(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "path_with_namespace": p.get("path_with_namespace"),
        "description": (p.get("description") or "")[:500],
        "web_url": p.get("web_url"),
        "default_branch": p.get("default_branch"),
        "visibility": p.get("visibility"),
        "star_count": p.get("star_count"),
        "last_activity_at": p.get("last_activity_at"),
    }


def _summarize_issue(i: dict[str, Any]) -> dict[str, Any]:
    return {
        "iid": i.get("iid"),
        "title": i.get("title"),
        "state": i.get("state"),
        "web_url": i.get("web_url"),
        "author": (i.get("author") or {}).get("username"),
        "assignees": [a.get("username") for a in (i.get("assignees") or [])],
        "labels": i.get("labels", []),
        "created_at": i.get("created_at"),
        "updated_at": i.get("updated_at"),
        "description": (i.get("description") or "")[:2000],
    }


def _summarize_mr(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "iid": m.get("iid"),
        "title": m.get("title"),
        "state": m.get("state"),
        "web_url": m.get("web_url"),
        "author": (m.get("author") or {}).get("username"),
        "source_branch": m.get("source_branch"),
        "target_branch": m.get("target_branch"),
        "merge_status": m.get("merge_status"),
        "created_at": m.get("created_at"),
        "updated_at": m.get("updated_at"),
        "description": (m.get("description") or "")[:2000],
    }


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_list_projects(client: NangoProxyClient) -> StructuredTool:

    async def _list_projects(
        per_page: int = 20,
        page: int = 1,
        order_by: str = "last_activity_at",
        sort: str = "desc",
    ) -> str:
        result = await client.get(
            f"{GITLAB_BASE}/projects",
            params={
                "membership": True,
                "per_page": per_page,
                "page": page,
                "order_by": order_by,
                "sort": sort,
            },
        )
        projects = result if isinstance(result, list) else []
        return json.dumps([_summarize_project(p) for p in projects], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_projects,
        name="nango_gitlab_list_projects",
        description="List GitLab projects the authenticated user is a member of.",
        args_schema=ListProjectsInput,
    )


def _make_get_project(client: NangoProxyClient) -> StructuredTool:

    async def _get_project(project_id: str = "") -> str:
        result = await client.get(
            f"{_project_path(project_id)}",
        )
        return json.dumps(_summarize_project(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_project,
        name="nango_gitlab_get_project",
        description="Get details of a specific GitLab project by ID or path.",
        args_schema=GetProjectInput,
    )


def _make_search_code(client: NangoProxyClient) -> StructuredTool:

    async def _search_code(
        project_id: str = "",
        search: str = "",
        ref: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "scope": "blobs",
            "search": search,
        }
        if ref:
            params["ref"] = ref
        result = await client.get(
            f"{_project_path(project_id)}/search",
            params=params,
        )
        items = result if isinstance(result, list) else []
        summaries = [
            {
                "basename": it.get("basename"),
                "filename": it.get("filename"),
                "ref": it.get("ref"),
                "data": (it.get("data") or "")[:1000],
            }
            for it in items
        ]
        return json.dumps({"total_count": len(summaries), "items": summaries}, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_code,
        name="nango_gitlab_search_code",
        description="Search code within a GitLab project repository.",
        args_schema=SearchCodeInput,
    )


def _make_list_issues(client: NangoProxyClient) -> StructuredTool:

    async def _list_issues(
        project_id: str = "",
        state: str = "opened",
        per_page: int = 20,
        page: int = 1,
    ) -> str:
        result = await client.get(
            f"{_project_path(project_id)}/issues",
            params={"state": state, "per_page": per_page, "page": page},
        )
        issues = result if isinstance(result, list) else []
        return json.dumps([_summarize_issue(i) for i in issues], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_issues,
        name="nango_gitlab_list_issues",
        description="List issues in a GitLab project, filtered by state.",
        args_schema=ListIssuesInput,
    )


def _make_create_issue(client: NangoProxyClient) -> StructuredTool:

    async def _create_issue(
        project_id: str = "",
        title: str = "",
        description: Optional[str] = None,
        labels: Optional[str] = None,
        assignee_ids: Optional[list[int]] = None,
        milestone_id: Optional[int] = None,
    ) -> str:
        payload: dict[str, Any] = {"title": title}
        if description:
            payload["description"] = description
        if labels:
            payload["labels"] = labels
        if assignee_ids:
            payload["assignee_ids"] = assignee_ids
        if milestone_id:
            payload["milestone_id"] = milestone_id

        result = await client.post(
            f"{_project_path(project_id)}/issues",
            json_body=payload,
        )
        return json.dumps(_summarize_issue(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_create_issue,
        name="nango_gitlab_create_issue",
        description="Create a new issue in a GitLab project.",
        args_schema=CreateIssueInput,
    )


def _make_get_issue(client: NangoProxyClient) -> StructuredTool:

    async def _get_issue(
        project_id: str = "",
        issue_iid: int = 0,
    ) -> str:
        result = await client.get(
            f"{_project_path(project_id)}/issues/{issue_iid}",
        )
        return json.dumps(_summarize_issue(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_issue,
        name="nango_gitlab_get_issue",
        description="Get details of a specific GitLab issue by its internal ID (iid).",
        args_schema=GetIssueInput,
    )


def _make_list_merge_requests(client: NangoProxyClient) -> StructuredTool:

    async def _list_merge_requests(
        project_id: str = "",
        state: str = "opened",
        per_page: int = 20,
        page: int = 1,
    ) -> str:
        result = await client.get(
            f"{_project_path(project_id)}/merge_requests",
            params={"state": state, "per_page": per_page, "page": page},
        )
        mrs = result if isinstance(result, list) else []
        return json.dumps([_summarize_mr(m) for m in mrs], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_merge_requests,
        name="nango_gitlab_list_merge_requests",
        description="List merge requests in a GitLab project, filtered by state.",
        args_schema=ListMergeRequestsInput,
    )


def _make_get_merge_request(client: NangoProxyClient) -> StructuredTool:

    async def _get_merge_request(
        project_id: str = "",
        merge_request_iid: int = 0,
    ) -> str:
        result = await client.get(
            f"{_project_path(project_id)}/merge_requests/{merge_request_iid}",
        )
        return json.dumps(_summarize_mr(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_merge_request,
        name="nango_gitlab_get_merge_request",
        description="Get details of a specific merge request by its internal ID.",
        args_schema=GetMergeRequestInput,
    )


def _make_create_mr_note(client: NangoProxyClient) -> StructuredTool:

    async def _create_mr_note(
        project_id: str = "",
        merge_request_iid: int = 0,
        body: str = "",
    ) -> str:
        result = await client.post(
            f"{_project_path(project_id)}/merge_requests/{merge_request_iid}/notes",
            json_body={"body": body},
        )
        return json.dumps({
            "id": result.get("id"),
            "author": (result.get("author") or {}).get("username"),
            "created_at": result.get("created_at"),
            "body": (result.get("body") or "")[:2000],
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_mr_note,
        name="nango_gitlab_create_mr_note",
        description="Add a comment (note) to a GitLab merge request.",
        args_schema=CreateMRNoteInput,
    )


def _make_list_branches(client: NangoProxyClient) -> StructuredTool:

    async def _list_branches(
        project_id: str = "",
        per_page: int = 20,
        page: int = 1,
        search: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"per_page": per_page, "page": page}
        if search:
            params["search"] = search
        result = await client.get(
            f"{_project_path(project_id)}/repository/branches",
            params=params,
        )
        branches = result if isinstance(result, list) else []
        return json.dumps([
            {
                "name": b.get("name"),
                "protected": b.get("protected"),
                "default": b.get("default"),
                "web_url": b.get("web_url"),
            }
            for b in branches
        ], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_branches,
        name="nango_gitlab_list_branches",
        description="List branches in a GitLab project repository.",
        args_schema=ListBranchesInput,
    )


def _make_get_file(client: NangoProxyClient) -> StructuredTool:

    async def _get_file(
        project_id: str = "",
        file_path: str = "",
        ref: str = "main",
    ) -> str:
        import base64

        encoded_path = quote(file_path, safe="")
        result = await client.get(
            f"{_project_path(project_id)}/repository/files/{encoded_path}",
            params={"ref": ref},
        )
        content = result.get("content", "")
        if result.get("encoding") == "base64" and content:
            try:
                content = base64.b64decode(content).decode("utf-8", errors="replace")
            except Exception:
                pass

        return json.dumps({
            "file_name": result.get("file_name"),
            "file_path": result.get("file_path"),
            "size": result.get("size"),
            "ref": result.get("ref"),
            "content": content[:10000],
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_file,
        name="nango_gitlab_get_file",
        description="Get contents of a file from a GitLab project repository.",
        args_schema=GetFileInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_gitlab_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed GitLab tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_list_projects(client),
        _make_get_project(client),
        _make_search_code(client),
        _make_list_issues(client),
        _make_create_issue(client),
        _make_get_issue(client),
        _make_list_merge_requests(client),
        _make_get_merge_request(client),
        _make_create_mr_note(client),
        _make_list_branches(client),
        _make_get_file(client),
    ]
