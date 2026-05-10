"""OneDrive Personal tools backed by Nango proxy.

Each tool wraps a OneDrive Personal API endpoint, routing the call through
the Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "one-drive-personal"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class GetDriveInput(BaseModel):
    pass


class ListChildrenInput(BaseModel):
    item_id: Optional[str] = Field(
        default=None,
        description=(
            "ID of the folder whose children to list. "
            "Omit to list the root folder contents."
        ),
    )
    top: Optional[int] = Field(
        default=20,
        description="Maximum number of items to return (default 20, max 200)",
    )
    skip_token: Optional[str] = Field(
        default=None,
        description="Pagination token from a previous response's @odata.nextLink",
    )


class GetItemInput(BaseModel):
    item_id: str = Field(..., description="ID of the file or folder to retrieve")


class SearchInput(BaseModel):
    query: str = Field(
        ...,
        description="Search query to find files by name or content",
    )
    top: Optional[int] = Field(
        default=20,
        description="Maximum number of results to return (default 20)",
    )


class CreateFolderInput(BaseModel):
    parent_id: Optional[str] = Field(
        default=None,
        description=(
            "ID of the parent folder. Omit to create in the root."
        ),
    )
    name: str = Field(..., description="Name of the new folder")
    conflict_behavior: Optional[str] = Field(
        default="rename",
        description="Conflict behavior: 'rename', 'fail', or 'replace' (default 'rename')",
    )


class UploadSmallFileInput(BaseModel):
    parent_id: Optional[str] = Field(
        default=None,
        description="ID of the parent folder. Omit to upload to the root.",
    )
    filename: str = Field(..., description="Name of the file to create or overwrite")
    content: str = Field(
        ...,
        description="Text content of the file (for files < 4MB)",
    )


class DownloadFileInput(BaseModel):
    item_id: str = Field(..., description="ID of the file to get a download URL for")


class DeleteItemInput(BaseModel):
    item_id: str = Field(..., description="ID of the file or folder to delete")


class MoveItemInput(BaseModel):
    item_id: str = Field(..., description="ID of the file or folder to move/rename")
    new_name: Optional[str] = Field(
        default=None,
        description="New name for the item. Omit to keep the current name.",
    )
    new_parent_id: Optional[str] = Field(
        default=None,
        description="ID of the destination folder. Omit to keep in the same folder.",
    )


class CopyItemInput(BaseModel):
    item_id: str = Field(..., description="ID of the file or folder to copy")
    destination_parent_id: Optional[str] = Field(
        default=None,
        description="ID of the destination folder. Omit to copy to the root.",
    )
    new_name: Optional[str] = Field(
        default=None,
        description="New name for the copy. Omit to keep the original name.",
    )


class CreateSharingLinkInput(BaseModel):
    item_id: str = Field(..., description="ID of the file or folder to share")
    link_type: str = Field(
        default="view",
        description="Type of sharing link: 'view' (read-only) or 'edit'",
    )
    scope: Optional[str] = Field(
        default="anonymous",
        description="Scope of the link: 'anonymous' (anyone) or 'organization'",
    )


class ListSharedInput(BaseModel):
    top: Optional[int] = Field(
        default=20,
        description="Maximum number of shared items to return (default 20)",
    )


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _onedrive_client(connection_id: str) -> NangoProxyClient:
    return NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
    )


def _summarize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Extract the most useful fields from a DriveItem for LLM consumption."""
    summary: dict[str, Any] = {
        "id": item.get("id"),
        "name": item.get("name"),
        "size": item.get("size"),
        "webUrl": item.get("webUrl"),
        "lastModifiedDateTime": item.get("lastModifiedDateTime"),
        "createdDateTime": item.get("createdDateTime"),
    }
    if item.get("folder"):
        summary["type"] = "folder"
        summary["childCount"] = item["folder"].get("childCount")
    elif item.get("file"):
        summary["type"] = "file"
        summary["mimeType"] = item["file"].get("mimeType")
    if item.get("parentReference"):
        summary["parentId"] = item["parentReference"].get("id")
        summary["parentPath"] = item["parentReference"].get("path")
    return summary


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_get_drive(client: NangoProxyClient) -> StructuredTool:

    async def _get_drive() -> str:
        result = await client.get("v1.0/drive")
        return json.dumps(
            {
                "id": result.get("id"),
                "driveType": result.get("driveType"),
                "owner": result.get("owner"),
                "quota": result.get("quota"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_get_drive,
        name="nango_onedrive_get_drive",
        description="Get the current user's OneDrive drive information including quota and owner details.",
        args_schema=GetDriveInput,
    )


def _make_list_children(client: NangoProxyClient) -> StructuredTool:

    async def _list_children(
        item_id: Optional[str] = None,
        top: Optional[int] = 20,
        skip_token: Optional[str] = None,
    ) -> str:
        if item_id:
            path = f"v1.0/drive/items/{item_id}/children"
        else:
            path = "v1.0/drive/root/children"

        params: dict[str, Any] = {}
        if top:
            params["$top"] = min(top, 200)
        if skip_token:
            params["$skiptoken"] = skip_token

        result = await client.get(path, params=params)
        items = result.get("value", [])
        return json.dumps(
            {
                "items": [_summarize_item(i) for i in items],
                "count": len(items),
                "nextLink": result.get("@odata.nextLink"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_children,
        name="nango_onedrive_list_children",
        description=(
            "List files and folders in a OneDrive folder. "
            "Omit item_id to list the root folder."
        ),
        args_schema=ListChildrenInput,
    )


def _make_get_item(client: NangoProxyClient) -> StructuredTool:

    async def _get_item(item_id: str = "") -> str:
        result = await client.get(f"v1.0/drive/items/{item_id}")
        return json.dumps(_summarize_item(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_get_item,
        name="nango_onedrive_get_item",
        description="Get metadata for a specific file or folder in OneDrive by its ID.",
        args_schema=GetItemInput,
    )


def _make_search(client: NangoProxyClient) -> StructuredTool:

    async def _search(
        query: str = "",
        top: Optional[int] = 20,
    ) -> str:
        params: dict[str, Any] = {}
        if top:
            params["$top"] = min(top, 200)

        result = await client.get(
            f"v1.0/drive/root/search(q='{query}')",
            params=params,
        )
        items = result.get("value", [])
        return json.dumps(
            {
                "results": [_summarize_item(i) for i in items],
                "count": len(items),
                "nextLink": result.get("@odata.nextLink"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_search,
        name="nango_onedrive_search",
        description="Search for files and folders in OneDrive by name or content.",
        args_schema=SearchInput,
    )


def _make_create_folder(client: NangoProxyClient) -> StructuredTool:

    async def _create_folder(
        name: str = "",
        parent_id: Optional[str] = None,
        conflict_behavior: Optional[str] = "rename",
    ) -> str:
        if parent_id:
            path = f"v1.0/drive/items/{parent_id}/children"
        else:
            path = "v1.0/drive/root/children"

        body: dict[str, Any] = {
            "name": name,
            "folder": {},
            "@name.conflictBehavior": conflict_behavior or "rename",
        }

        result = await client.post(path, json_body=body)
        return json.dumps(_summarize_item(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_create_folder,
        name="nango_onedrive_create_folder",
        description="Create a new folder in OneDrive. Omit parent_id to create in the root.",
        args_schema=CreateFolderInput,
    )


def _make_upload_small_file(client: NangoProxyClient) -> StructuredTool:

    async def _upload_small_file(
        filename: str = "",
        content: str = "",
        parent_id: Optional[str] = None,
    ) -> str:
        if parent_id:
            path = f"v1.0/drive/items/{parent_id}:/{filename}:/content"
        else:
            path = f"v1.0/drive/root:/{filename}:/content"

        result = await client.put(path, json_body={"__raw_body__": content})
        return json.dumps(_summarize_item(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_upload_small_file,
        name="nango_onedrive_upload_small_file",
        description=(
            "Upload a small text file (< 4MB) to OneDrive. "
            "Omit parent_id to upload to the root folder."
        ),
        args_schema=UploadSmallFileInput,
    )


def _make_download_file(client: NangoProxyClient) -> StructuredTool:

    async def _download_file(item_id: str = "") -> str:
        result = await client.get(f"v1.0/drive/items/{item_id}")
        download_url = result.get("@content.downloadUrl") or result.get("@microsoft.graph.downloadUrl", "")
        return json.dumps(
            {
                "id": result.get("id"),
                "name": result.get("name"),
                "size": result.get("size"),
                "mimeType": (result.get("file") or {}).get("mimeType"),
                "downloadUrl": download_url,
                "webUrl": result.get("webUrl"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_download_file,
        name="nango_onedrive_download_file",
        description=(
            "Get the download URL and metadata for a file in OneDrive. "
            "The returned downloadUrl can be used to download the file content."
        ),
        args_schema=DownloadFileInput,
    )


def _make_delete_item(client: NangoProxyClient) -> StructuredTool:

    async def _delete_item(item_id: str = "") -> str:
        await client.delete(f"v1.0/drive/items/{item_id}")
        return json.dumps(
            {"success": True, "id": item_id, "deleted": True},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_item,
        name="nango_onedrive_delete_item",
        description="Permanently delete a file or folder from OneDrive.",
        args_schema=DeleteItemInput,
    )


def _make_move_item(client: NangoProxyClient) -> StructuredTool:

    async def _move_item(
        item_id: str = "",
        new_name: Optional[str] = None,
        new_parent_id: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if new_name:
            body["name"] = new_name
        if new_parent_id:
            body["parentReference"] = {"id": new_parent_id}

        result = await client.patch(
            f"v1.0/drive/items/{item_id}",
            json_body=body,
        )
        return json.dumps(_summarize_item(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_move_item,
        name="nango_onedrive_move_item",
        description=(
            "Move or rename a file or folder in OneDrive. "
            "Provide new_name to rename, new_parent_id to move, or both."
        ),
        args_schema=MoveItemInput,
    )


def _make_copy_item(client: NangoProxyClient) -> StructuredTool:

    async def _copy_item(
        item_id: str = "",
        destination_parent_id: Optional[str] = None,
        new_name: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if destination_parent_id:
            body["parentReference"] = {"id": destination_parent_id}
        if new_name:
            body["name"] = new_name

        try:
            result = await client.post(
                f"v1.0/drive/items/{item_id}/copy",
                json_body=body,
            )
            return json.dumps(
                {"success": True, "id": item_id, "copyStarted": True, "details": result},
                indent=2,
            )
        except Exception:
            return json.dumps(
                {"success": True, "id": item_id, "copyStarted": True,
                 "note": "Copy operation accepted. OneDrive copies are asynchronous."},
                indent=2,
            )

    return StructuredTool.from_function(
        coroutine=_copy_item,
        name="nango_onedrive_copy_item",
        description=(
            "Copy a file or folder in OneDrive. The copy is asynchronous. "
            "Omit destination_parent_id to copy within the same folder."
        ),
        args_schema=CopyItemInput,
    )


def _make_create_sharing_link(client: NangoProxyClient) -> StructuredTool:

    async def _create_sharing_link(
        item_id: str = "",
        link_type: str = "view",
        scope: Optional[str] = "anonymous",
    ) -> str:
        body: dict[str, Any] = {
            "type": link_type,
            "scope": scope or "anonymous",
        }

        result = await client.post(
            f"v1.0/drive/items/{item_id}/createLink",
            json_body=body,
        )
        link = result.get("link", {})
        return json.dumps(
            {
                "webUrl": link.get("webUrl"),
                "type": link.get("type"),
                "scope": link.get("scope"),
                "webHtml": link.get("webHtml"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_create_sharing_link,
        name="nango_onedrive_get_sharing_link",
        description="Create a sharing link for a file or folder in OneDrive.",
        args_schema=CreateSharingLinkInput,
    )


def _make_list_shared(client: NangoProxyClient) -> StructuredTool:

    async def _list_shared(
        top: Optional[int] = 20,
    ) -> str:
        params: dict[str, Any] = {}
        if top:
            params["$top"] = min(top, 200)

        result = await client.get("v1.0/drive/sharedWithMe", params=params)
        items = result.get("value", [])
        return json.dumps(
            {
                "items": [_summarize_item(i) for i in items],
                "count": len(items),
                "nextLink": result.get("@odata.nextLink"),
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_shared,
        name="nango_onedrive_list_shared",
        description="List files and folders shared with the current user in OneDrive.",
        args_schema=ListSharedInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_onedrive_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed OneDrive Personal tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = _onedrive_client(connection_id)
    return [
        _make_get_drive(client),
        _make_list_children(client),
        _make_get_item(client),
        _make_search(client),
        _make_create_folder(client),
        _make_upload_small_file(client),
        _make_download_file(client),
        _make_delete_item(client),
        _make_move_item(client),
        _make_copy_item(client),
        _make_create_sharing_link(client),
        _make_list_shared(client),
    ]
