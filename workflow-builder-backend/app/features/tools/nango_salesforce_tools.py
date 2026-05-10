"""Salesforce CRM tools backed by Nango proxy.

Each tool wraps a Salesforce REST API endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "salesforce"
_SF_BASE = "services/data/v58.0"


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class QueryInput(BaseModel):
    query: str = Field(
        ...,
        description=(
            "SOQL query string, e.g. "
            "'SELECT Id, Name FROM Account LIMIT 10'"
        ),
    )


class DescribeObjectInput(BaseModel):
    object_name: str = Field(
        ...,
        description="Salesforce object API name, e.g. 'Account', 'Contact', 'Opportunity'",
    )


class ListObjectsInput(BaseModel):
    """No parameters required."""
    pass


class GetRecordInput(BaseModel):
    object_name: str = Field(..., description="Salesforce object API name")
    record_id: str = Field(..., description="18-character Salesforce record ID")
    fields: Optional[list[str]] = Field(
        default=None,
        description="Optional list of fields to retrieve, e.g. ['Id', 'Name', 'Email']",
    )


class CreateRecordInput(BaseModel):
    object_name: str = Field(..., description="Salesforce object API name")
    record_data: dict[str, Any] = Field(
        ...,
        description="Field values for the new record, e.g. {'LastName': 'Doe', 'Email': 'doe@example.com'}",
    )


class UpdateRecordInput(BaseModel):
    object_name: str = Field(..., description="Salesforce object API name")
    record_id: str = Field(..., description="18-character Salesforce record ID")
    record_data: dict[str, Any] = Field(
        ...,
        description="Fields to update, e.g. {'Email': 'new@example.com'}",
    )


class DeleteRecordInput(BaseModel):
    object_name: str = Field(..., description="Salesforce object API name")
    record_id: str = Field(..., description="18-character Salesforce record ID")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _make_query(client: NangoProxyClient) -> StructuredTool:

    async def _query(query: str = "") -> str:
        result = await client.get(
            f"{_SF_BASE}/query",
            params={"q": query},
        )
        records = result.get("records", [])
        return json.dumps(
            {
                "totalSize": result.get("totalSize", 0),
                "done": result.get("done", True),
                "records": records,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_query,
        name="nango_salesforce_query",
        description=(
            "Execute a SOQL query against Salesforce. Returns matching records. "
            "Example: SELECT Id, Name, Email FROM Contact WHERE LastName = 'Smith' LIMIT 10"
        ),
        args_schema=QueryInput,
    )


def _make_describe_object(client: NangoProxyClient) -> StructuredTool:

    async def _describe_object(object_name: str = "") -> str:
        result = await client.get(
            f"{_SF_BASE}/sobjects/{object_name}/describe",
        )
        fields = [
            {
                "name": f.get("name"),
                "label": f.get("label"),
                "type": f.get("type"),
                "length": f.get("length"),
                "nillable": f.get("nillable"),
                "updateable": f.get("updateable"),
                "createable": f.get("createable"),
            }
            for f in result.get("fields", [])
        ]
        return json.dumps(
            {
                "name": result.get("name"),
                "label": result.get("label"),
                "keyPrefix": result.get("keyPrefix"),
                "field_count": len(fields),
                "fields": fields,
            },
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_describe_object,
        name="nango_salesforce_describe",
        description=(
            "Describe a Salesforce object's schema including all fields, "
            "their types, and metadata. Useful for discovering available "
            "fields before querying or creating records."
        ),
        args_schema=DescribeObjectInput,
    )


def _make_list_objects(client: NangoProxyClient) -> StructuredTool:

    async def _list_objects() -> str:
        result = await client.get(f"{_SF_BASE}/sobjects")
        sobjects = result.get("sobjects", [])
        summary = [
            {
                "name": obj.get("name"),
                "label": obj.get("label"),
                "keyPrefix": obj.get("keyPrefix"),
                "queryable": obj.get("queryable"),
                "createable": obj.get("createable"),
                "updateable": obj.get("updateable"),
                "deletable": obj.get("deletable"),
            }
            for obj in sobjects
        ]
        return json.dumps(
            {"object_count": len(summary), "objects": summary},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_list_objects,
        name="nango_salesforce_list_objects",
        description="List all available Salesforce objects (Account, Contact, Opportunity, etc.).",
        args_schema=ListObjectsInput,
    )


def _make_get_record(client: NangoProxyClient) -> StructuredTool:

    async def _get_record(
        object_name: str = "",
        record_id: str = "",
        fields: Optional[list[str]] = None,
    ) -> str:
        params: dict[str, Any] | None = None
        if fields:
            params = {"fields": ",".join(fields)}
        result = await client.get(
            f"{_SF_BASE}/sobjects/{object_name}/{record_id}",
            params=params,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_get_record,
        name="nango_salesforce_get_record",
        description="Get a single Salesforce record by object type and record ID.",
        args_schema=GetRecordInput,
    )


def _make_create_record(client: NangoProxyClient) -> StructuredTool:

    async def _create_record(
        object_name: str = "",
        record_data: Optional[dict[str, Any]] = None,
    ) -> str:
        result = await client.post(
            f"{_SF_BASE}/sobjects/{object_name}",
            json_body=record_data or {},
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_create_record,
        name="nango_salesforce_create",
        description=(
            "Create a new Salesforce record. Provide the object type and "
            "a dictionary of field values."
        ),
        args_schema=CreateRecordInput,
    )


def _make_update_record(client: NangoProxyClient) -> StructuredTool:

    async def _update_record(
        object_name: str = "",
        record_id: str = "",
        record_data: Optional[dict[str, Any]] = None,
    ) -> str:
        await client.patch(
            f"{_SF_BASE}/sobjects/{object_name}/{record_id}",
            json_body=record_data or {},
        )
        return json.dumps(
            {"success": True, "id": record_id, "object": object_name},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_update_record,
        name="nango_salesforce_update",
        description=(
            "Update an existing Salesforce record. Provide the object type, "
            "record ID, and the fields to update."
        ),
        args_schema=UpdateRecordInput,
    )


def _make_delete_record(client: NangoProxyClient) -> StructuredTool:

    async def _delete_record(
        object_name: str = "",
        record_id: str = "",
    ) -> str:
        await client.delete(
            f"{_SF_BASE}/sobjects/{object_name}/{record_id}",
        )
        return json.dumps(
            {"success": True, "id": record_id, "object": object_name},
            indent=2,
        )

    return StructuredTool.from_function(
        coroutine=_delete_record,
        name="nango_salesforce_delete",
        description="Delete a Salesforce record by object type and record ID.",
        args_schema=DeleteRecordInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_salesforce_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Salesforce CRM tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        _make_query(client),
        _make_describe_object(client),
        _make_list_objects(client),
        _make_get_record(client),
        _make_create_record(client),
        _make_update_record(client),
        _make_delete_record(client),
    ]
