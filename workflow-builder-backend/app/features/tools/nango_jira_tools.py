"""Jira tools backed by Nango proxy.

Each tool wraps a Jira Cloud REST API v3 endpoint, routing the call through
the Nango proxy so that OAuth token management is handled entirely by Nango.

Nango automatically resolves ``{connectionConfig.cloudId}`` in the URL path
to the actual Jira Cloud ID stored in the connection configuration.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "jira"
JIRA_BASE = "/ex/jira/{connectionConfig.cloudId}/rest/api/3"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class SearchIssuesInput(BaseModel):
    jql: str = Field(..., description="JQL query string (e.g. 'project = TEST AND assignee = currentUser()')")
    max_results: int = Field(default=20, description="Maximum number of results (max 100)")
    start_at: int = Field(default=0, description="Index of the first result to return")
    fields: Optional[str] = Field(
        default=None,
        description="Comma-separated list of fields to return (e.g. 'summary,status,assignee'). Returns all navigable fields by default.",
    )


class ListProjectsInput(BaseModel):
    max_results: int = Field(default=50, description="Maximum number of projects (max 50)")
    start_at: int = Field(default=0, description="Index of the first project to return")


class GetProjectInput(BaseModel):
    project_key: str = Field(..., description="Project key or numeric ID (e.g. 'PROJ')")


class CreateIssueInput(BaseModel):
    project_key: str = Field(..., description="Project key (e.g. 'PROJ')")
    summary: str = Field(..., description="Issue summary / title")
    issue_type: str = Field(default="Task", description="Issue type name (e.g. 'Task', 'Bug', 'Story')")
    description: Optional[str] = Field(default=None, description="Plain-text description of the issue")
    assignee_account_id: Optional[str] = Field(default=None, description="Atlassian account ID of the assignee")
    priority: Optional[str] = Field(default=None, description="Priority name (e.g. 'High', 'Medium', 'Low')")
    labels: Optional[list[str]] = Field(default=None, description="Labels to apply")


class GetIssueInput(BaseModel):
    issue_key: str = Field(..., description="Issue key or ID (e.g. 'PROJ-123')")
    fields: Optional[str] = Field(
        default=None,
        description="Comma-separated list of fields to return",
    )


class UpdateIssueInput(BaseModel):
    issue_key: str = Field(..., description="Issue key or ID (e.g. 'PROJ-123')")
    summary: Optional[str] = Field(default=None, description="New summary")
    description: Optional[str] = Field(default=None, description="New plain-text description")
    assignee_account_id: Optional[str] = Field(default=None, description="New assignee's Atlassian account ID")
    priority: Optional[str] = Field(default=None, description="New priority name")
    labels: Optional[list[str]] = Field(default=None, description="New labels (replaces existing)")


class AddCommentInput(BaseModel):
    issue_key: str = Field(..., description="Issue key or ID (e.g. 'PROJ-123')")
    body: str = Field(..., description="Comment body text")


class ListTransitionsInput(BaseModel):
    issue_key: str = Field(..., description="Issue key or ID (e.g. 'PROJ-123')")


class TransitionIssueInput(BaseModel):
    issue_key: str = Field(..., description="Issue key or ID (e.g. 'PROJ-123')")
    transition_id: str = Field(..., description="Transition ID (use nango_jira_list_transitions to discover available IDs)")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _summarize_issue(i: dict[str, Any]) -> dict[str, Any]:
    fields = i.get("fields", {})
    return {
        "key": i.get("key"),
        "summary": fields.get("summary"),
        "status": (fields.get("status") or {}).get("name"),
        "issue_type": (fields.get("issuetype") or {}).get("name"),
        "priority": (fields.get("priority") or {}).get("name"),
        "assignee": (fields.get("assignee") or {}).get("displayName"),
        "reporter": (fields.get("reporter") or {}).get("displayName"),
        "labels": fields.get("labels", []),
        "created": fields.get("created"),
        "updated": fields.get("updated"),
        "description": _extract_text(fields.get("description"))[:2000] if fields.get("description") else None,
    }


def _summarize_project(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": p.get("key"),
        "name": p.get("name"),
        "id": p.get("id"),
        "project_type": p.get("projectTypeKey"),
        "style": p.get("style"),
    }


def _extract_text(adf: Any) -> str:
    """Extract plain text from an Atlassian Document Format (ADF) node."""
    if adf is None:
        return ""
    if isinstance(adf, str):
        return adf
    if isinstance(adf, dict):
        if adf.get("type") == "text":
            return adf.get("text", "")
        parts: list[str] = []
        for child in adf.get("content", []):
            parts.append(_extract_text(child))
        return "\n".join(p for p in parts if p)
    return ""


def _build_adf_description(text: str) -> dict[str, Any]:
    """Build a minimal Atlassian Document Format body from plain text."""
    paragraphs = text.split("\n") if text else [""]
    content = [
        {
            "type": "paragraph",
            "content": [{"type": "text", "text": para}] if para else [],
        }
        for para in paragraphs
    ]
    return {"type": "doc", "version": 1, "content": content}


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_search_issues(client: NangoProxyClient) -> StructuredTool:

    async def _search_issues(
        jql: str = "",
        max_results: int = 20,
        start_at: int = 0,
        fields: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "jql": jql,
            "maxResults": max_results,
            "startAt": start_at,
        }
        if fields:
            params["fields"] = fields
        result = await client.get(f"{JIRA_BASE}/search", params=params)
        issues = result.get("issues", [])
        return json.dumps(
            {
                "total": result.get("total", 0),
                "startAt": result.get("startAt", 0),
                "maxResults": result.get("maxResults", 0),
                "issues": [_summarize_issue(i) for i in issues],
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search_issues,
        name="nango_jira_search_issues",
        description="Search Jira issues using JQL (Jira Query Language). Returns matching issues with key fields.",
        args_schema=SearchIssuesInput,
    )


def _make_list_projects(client: NangoProxyClient) -> StructuredTool:

    async def _list_projects(
        max_results: int = 50,
        start_at: int = 0,
    ) -> str:
        result = await client.get(
            f"{JIRA_BASE}/project/search",
            params={"maxResults": max_results, "startAt": start_at},
        )
        projects = result.get("values", []) if isinstance(result, dict) else result
        return json.dumps([_summarize_project(p) for p in projects], indent=2)

    return StructuredTool.from_function(
        coroutine=_list_projects,
        name="nango_jira_list_projects",
        description="List all accessible Jira projects.",
        args_schema=ListProjectsInput,
    )


def _make_get_project(client: NangoProxyClient) -> StructuredTool:

    async def _get_project(project_key: str = "") -> str:
        result = await client.get(f"{JIRA_BASE}/project/{project_key}")
        return json.dumps(_summarize_project(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_project,
        name="nango_jira_get_project",
        description="Get details of a specific Jira project by key or ID.",
        args_schema=GetProjectInput,
    )


def _make_create_issue(client: NangoProxyClient) -> StructuredTool:

    async def _create_issue(
        project_key: str = "",
        summary: str = "",
        issue_type: str = "Task",
        description: Optional[str] = None,
        assignee_account_id: Optional[str] = None,
        priority: Optional[str] = None,
        labels: Optional[list[str]] = None,
    ) -> str:
        fields: dict[str, Any] = {
            "project": {"key": project_key},
            "summary": summary,
            "issuetype": {"name": issue_type},
        }
        if description:
            fields["description"] = _build_adf_description(description)
        if assignee_account_id:
            fields["assignee"] = {"accountId": assignee_account_id}
        if priority:
            fields["priority"] = {"name": priority}
        if labels:
            fields["labels"] = labels

        result = await client.post(
            f"{JIRA_BASE}/issue",
            json_body={"fields": fields},
        )
        return json.dumps(
            {
                "id": result.get("id"),
                "key": result.get("key"),
                "self": result.get("self"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_create_issue,
        name="nango_jira_create_issue",
        description=(
            "Create a new Jira issue. Requires project_key, summary, and issue_type. "
            "Optionally set description, assignee, priority, and labels."
        ),
        args_schema=CreateIssueInput,
    )


def _make_get_issue(client: NangoProxyClient) -> StructuredTool:

    async def _get_issue(
        issue_key: str = "",
        fields: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] | None = None
        if fields:
            params = {"fields": fields}
        result = await client.get(
            f"{JIRA_BASE}/issue/{issue_key}",
            params=params,
        )
        return json.dumps(_summarize_issue(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_issue,
        name="nango_jira_get_issue",
        description="Get details of a specific Jira issue by key or ID (e.g. 'PROJ-123').",
        args_schema=GetIssueInput,
    )


def _make_update_issue(client: NangoProxyClient) -> StructuredTool:

    async def _update_issue(
        issue_key: str = "",
        summary: Optional[str] = None,
        description: Optional[str] = None,
        assignee_account_id: Optional[str] = None,
        priority: Optional[str] = None,
        labels: Optional[list[str]] = None,
    ) -> str:
        fields: dict[str, Any] = {}
        if summary is not None:
            fields["summary"] = summary
        if description is not None:
            fields["description"] = _build_adf_description(description)
        if assignee_account_id is not None:
            fields["assignee"] = {"accountId": assignee_account_id}
        if priority is not None:
            fields["priority"] = {"name": priority}
        if labels is not None:
            fields["labels"] = labels

        if not fields:
            return json.dumps({"error": "No fields provided to update"})

        await client.put(
            f"{JIRA_BASE}/issue/{issue_key}",
            json_body={"fields": fields},
        )
        return json.dumps({"key": issue_key, "updated": True}, indent=2)

    return StructuredTool.from_function(
        coroutine=_update_issue,
        name="nango_jira_update_issue",
        description="Update fields on an existing Jira issue (summary, description, assignee, priority, labels).",
        args_schema=UpdateIssueInput,
    )


def _make_add_comment(client: NangoProxyClient) -> StructuredTool:

    async def _add_comment(
        issue_key: str = "",
        body: str = "",
    ) -> str:
        payload = {"body": _build_adf_description(body)}
        result = await client.post(
            f"{JIRA_BASE}/issue/{issue_key}/comment",
            json_body=payload,
        )
        return json.dumps(
            {
                "id": result.get("id"),
                "created": result.get("created"),
                "author": (result.get("author") or {}).get("displayName"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_add_comment,
        name="nango_jira_add_comment",
        description="Add a comment to a Jira issue.",
        args_schema=AddCommentInput,
    )


def _make_list_transitions(client: NangoProxyClient) -> StructuredTool:

    async def _list_transitions(issue_key: str = "") -> str:
        result = await client.get(
            f"{JIRA_BASE}/issue/{issue_key}/transitions",
        )
        transitions = result.get("transitions", [])
        return json.dumps(
            [
                {
                    "id": t.get("id"),
                    "name": t.get("name"),
                    "to_status": (t.get("to") or {}).get("name"),
                }
                for t in transitions
            ],
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_transitions,
        name="nango_jira_list_transitions",
        description="List available status transitions for a Jira issue. Use this to discover transition IDs before changing issue status.",
        args_schema=ListTransitionsInput,
    )


def _make_transition_issue(client: NangoProxyClient) -> StructuredTool:

    async def _transition_issue(
        issue_key: str = "",
        transition_id: str = "",
    ) -> str:
        await client.post(
            f"{JIRA_BASE}/issue/{issue_key}/transitions",
            json_body={"transition": {"id": transition_id}},
        )
        return json.dumps(
            {"key": issue_key, "transition_id": transition_id, "transitioned": True},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_transition_issue,
        name="nango_jira_transition_issue",
        description=(
            "Transition a Jira issue to a new status. "
            "Use nango_jira_list_transitions first to get the available transition IDs."
        ),
        args_schema=TransitionIssueInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_jira_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Jira tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_search_issues(client),
        _make_list_projects(client),
        _make_get_project(client),
        _make_create_issue(client),
        _make_get_issue(client),
        _make_update_issue(client),
        _make_add_comment(client),
        _make_list_transitions(client),
        _make_transition_issue(client),
    ]
