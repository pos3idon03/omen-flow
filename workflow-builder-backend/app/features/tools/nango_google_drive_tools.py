"""Google Drive tools backed by Nango proxy -- comprehensive Drive API v3.

Architecture:
  - Private action helpers (_action_*): thin async wrappers around single
    Drive API v3 endpoints.
  - Intent-based functions: higher-level operations that compose multiple
    action helpers into a single tool call.
  - Pydantic input schemas: validated inputs for every tool.
  - build_nango_google_drive_tools(): public builder that assembles all
    tools as LangChain StructuredTools.

Tool names are set *without* a ``gdrive_`` prefix because the caller
(``tool_manager._namespace_tool_list``) adds it automatically.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoAPIError, NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "google-drive"
_DRIVE_BASE = "drive/v3"
_FILES_FIELDS = (
    "id, name, mimeType, modifiedTime, createdTime, size, "
    "webViewLink, owners, parents, driveId, description, starred"
)
_PERMISSIONS_FIELDS = "id, type, role, emailAddress, displayName, domain"

_SHARED_DRIVE_PARAMS: dict[str, Any] = {
    "supportsAllDrives": True,
    "includeItemsFromAllDrives": True,
}

GOOGLE_DOCS_EXPORT_MAP: dict[str, str] = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
    "application/vnd.google-apps.drawing": "image/png",
}

MAX_CONTENT_LENGTH = 8000
_EXPORT_MAX_RETRIES = 2
_EXPORT_BACKOFF_BASE = 1.0
_MAX_RECURSIVE_DEPTH = 5
_BATCH_CONCURRENCY = 5


# ===================================================================
# Shared helpers
# ===================================================================

async def _fetch_content_with_retry(
    client: NangoProxyClient,
    path: str,
    params: dict[str, Any],
    *,
    file_id: str,
    max_retries: int = _EXPORT_MAX_RETRIES,
    timeout: float | None = None,
) -> str:
    """GET text content with retry on transient server errors (5xx)."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return await client.get_text(path, params=params, timeout=timeout)
        except NangoAPIError as exc:
            last_exc = exc
            if exc.status_code < 500 or attempt >= max_retries:
                raise
            wait = _EXPORT_BACKOFF_BASE * (2 ** attempt)
            logger.warning(
                "Retryable %d for file %s (attempt %d/%d), retrying in %.1fs",
                exc.status_code, file_id, attempt + 1, max_retries + 1, wait,
            )
            await asyncio.sleep(wait)
        except Exception:
            raise
    raise last_exc  # type: ignore[misc]


def _format_file_entry(f: dict[str, Any]) -> dict[str, Any]:
    """Extract a compact summary dict from a Drive file resource."""
    owners = [o.get("displayName", "Unknown") for o in f.get("owners", [])]
    entry: dict[str, Any] = {
        "id": f.get("id"),
        "name": f.get("name"),
        "mimeType": f.get("mimeType"),
        "modifiedTime": f.get("modifiedTime"),
        "size": f.get("size"),
        "webViewLink": f.get("webViewLink"),
        "owners": owners,
    }
    if f.get("driveId"):
        entry["driveId"] = f["driveId"]
    if f.get("parents"):
        entry["parents"] = f["parents"]
    if f.get("description"):
        entry["description"] = f["description"]
    return entry


def _format_permission(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        "type": p.get("type"),
        "role": p.get("role"),
        "emailAddress": p.get("emailAddress"),
        "displayName": p.get("displayName"),
        "domain": p.get("domain"),
    }


def _format_comment(c: dict[str, Any]) -> dict[str, Any]:
    author = c.get("author", {})
    return {
        "id": c.get("id"),
        "content": c.get("content"),
        "author": author.get("displayName"),
        "createdTime": c.get("createdTime"),
        "modifiedTime": c.get("modifiedTime"),
        "resolved": c.get("resolved", False),
        "replies": [
            {
                "id": r.get("id"),
                "content": r.get("content"),
                "author": r.get("author", {}).get("displayName"),
                "createdTime": r.get("createdTime"),
            }
            for r in c.get("replies", [])
        ],
    }


# ===================================================================
# Layer 1 -- Private action helpers (single API call each)
# ===================================================================

# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

async def _action_search_files(
    client: NangoProxyClient,
    query: str,
    max_results: int = 10,
) -> list[dict[str, Any]]:
    result = await client.get(
        f"{_DRIVE_BASE}/files",
        params={
            "q": query,
            "pageSize": min(max_results, 100),
            "fields": f"files({_FILES_FIELDS})",
            "orderBy": "modifiedTime desc",
            **_SHARED_DRIVE_PARAMS,
        },
    )
    return result.get("files", [])


async def _action_get_file_metadata(
    client: NangoProxyClient,
    file_id: str,
) -> dict[str, Any]:
    return await client.get(
        f"{_DRIVE_BASE}/files/{file_id}",
        params={
            "fields": _FILES_FIELDS,
            **_SHARED_DRIVE_PARAMS,
        },
    )


async def _action_read_file_content(
    client: NangoProxyClient,
    file_id: str,
    mime: str,
) -> str:
    if mime in GOOGLE_DOCS_EXPORT_MAP:
        export_mime = GOOGLE_DOCS_EXPORT_MAP[mime]
        try:
            return await _fetch_content_with_retry(
                client,
                f"{_DRIVE_BASE}/files/{file_id}/export",
                params={"mimeType": export_mime},
                file_id=file_id,
                timeout=60.0,
            )
        except Exception as exc:
            logger.warning("Export failed for %s (%s): %s", file_id, mime, exc)
            return f"[Export failed: {exc}]"
    try:
        return await _fetch_content_with_retry(
            client,
            f"{_DRIVE_BASE}/files/{file_id}",
            params={"alt": "media", **_SHARED_DRIVE_PARAMS},
            file_id=file_id,
            timeout=60.0,
        )
    except Exception as exc:
        logger.warning("Media download failed for %s: %s", file_id, exc)
        return f"[Download failed: {exc}]"


async def _action_export_file(
    client: NangoProxyClient,
    file_id: str,
    export_mime_type: str,
) -> str:
    return await _fetch_content_with_retry(
        client,
        f"{_DRIVE_BASE}/files/{file_id}/export",
        params={"mimeType": export_mime_type},
        file_id=file_id,
        timeout=60.0,
    )


async def _action_list_folder(
    client: NangoProxyClient,
    folder_id: str = "root",
    max_results: int = 100,
    query_extra: str = "",
) -> list[dict[str, Any]]:
    q = f"'{folder_id}' in parents and trashed=false"
    if query_extra:
        q += f" and {query_extra}"
    result = await client.get(
        f"{_DRIVE_BASE}/files",
        params={
            "q": q,
            "pageSize": min(max_results, 1000),
            "fields": f"files({_FILES_FIELDS})",
            "orderBy": "name",
            **_SHARED_DRIVE_PARAMS,
        },
    )
    return result.get("files", [])


async def _action_create_file(
    client: NangoProxyClient,
    name: str,
    mime_type: str = "application/vnd.google-apps.document",
    folder_id: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name, "mimeType": mime_type}
    if folder_id:
        body["parents"] = [folder_id]
    if description:
        body["description"] = description
    return await client.post(
        f"{_DRIVE_BASE}/files",
        json_body=body,
        params={
            "fields": "id, name, mimeType, webViewLink",
            **_SHARED_DRIVE_PARAMS,
        },
    )


async def _action_copy_file(
    client: NangoProxyClient,
    file_id: str,
    name: str | None = None,
    folder_id: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if name:
        body["name"] = name
    if folder_id:
        body["parents"] = [folder_id]
    return await client.post(
        f"{_DRIVE_BASE}/files/{file_id}/copy",
        json_body=body,
        params={
            "fields": "id, name, mimeType, webViewLink",
            **_SHARED_DRIVE_PARAMS,
        },
    )


async def _action_update_file(
    client: NangoProxyClient,
    file_id: str,
    name: str | None = None,
    description: str | None = None,
    move_to_folder_id: str | None = None,
    remove_from_folder_id: str | None = None,
    starred: bool | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if description is not None:
        body["description"] = description
    if starred is not None:
        body["starred"] = starred
    params: dict[str, Any] = {
        "fields": "id, name, mimeType, modifiedTime, webViewLink, parents",
        **_SHARED_DRIVE_PARAMS,
    }
    if move_to_folder_id:
        params["addParents"] = move_to_folder_id
    if remove_from_folder_id:
        params["removeParents"] = remove_from_folder_id
    return await client.patch(
        f"{_DRIVE_BASE}/files/{file_id}",
        json_body=body,
        params=params,
    )


async def _action_delete_file(
    client: NangoProxyClient,
    file_id: str,
    permanent: bool = False,
) -> None:
    if permanent:
        await client.delete(
            f"{_DRIVE_BASE}/files/{file_id}",
            params=_SHARED_DRIVE_PARAMS,
        )
    else:
        await client.patch(
            f"{_DRIVE_BASE}/files/{file_id}",
            json_body={"trashed": True},
            params=_SHARED_DRIVE_PARAMS,
        )


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

async def _action_create_permission(
    client: NangoProxyClient,
    file_id: str,
    role: str,
    perm_type: str,
    email_address: str | None = None,
    domain: str | None = None,
    send_notification: bool = False,
    message: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"role": role, "type": perm_type}
    if email_address:
        body["emailAddress"] = email_address
    if domain:
        body["domain"] = domain
    params: dict[str, Any] = {
        "fields": _PERMISSIONS_FIELDS,
        "sendNotificationEmail": str(send_notification).lower(),
        **_SHARED_DRIVE_PARAMS,
    }
    if message:
        params["emailMessage"] = message
    return await client.post(
        f"{_DRIVE_BASE}/files/{file_id}/permissions",
        json_body=body,
        params=params,
    )


async def _action_list_permissions(
    client: NangoProxyClient,
    file_id: str,
) -> list[dict[str, Any]]:
    result = await client.get(
        f"{_DRIVE_BASE}/files/{file_id}/permissions",
        params={
            "fields": f"permissions({_PERMISSIONS_FIELDS})",
            **_SHARED_DRIVE_PARAMS,
        },
    )
    return result.get("permissions", [])


async def _action_update_permission(
    client: NangoProxyClient,
    file_id: str,
    permission_id: str,
    role: str,
) -> dict[str, Any]:
    return await client.patch(
        f"{_DRIVE_BASE}/files/{file_id}/permissions/{permission_id}",
        json_body={"role": role},
        params={
            "fields": _PERMISSIONS_FIELDS,
            **_SHARED_DRIVE_PARAMS,
        },
    )


async def _action_delete_permission(
    client: NangoProxyClient,
    file_id: str,
    permission_id: str,
) -> None:
    await client.delete(
        f"{_DRIVE_BASE}/files/{file_id}/permissions/{permission_id}",
        params=_SHARED_DRIVE_PARAMS,
    )


# ---------------------------------------------------------------------------
# Comments / Replies
# ---------------------------------------------------------------------------

async def _action_list_comments(
    client: NangoProxyClient,
    file_id: str,
    max_results: int = 20,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    result = await client.get(
        f"{_DRIVE_BASE}/files/{file_id}/comments",
        params={
            "pageSize": min(max_results, 100),
            "fields": (
                "comments(id, content, author(displayName), "
                "createdTime, modifiedTime, resolved, "
                "replies(id, content, author(displayName), createdTime))"
            ),
            "includeDeleted": str(include_deleted).lower(),
        },
    )
    return result.get("comments", [])


async def _action_create_comment(
    client: NangoProxyClient,
    file_id: str,
    content: str,
) -> dict[str, Any]:
    return await client.post(
        f"{_DRIVE_BASE}/files/{file_id}/comments",
        json_body={"content": content},
        params={
            "fields": "id, content, author(displayName), createdTime",
        },
    )


async def _action_update_comment(
    client: NangoProxyClient,
    file_id: str,
    comment_id: str,
    content: str,
) -> dict[str, Any]:
    return await client.patch(
        f"{_DRIVE_BASE}/files/{file_id}/comments/{comment_id}",
        json_body={"content": content},
        params={
            "fields": "id, content, resolved, modifiedTime",
        },
    )


async def _action_create_reply(
    client: NangoProxyClient,
    file_id: str,
    comment_id: str,
    content: str,
    action: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"content": content}
    if action:
        body["action"] = action
    return await client.post(
        f"{_DRIVE_BASE}/files/{file_id}/comments/{comment_id}/replies",
        json_body=body,
        params={
            "fields": "id, content, author(displayName), createdTime, action",
        },
    )


# ---------------------------------------------------------------------------
# Revisions
# ---------------------------------------------------------------------------

async def _action_list_revisions(
    client: NangoProxyClient,
    file_id: str,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    result = await client.get(
        f"{_DRIVE_BASE}/files/{file_id}/revisions",
        params={
            "pageSize": min(max_results, 200),
            "fields": (
                "revisions(id, modifiedTime, lastModifyingUser(displayName), "
                "mimeType, size, keepForever, originalFilename)"
            ),
        },
    )
    return result.get("revisions", [])


async def _action_get_revision(
    client: NangoProxyClient,
    file_id: str,
    revision_id: str,
) -> dict[str, Any]:
    return await client.get(
        f"{_DRIVE_BASE}/files/{file_id}/revisions/{revision_id}",
        params={
            "fields": (
                "id, modifiedTime, lastModifyingUser(displayName), "
                "mimeType, size, keepForever, originalFilename"
            ),
        },
    )


# ---------------------------------------------------------------------------
# Shared Drives
# ---------------------------------------------------------------------------

async def _action_list_shared_drives(
    client: NangoProxyClient,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    result = await client.get(
        f"{_DRIVE_BASE}/drives",
        params={
            "pageSize": min(max_results, 100),
            "fields": "drives(id, name, createdTime, hidden)",
        },
    )
    return result.get("drives", [])


async def _action_get_shared_drive(
    client: NangoProxyClient,
    drive_id: str,
) -> dict[str, Any]:
    return await client.get(
        f"{_DRIVE_BASE}/drives/{drive_id}",
        params={
            "fields": "id, name, createdTime, hidden, restrictions",
        },
    )


async def _action_create_shared_drive(
    client: NangoProxyClient,
    name: str,
) -> dict[str, Any]:
    request_id = str(uuid.uuid4())
    return await client.post(
        f"{_DRIVE_BASE}/drives",
        json_body={"name": name},
        params={"requestId": request_id},
    )


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------

async def _action_get_start_page_token(
    client: NangoProxyClient,
) -> str:
    result = await client.get(
        f"{_DRIVE_BASE}/changes/startPageToken",
        params=_SHARED_DRIVE_PARAMS,
    )
    return result.get("startPageToken", "")


async def _action_list_changes(
    client: NangoProxyClient,
    page_token: str,
    max_results: int = 50,
) -> dict[str, Any]:
    return await client.get(
        f"{_DRIVE_BASE}/changes",
        params={
            "pageToken": page_token,
            "pageSize": min(max_results, 100),
            "fields": (
                "nextPageToken, newStartPageToken, "
                "changes(fileId, removed, time, changeType, "
                "file(id, name, mimeType, modifiedTime, trashed))"
            ),
            **_SHARED_DRIVE_PARAMS,
        },
    )


# ===================================================================
# Pydantic input schemas
# ===================================================================

# --- Files ---

class SearchFilesInput(BaseModel):
    query: str = Field(
        ...,
        description=(
            "Search query. Can be a plain text string (searches names and content) "
            "or a full Drive query like \"mimeType='application/pdf' and modifiedTime > '2024-01-01'\". "
            "Trashed files are excluded automatically."
        ),
    )
    max_results: int = Field(default=10, description="Maximum files to return (1-100)")


class ReadFileInput(BaseModel):
    file_id: str = Field(..., description="The file ID to read")


class GetFileMetadataInput(BaseModel):
    file_id: str = Field(..., description="The file ID to get metadata for")


class ListFolderInput(BaseModel):
    folder_id: str = Field(
        default="root",
        description="Folder ID to list. Use 'root' for My Drive top-level.",
    )
    max_results: int = Field(default=20, description="Maximum items to return (1-100)")


class CreateFileInput(BaseModel):
    name: str = Field(..., description="Name for the new file")
    mime_type: str = Field(
        default="application/vnd.google-apps.document",
        description=(
            "MIME type. Use 'application/vnd.google-apps.document' (Doc), "
            "'application/vnd.google-apps.spreadsheet' (Sheet), "
            "'application/vnd.google-apps.folder' (folder)."
        ),
    )
    folder_id: Optional[str] = Field(default=None, description="Parent folder ID")
    description: Optional[str] = Field(default=None, description="File description")


class CopyFileInput(BaseModel):
    file_id: str = Field(..., description="The file ID to copy")
    name: Optional[str] = Field(default=None, description="Name for the copy")
    folder_id: Optional[str] = Field(default=None, description="Destination folder ID")


class UpdateFileInput(BaseModel):
    file_id: str = Field(..., description="The file ID to update")
    name: Optional[str] = Field(default=None, description="New name")
    description: Optional[str] = Field(default=None, description="New description")
    move_to_folder_id: Optional[str] = Field(default=None, description="Destination folder ID")
    starred: Optional[bool] = Field(default=None, description="Star or unstar the file")


class DeleteFileInput(BaseModel):
    file_id: str = Field(..., description="The file ID to delete")
    permanent: bool = Field(
        default=False,
        description="If true, permanently deletes. If false (default), moves to trash.",
    )


class ExportFileInput(BaseModel):
    file_id: str = Field(..., description="The Google Workspace file ID to export")
    export_mime_type: str = Field(
        ...,
        description=(
            "Target MIME type. Common values: 'text/plain', 'text/csv', "
            "'application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'."
        ),
    )


# --- Permissions ---

class ShareFileInput(BaseModel):
    file_id: str = Field(..., description="File or folder ID to share")
    role: str = Field(
        ...,
        description="Role to grant: 'reader', 'commenter', 'writer', or 'organizer' (shared drives only).",
    )
    type: str = Field(
        ...,
        description="Permission type: 'user', 'group', 'domain', or 'anyone'.",
    )
    email_address: Optional[str] = Field(
        default=None, description="Email for user/group types",
    )
    domain: Optional[str] = Field(
        default=None, description="Domain for domain type",
    )
    send_notification: bool = Field(default=False, description="Send email notification")
    message: Optional[str] = Field(default=None, description="Custom notification message")


class ListPermissionsInput(BaseModel):
    file_id: str = Field(..., description="File or folder ID")


class UpdatePermissionInput(BaseModel):
    file_id: str = Field(..., description="File or folder ID")
    permission_id: str = Field(..., description="Permission ID to update")
    role: str = Field(..., description="New role: 'reader', 'commenter', 'writer', or 'organizer'")


class RemovePermissionInput(BaseModel):
    file_id: str = Field(..., description="File or folder ID")
    permission_id: str = Field(..., description="Permission ID to remove")


# --- Comments / Replies ---

class ListCommentsInput(BaseModel):
    file_id: str = Field(..., description="File ID to list comments for")
    max_results: int = Field(default=20, description="Maximum comments to return")


class AddCommentInput(BaseModel):
    file_id: str = Field(..., description="File ID to comment on")
    content: str = Field(..., description="Comment text")


class ResolveCommentInput(BaseModel):
    file_id: str = Field(..., description="File ID")
    comment_id: str = Field(..., description="Comment ID to resolve/update")
    content: str = Field(..., description="Updated comment content")


class ReplyToCommentInput(BaseModel):
    file_id: str = Field(..., description="File ID")
    comment_id: str = Field(..., description="Comment ID to reply to")
    content: str = Field(..., description="Reply text")


# --- Revisions ---

class ListRevisionsInput(BaseModel):
    file_id: str = Field(..., description="File ID to list revisions for")
    max_results: int = Field(default=20, description="Maximum revisions to return")


class GetRevisionInput(BaseModel):
    file_id: str = Field(..., description="File ID")
    revision_id: str = Field(..., description="Revision ID")


# --- Shared Drives ---

class ListSharedDrivesInput(BaseModel):
    max_results: int = Field(default=20, description="Maximum drives to return")


class GetSharedDriveInput(BaseModel):
    drive_id: str = Field(..., description="Shared drive ID")


class CreateSharedDriveInput(BaseModel):
    name: str = Field(..., description="Name for the new shared drive")


# --- Changes ---

class GetStartPageTokenInput(BaseModel):
    pass


class ListChangesInput(BaseModel):
    page_token: str = Field(..., description="Page token from get_start_page_token or previous list_changes call")
    max_results: int = Field(default=50, description="Maximum changes to return")


# --- Intent-based ---

class OrganizeFilesInput(BaseModel):
    search_query: str = Field(
        ...,
        description=(
            "Drive search query to find files (e.g. \"mimeType='application/pdf'\", "
            "\"name contains 'report'\"). Trashed files are excluded."
        ),
    )
    target_folder_id: str = Field(..., description="Destination folder ID to move files into")
    max_files: int = Field(default=50, description="Maximum number of files to move")


class ShareWithTeamInput(BaseModel):
    file_id: str = Field(..., description="File or folder ID to share")
    emails: list[str] = Field(..., description="List of email addresses to share with")
    role: str = Field(
        default="reader",
        description="Role: 'reader', 'commenter', 'writer', or 'organizer'",
    )
    send_notification: bool = Field(default=False, description="Send email notifications")
    message: Optional[str] = Field(default=None, description="Custom notification message")


class SummarizeDriveStructureInput(BaseModel):
    folder_id: str = Field(
        default="root",
        description="Root folder ID to start traversal from. Use 'root' for My Drive.",
    )
    max_depth: int = Field(default=3, description="Maximum recursion depth (1-5)")
    max_items_per_folder: int = Field(default=50, description="Max items listed per folder")


class FindAndExportInput(BaseModel):
    search_query: str = Field(
        ...,
        description="Search query to find the document (e.g. \"name='Q4 Report'\")",
    )
    export_mime_type: str = Field(
        default="text/plain",
        description="MIME type to export as (e.g. 'text/plain', 'text/csv', 'application/pdf')",
    )


class DuplicateFolderStructureInput(BaseModel):
    source_folder_id: str = Field(..., description="Folder ID to duplicate")
    destination_parent_id: str = Field(
        ...,
        description="Parent folder ID where the copy will be placed",
    )
    new_name: Optional[str] = Field(
        default=None,
        description="Name for the duplicated folder (defaults to original name + ' (Copy)')",
    )
    max_depth: int = Field(default=5, description="Maximum recursion depth")
    copy_files: bool = Field(
        default=True,
        description="If true, copies files inside folders. If false, only recreates folder structure.",
    )


class CleanupOldFilesInput(BaseModel):
    folder_id: str = Field(
        default="root",
        description="Folder ID to search within",
    )
    before_date: str = Field(
        ...,
        description="ISO date string (e.g. '2024-01-01'). Files not modified since this date will be trashed.",
    )
    mime_type_filter: Optional[str] = Field(
        default=None,
        description="Optional MIME type filter (e.g. 'application/pdf')",
    )
    max_files: int = Field(default=50, description="Maximum number of files to trash")
    dry_run: bool = Field(
        default=True,
        description="If true, only lists files without trashing them",
    )


class TrackRecentChangesInput(BaseModel):
    page_token: Optional[str] = Field(
        default=None,
        description="Page token. If omitted, fetches the latest start token first.",
    )
    max_results: int = Field(default=50, description="Maximum changes to return")


class AuditPermissionsInput(BaseModel):
    folder_id: str = Field(..., description="Folder ID to audit")
    max_files: int = Field(default=50, description="Maximum files to audit")
    include_subfolders: bool = Field(
        default=False,
        description="If true, recursively audits subfolders (up to 3 levels)",
    )


# ===================================================================
# Layer 1 -- Tool factory functions (action-based)
# ===================================================================

def _make_search_files(client: NangoProxyClient) -> StructuredTool:
    async def _run(query: str, max_results: int = 10) -> str:
        is_advanced = any(
            op in query for op in ("=", ">", "<", " in ", " contains ", "mimeType", "modifiedTime")
        )
        if not is_advanced:
            q = f"fullText contains '{query}' and trashed=false"
        else:
            q = query if "trashed" in query.lower() else f"{query} and trashed=false"
        files = await _action_search_files(client, q, max_results)
        if not files:
            return json.dumps({"message": f"No files found for query", "files": []})
        return json.dumps(
            {"message": f"Found {len(files)} file(s)", "files": [_format_file_entry(f) for f in files]},
            indent=2,
        )
    return StructuredTool.from_function(
        coroutine=_run, name="search_files",
        description="Search for files in Google Drive by text or advanced query.",
        args_schema=SearchFilesInput,
    )


def _make_read_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str) -> str:
        meta = await _action_get_file_metadata(client, file_id)
        mime = meta.get("mimeType", "")
        name = meta.get("name", file_id)
        content = await _action_read_file_content(client, file_id, mime)
        if content and len(content) > MAX_CONTENT_LENGTH:
            content = (
                content[:MAX_CONTENT_LENGTH]
                + f"\n\n... [truncated — file '{name}' exceeds {MAX_CONTENT_LENGTH} characters]"
            )
        return json.dumps({
            "file": name, "mimeType": mime,
            "modifiedTime": meta.get("modifiedTime"),
            "content": content,
        }, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="read_file",
        description=(
            "Read file content by ID. Google Docs export as plain text, "
            "Sheets as CSV. Large files are truncated."
        ),
        args_schema=ReadFileInput,
    )


def _make_get_file_metadata(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str) -> str:
        meta = await _action_get_file_metadata(client, file_id)
        return json.dumps(_format_file_entry(meta), indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="get_file_metadata",
        description="Get detailed metadata for a file (name, type, size, owners, parents, etc.).",
        args_schema=GetFileMetadataInput,
    )


def _make_list_folder(client: NangoProxyClient) -> StructuredTool:
    async def _run(folder_id: str = "root", max_results: int = 20) -> str:
        files = await _action_list_folder(client, folder_id, max_results)
        if not files:
            return json.dumps({"message": f"No files in folder '{folder_id}'", "files": []})
        return json.dumps(
            {"message": f"Found {len(files)} item(s)", "files": [_format_file_entry(f) for f in files]},
            indent=2,
        )
    return StructuredTool.from_function(
        coroutine=_run, name="list_folder",
        description="List files and subfolders in a Google Drive folder.",
        args_schema=ListFolderInput,
    )


def _make_create_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        name: str,
        mime_type: str = "application/vnd.google-apps.document",
        folder_id: Optional[str] = None,
        description: Optional[str] = None,
    ) -> str:
        result = await _action_create_file(client, name, mime_type, folder_id, description)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="create_file",
        description="Create a new file or folder in Google Drive.",
        args_schema=CreateFileInput,
    )


def _make_copy_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        file_id: str,
        name: Optional[str] = None,
        folder_id: Optional[str] = None,
    ) -> str:
        result = await _action_copy_file(client, file_id, name, folder_id)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="copy_file",
        description="Create a copy of a file, optionally with a new name or in a different folder.",
        args_schema=CopyFileInput,
    )


def _make_update_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        file_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        move_to_folder_id: Optional[str] = None,
        starred: Optional[bool] = None,
    ) -> str:
        result = await _action_update_file(
            client, file_id, name, description, move_to_folder_id, starred=starred,
        )
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="update_file",
        description="Update a file's metadata (name, description, star) or move it to another folder.",
        args_schema=UpdateFileInput,
    )


def _make_delete_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, permanent: bool = False) -> str:
        await _action_delete_file(client, file_id, permanent)
        action = "permanently deleted" if permanent else "moved to trash"
        return json.dumps({"file_id": file_id, "action": action})
    return StructuredTool.from_function(
        coroutine=_run, name="delete_file",
        description="Delete a file (moves to trash by default, or permanently with permanent=true).",
        args_schema=DeleteFileInput,
    )


def _make_export_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, export_mime_type: str) -> str:
        content = await _action_export_file(client, file_id, export_mime_type)
        if len(content) > MAX_CONTENT_LENGTH:
            content = content[:MAX_CONTENT_LENGTH] + "\n\n... [truncated]"
        return json.dumps({
            "file_id": file_id,
            "export_mime_type": export_mime_type,
            "content": content,
        }, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="export_file",
        description="Export a Google Workspace document to a specific MIME type (e.g. PDF, CSV, DOCX).",
        args_schema=ExportFileInput,
    )


# --- Permissions tools ---

def _make_share_file(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        file_id: str, role: str, type: str,
        email_address: Optional[str] = None,
        domain: Optional[str] = None,
        send_notification: bool = False,
        message: Optional[str] = None,
    ) -> str:
        result = await _action_create_permission(
            client, file_id, role, type, email_address, domain, send_notification, message,
        )
        return json.dumps(_format_permission(result), indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="share_file",
        description="Share a file or folder by creating a permission (user, group, domain, or anyone).",
        args_schema=ShareFileInput,
    )


def _make_list_permissions(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str) -> str:
        perms = await _action_list_permissions(client, file_id)
        return json.dumps(
            {"file_id": file_id, "permissions": [_format_permission(p) for p in perms]},
            indent=2,
        )
    return StructuredTool.from_function(
        coroutine=_run, name="list_permissions",
        description="List all permissions (who has access) on a file or folder.",
        args_schema=ListPermissionsInput,
    )


def _make_update_permission(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, permission_id: str, role: str) -> str:
        result = await _action_update_permission(client, file_id, permission_id, role)
        return json.dumps(_format_permission(result), indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="update_permission",
        description="Change the role of an existing permission on a file.",
        args_schema=UpdatePermissionInput,
    )


def _make_remove_permission(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, permission_id: str) -> str:
        await _action_delete_permission(client, file_id, permission_id)
        return json.dumps({"file_id": file_id, "permission_id": permission_id, "removed": True})
    return StructuredTool.from_function(
        coroutine=_run, name="remove_permission",
        description="Remove (revoke) a permission from a file or folder.",
        args_schema=RemovePermissionInput,
    )


# --- Comments / Replies tools ---

def _make_list_comments(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, max_results: int = 20) -> str:
        comments = await _action_list_comments(client, file_id, max_results)
        return json.dumps(
            {"file_id": file_id, "comments": [_format_comment(c) for c in comments]},
            indent=2,
        )
    return StructuredTool.from_function(
        coroutine=_run, name="list_comments",
        description="List comments on a file, including replies.",
        args_schema=ListCommentsInput,
    )


def _make_add_comment(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, content: str) -> str:
        result = await _action_create_comment(client, file_id, content)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="add_comment",
        description="Add a comment to a file.",
        args_schema=AddCommentInput,
    )


def _make_resolve_comment(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, comment_id: str, content: str) -> str:
        result = await _action_update_comment(client, file_id, comment_id, content)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="resolve_comment",
        description="Update or resolve a comment on a file.",
        args_schema=ResolveCommentInput,
    )


def _make_reply_to_comment(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, comment_id: str, content: str) -> str:
        result = await _action_create_reply(client, file_id, comment_id, content)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="reply_to_comment",
        description="Reply to an existing comment on a file.",
        args_schema=ReplyToCommentInput,
    )


# --- Revisions tools ---

def _make_list_revisions(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, max_results: int = 20) -> str:
        revisions = await _action_list_revisions(client, file_id, max_results)
        return json.dumps({"file_id": file_id, "revisions": revisions}, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="list_revisions",
        description="List revision history for a file.",
        args_schema=ListRevisionsInput,
    )


def _make_get_revision(client: NangoProxyClient) -> StructuredTool:
    async def _run(file_id: str, revision_id: str) -> str:
        revision = await _action_get_revision(client, file_id, revision_id)
        return json.dumps(revision, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="get_revision",
        description="Get metadata for a specific file revision.",
        args_schema=GetRevisionInput,
    )


# --- Shared Drives tools ---

def _make_list_shared_drives(client: NangoProxyClient) -> StructuredTool:
    async def _run(max_results: int = 20) -> str:
        drives = await _action_list_shared_drives(client, max_results)
        return json.dumps({"drives": drives}, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="list_shared_drives",
        description="List the user's shared drives.",
        args_schema=ListSharedDrivesInput,
    )


def _make_get_shared_drive(client: NangoProxyClient) -> StructuredTool:
    async def _run(drive_id: str) -> str:
        drive = await _action_get_shared_drive(client, drive_id)
        return json.dumps(drive, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="get_shared_drive",
        description="Get metadata for a shared drive.",
        args_schema=GetSharedDriveInput,
    )


def _make_create_shared_drive(client: NangoProxyClient) -> StructuredTool:
    async def _run(name: str) -> str:
        drive = await _action_create_shared_drive(client, name)
        return json.dumps(drive, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="create_shared_drive",
        description="Create a new shared drive.",
        args_schema=CreateSharedDriveInput,
    )


# --- Changes tools ---

def _make_get_start_page_token(client: NangoProxyClient) -> StructuredTool:
    async def _run() -> str:
        token = await _action_get_start_page_token(client)
        return json.dumps({"startPageToken": token})
    return StructuredTool.from_function(
        coroutine=_run, name="get_start_page_token",
        description="Get the starting page token for tracking future changes in Drive.",
        args_schema=GetStartPageTokenInput,
    )


def _make_list_changes(client: NangoProxyClient) -> StructuredTool:
    async def _run(page_token: str, max_results: int = 50) -> str:
        result = await _action_list_changes(client, page_token, max_results)
        return json.dumps(result, indent=2)
    return StructuredTool.from_function(
        coroutine=_run, name="list_changes",
        description="List recent changes in Drive using a page token.",
        args_schema=ListChangesInput,
    )


# ===================================================================
# Layer 2 -- Intent-based tools (compose multiple actions)
# ===================================================================

def _make_organize_files(client: NangoProxyClient) -> StructuredTool:
    async def _run(search_query: str, target_folder_id: str, max_files: int = 50) -> str:
        is_advanced = any(
            op in search_query for op in ("=", ">", "<", " in ", " contains ", "mimeType")
        )
        if not is_advanced:
            q = f"fullText contains '{search_query}' and trashed=false"
        else:
            q = search_query if "trashed" in search_query.lower() else f"{search_query} and trashed=false"

        files = await _action_search_files(client, q, max_files)
        if not files:
            return json.dumps({"moved_count": 0, "message": "No files matched the query"})

        moved: list[dict[str, str]] = []
        errors: list[dict[str, str]] = []
        sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

        async def _move_one(f: dict[str, Any]) -> None:
            async with sem:
                try:
                    current_parents = f.get("parents", [])
                    remove_parent = current_parents[0] if current_parents else None
                    await _action_update_file(
                        client, f["id"],
                        move_to_folder_id=target_folder_id,
                        remove_from_folder_id=remove_parent,
                    )
                    moved.append({"id": f["id"], "name": f.get("name", "")})
                except Exception as exc:
                    errors.append({"id": f["id"], "name": f.get("name", ""), "error": str(exc)})

        await asyncio.gather(*[_move_one(f) for f in files])
        result: dict[str, Any] = {"moved_count": len(moved), "files": moved}
        if errors:
            result["errors"] = errors
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="organize_files",
        description=(
            "Search for files matching a query and move them all into a target folder. "
            "Useful for batch-organizing scattered files."
        ),
        args_schema=OrganizeFilesInput,
    )


def _make_share_with_team(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        file_id: str,
        emails: list[str],
        role: str = "reader",
        send_notification: bool = False,
        message: Optional[str] = None,
    ) -> str:
        shared: list[dict[str, str]] = []
        errors: list[dict[str, str]] = []
        sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

        async def _share_one(email: str) -> None:
            async with sem:
                try:
                    result = await _action_create_permission(
                        client, file_id, role, "user", email,
                        send_notification=send_notification, message=message,
                    )
                    shared.append({"email": email, "permission_id": result.get("id", "")})
                except Exception as exc:
                    errors.append({"email": email, "error": str(exc)})

        await asyncio.gather(*[_share_one(e) for e in emails])
        result_data: dict[str, Any] = {
            "file_id": file_id, "role": role,
            "shared_count": len(shared), "shared": shared,
        }
        if errors:
            result_data["errors"] = errors
        return json.dumps(result_data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="share_with_team",
        description=(
            "Share a file or folder with multiple users at once. "
            "Provide a list of emails and a role."
        ),
        args_schema=ShareWithTeamInput,
    )


def _make_summarize_drive_structure(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        folder_id: str = "root",
        max_depth: int = 3,
        max_items_per_folder: int = 50,
    ) -> str:
        max_depth = min(max_depth, _MAX_RECURSIVE_DEPTH)

        async def _traverse(fid: str, depth: int) -> dict[str, Any]:
            items = await _action_list_folder(client, fid, max_items_per_folder)
            children: list[dict[str, Any]] = []
            for item in items:
                entry: dict[str, Any] = {
                    "name": item.get("name"),
                    "type": item.get("mimeType"),
                    "id": item.get("id"),
                }
                if item.get("size"):
                    entry["size"] = item["size"]
                is_folder = item.get("mimeType") == "application/vnd.google-apps.folder"
                if is_folder and depth < max_depth:
                    entry["children"] = (await _traverse(item["id"], depth + 1)).get("children", [])
                children.append(entry)
            return {"children": children}

        tree = await _traverse(folder_id, 1)

        def _count(node: dict[str, Any]) -> tuple[int, int]:
            files = 0
            folders = 0
            for child in node.get("children", []):
                if child.get("type") == "application/vnd.google-apps.folder":
                    folders += 1
                    sf, sd = _count(child)
                    files += sf
                    folders += sd
                else:
                    files += 1
            return files, folders

        total_files, total_folders = _count(tree)
        return json.dumps({
            "folder_id": folder_id,
            "total_files": total_files,
            "total_folders": total_folders,
            "max_depth": max_depth,
            "tree": tree["children"],
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="summarize_drive_structure",
        description=(
            "Recursively traverse a folder tree and return a compact structural "
            "overview with file/folder counts, names, and types."
        ),
        args_schema=SummarizeDriveStructureInput,
    )


def _make_find_and_export(client: NangoProxyClient) -> StructuredTool:
    async def _run(search_query: str, export_mime_type: str = "text/plain") -> str:
        is_advanced = any(
            op in search_query for op in ("=", ">", "<", " in ", " contains ", "mimeType")
        )
        if not is_advanced:
            q = f"fullText contains '{search_query}' and trashed=false"
        else:
            q = search_query if "trashed" in search_query.lower() else f"{search_query} and trashed=false"

        files = await _action_search_files(client, q, 1)
        if not files:
            return json.dumps({"error": "No file found matching the query"})

        file = files[0]
        file_id = file["id"]
        mime = file.get("mimeType", "")

        if mime in GOOGLE_DOCS_EXPORT_MAP:
            content = await _action_export_file(client, file_id, export_mime_type)
        else:
            content = await _action_read_file_content(client, file_id, mime)

        if len(content) > MAX_CONTENT_LENGTH:
            content = content[:MAX_CONTENT_LENGTH] + "\n\n... [truncated]"

        return json.dumps({
            "file": _format_file_entry(file),
            "export_mime_type": export_mime_type,
            "content": content,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="find_and_export",
        description=(
            "Search for a document and export its content in a single call. "
            "Combines search + read/export."
        ),
        args_schema=FindAndExportInput,
    )


def _make_duplicate_folder_structure(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        source_folder_id: str,
        destination_parent_id: str,
        new_name: Optional[str] = None,
        max_depth: int = 5,
        copy_files: bool = True,
    ) -> str:
        max_depth = min(max_depth, _MAX_RECURSIVE_DEPTH)
        copied_files = 0
        created_folders = 0

        async def _duplicate(src_id: str, dest_parent_id: str, depth: int) -> str:
            nonlocal copied_files, created_folders

            src_meta = await _action_get_file_metadata(client, src_id)
            folder_name = new_name if (depth == 1 and new_name) else src_meta.get("name", "Untitled")
            if depth == 1 and not new_name:
                folder_name += " (Copy)"

            new_folder = await _action_create_file(
                client, folder_name,
                "application/vnd.google-apps.folder",
                dest_parent_id,
            )
            new_folder_id = new_folder["id"]
            created_folders += 1

            if depth >= max_depth:
                return new_folder_id

            items = await _action_list_folder(client, src_id, 200)
            sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

            async def _process_item(item: dict[str, Any]) -> None:
                nonlocal copied_files, created_folders
                async with sem:
                    if item.get("mimeType") == "application/vnd.google-apps.folder":
                        await _duplicate(item["id"], new_folder_id, depth + 1)
                    elif copy_files:
                        await _action_copy_file(client, item["id"], folder_id=new_folder_id)
                        copied_files += 1

            await asyncio.gather(*[_process_item(item) for item in items])
            return new_folder_id

        root_id = await _duplicate(source_folder_id, destination_parent_id, 1)
        return json.dumps({
            "new_folder_id": root_id,
            "created_folders": created_folders,
            "copied_files": copied_files,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="duplicate_folder_structure",
        description=(
            "Recursively duplicate a folder tree, optionally including file copies. "
            "Useful for creating project templates."
        ),
        args_schema=DuplicateFolderStructureInput,
    )


def _make_cleanup_old_files(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        folder_id: str = "root",
        before_date: str = "",
        mime_type_filter: Optional[str] = None,
        max_files: int = 50,
        dry_run: bool = True,
    ) -> str:
        q_parts = [
            f"'{folder_id}' in parents",
            f"modifiedTime < '{before_date}T00:00:00'",
            "trashed=false",
        ]
        if mime_type_filter:
            q_parts.append(f"mimeType='{mime_type_filter}'")
        q = " and ".join(q_parts)

        files = await _action_search_files(client, q, max_files)
        if not files:
            return json.dumps({"message": "No old files found matching criteria", "count": 0})

        file_list = [_format_file_entry(f) for f in files]
        if dry_run:
            return json.dumps({
                "dry_run": True,
                "would_trash_count": len(file_list),
                "files": file_list,
            }, indent=2)

        trashed: list[str] = []
        errors: list[dict[str, str]] = []
        sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

        async def _trash_one(f: dict[str, Any]) -> None:
            async with sem:
                try:
                    await _action_delete_file(client, f["id"], permanent=False)
                    trashed.append(f.get("name", f["id"]))
                except Exception as exc:
                    errors.append({"id": f["id"], "error": str(exc)})

        await asyncio.gather(*[_trash_one(f) for f in files])
        result: dict[str, Any] = {"trashed_count": len(trashed), "trashed_files": trashed}
        if errors:
            result["errors"] = errors
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="cleanup_old_files",
        description=(
            "Find files not modified since a given date and trash them. "
            "Runs in dry_run mode by default (lists files without trashing)."
        ),
        args_schema=CleanupOldFilesInput,
    )


def _make_track_recent_changes(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        page_token: Optional[str] = None,
        max_results: int = 50,
    ) -> str:
        if not page_token:
            page_token = await _action_get_start_page_token(client)
        result = await _action_list_changes(client, page_token, max_results)

        changes = result.get("changes", [])
        formatted: list[dict[str, Any]] = []
        for ch in changes:
            entry: dict[str, Any] = {
                "fileId": ch.get("fileId"),
                "time": ch.get("time"),
                "changeType": ch.get("changeType"),
                "removed": ch.get("removed", False),
            }
            file_info = ch.get("file")
            if file_info:
                entry["fileName"] = file_info.get("name")
                entry["mimeType"] = file_info.get("mimeType")
                entry["trashed"] = file_info.get("trashed", False)
            formatted.append(entry)

        return json.dumps({
            "change_count": len(formatted),
            "changes": formatted,
            "nextPageToken": result.get("nextPageToken"),
            "newStartPageToken": result.get("newStartPageToken"),
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="track_recent_changes",
        description=(
            "Get recent modifications across Drive with human-readable summaries. "
            "If no page_token is given, fetches the latest start token automatically."
        ),
        args_schema=TrackRecentChangesInput,
    )


def _make_audit_permissions(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        folder_id: str,
        max_files: int = 50,
        include_subfolders: bool = False,
    ) -> str:
        all_files: list[dict[str, Any]] = []

        async def _collect(fid: str, depth: int) -> None:
            items = await _action_list_folder(client, fid, max_files)
            for item in items:
                all_files.append(item)
                if (
                    include_subfolders
                    and depth < 3
                    and item.get("mimeType") == "application/vnd.google-apps.folder"
                ):
                    await _collect(item["id"], depth + 1)

        await _collect(folder_id, 1)

        audit: list[dict[str, Any]] = []
        sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

        async def _audit_one(f: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                try:
                    perms = await _action_list_permissions(client, f["id"])
                    return {
                        "id": f["id"],
                        "name": f.get("name"),
                        "mimeType": f.get("mimeType"),
                        "permissions": [_format_permission(p) for p in perms],
                    }
                except Exception as exc:
                    return {
                        "id": f["id"],
                        "name": f.get("name"),
                        "error": str(exc),
                    }

        results = await asyncio.gather(*[_audit_one(f) for f in all_files[:max_files]])
        audit = list(results)

        return json.dumps({
            "folder_id": folder_id,
            "audited_count": len(audit),
            "files": audit,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run, name="audit_permissions",
        description=(
            "Audit who has access to each file in a folder. "
            "Lists all files and their permissions for access review."
        ),
        args_schema=AuditPermissionsInput,
    )


# ===================================================================
# Public builder
# ===================================================================

def build_nango_google_drive_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Google Drive tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.

    Tool names here do NOT include the ``gdrive_`` prefix -- that is added
    by ``tool_manager._namespace_tool_list(tools, "gdrive")``.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        # Action-based: Files
        _make_search_files(client),
        _make_read_file(client),
        _make_get_file_metadata(client),
        _make_list_folder(client),
        _make_create_file(client),
        _make_copy_file(client),
        _make_update_file(client),
        _make_delete_file(client),
        _make_export_file(client),
        # Action-based: Permissions
        _make_share_file(client),
        _make_list_permissions(client),
        _make_update_permission(client),
        _make_remove_permission(client),
        # Action-based: Comments / Replies
        _make_list_comments(client),
        _make_add_comment(client),
        _make_resolve_comment(client),
        _make_reply_to_comment(client),
        # Action-based: Revisions
        _make_list_revisions(client),
        _make_get_revision(client),
        # Action-based: Shared Drives
        _make_list_shared_drives(client),
        _make_get_shared_drive(client),
        _make_create_shared_drive(client),
        # Action-based: Changes
        _make_get_start_page_token(client),
        _make_list_changes(client),
        # Intent-based
        _make_organize_files(client),
        _make_share_with_team(client),
        _make_summarize_drive_structure(client),
        _make_find_and_export(client),
        _make_duplicate_folder_structure(client),
        _make_cleanup_old_files(client),
        _make_track_recent_changes(client),
        _make_audit_permissions(client),
    ]
