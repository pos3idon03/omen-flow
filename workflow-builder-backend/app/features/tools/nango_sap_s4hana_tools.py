"""SAP S/4HANA Cloud OData tools backed by Nango proxy.

Each tool wraps an SAP S/4HANA Cloud OData V2 API endpoint, routing the call
through the Nango proxy so that Basic Auth credential management is handled
entirely by Nango.
"""

import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "sap-odata-basic"

_ODATA_BASE = "sap/opu/odata/sap"
_BP_SERVICE = f"{_ODATA_BASE}/API_BUSINESS_PARTNER"
_SO_SERVICE = f"{_ODATA_BASE}/API_SALES_ORDER_SRV"
_PO_SERVICE = f"{_ODATA_BASE}/API_PURCHASEORDER_PROCESS_SRV"
_PRODUCT_SERVICE = f"{_ODATA_BASE}/API_PRODUCT_SRV"

_ODATA_JSON_HEADERS = {"Accept": "application/json"}


def _extract_results(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract results from OData V2 response envelope (d.results or d)."""
    d = data.get("d", data)
    if isinstance(d, dict) and "results" in d:
        return d["results"]
    if isinstance(d, list):
        return d
    return [d] if d else []


def _extract_single(data: dict[str, Any]) -> dict[str, Any]:
    """Extract a single entity from OData V2 response envelope."""
    d = data.get("d", data)
    if isinstance(d, dict) and "results" in d:
        results = d["results"]
        return results[0] if results else {}
    return d if isinstance(d, dict) else {}


def _odata_list_params(
    top: int = 20,
    skip: int = 0,
    filter_expr: Optional[str] = None,
    select: Optional[str] = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"$top": top, "$skip": skip, "$format": "json"}
    if filter_expr:
        params["$filter"] = filter_expr
    if select:
        params["$select"] = select
    return params


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

class ListBusinessPartnersInput(BaseModel):
    top: int = Field(default=20, description="Max records to return (1-100)")
    skip: int = Field(default=0, description="Number of records to skip for pagination")
    filter_expr: Optional[str] = Field(
        default=None,
        description="OData $filter expression, e.g. \"BusinessPartnerCategory eq '1'\"",
    )
    select: Optional[str] = Field(
        default=None,
        description="Comma-separated fields to return, e.g. 'BusinessPartner,BusinessPartnerFullName'",
    )


class GetBusinessPartnerInput(BaseModel):
    business_partner_id: str = Field(
        ..., description="Business Partner number, e.g. '1000000'"
    )


class CreateBusinessPartnerInput(BaseModel):
    data: dict[str, Any] = Field(
        ...,
        description=(
            "Field values for the new Business Partner, e.g. "
            "{'BusinessPartnerCategory': '1', 'BusinessPartnerFullName': 'Acme Corp'}"
        ),
    )


class UpdateBusinessPartnerInput(BaseModel):
    business_partner_id: str = Field(..., description="Business Partner number")
    data: dict[str, Any] = Field(
        ...,
        description="Fields to update, e.g. {'BusinessPartnerFullName': 'New Name'}",
    )


class ListSalesOrdersInput(BaseModel):
    top: int = Field(default=20, description="Max records to return (1-100)")
    skip: int = Field(default=0, description="Number of records to skip")
    filter_expr: Optional[str] = Field(
        default=None,
        description="OData $filter expression, e.g. \"SalesOrderType eq 'OR'\"",
    )
    select: Optional[str] = Field(
        default=None,
        description="Comma-separated fields, e.g. 'SalesOrder,SoldToParty,TotalNetAmount'",
    )


class GetSalesOrderInput(BaseModel):
    sales_order: str = Field(..., description="Sales Order number, e.g. '500000001'")


class CreateSalesOrderInput(BaseModel):
    data: dict[str, Any] = Field(
        ...,
        description=(
            "Field values for the new Sales Order, e.g. "
            "{'SalesOrderType': 'OR', 'SoldToParty': '1000000', "
            "'to_Item': [{'Material': 'TG11', 'RequestedQuantity': '10'}]}"
        ),
    )


class ListPurchaseOrdersInput(BaseModel):
    top: int = Field(default=20, description="Max records to return (1-100)")
    skip: int = Field(default=0, description="Number of records to skip")
    filter_expr: Optional[str] = Field(
        default=None,
        description="OData $filter expression, e.g. \"PurchaseOrderType eq 'NB'\"",
    )
    select: Optional[str] = Field(
        default=None,
        description="Comma-separated fields, e.g. 'PurchaseOrder,Supplier,PurchasingOrganization'",
    )


class GetPurchaseOrderInput(BaseModel):
    purchase_order: str = Field(
        ..., description="Purchase Order number, e.g. '4500000001'"
    )


class CreatePurchaseOrderInput(BaseModel):
    data: dict[str, Any] = Field(
        ...,
        description=(
            "Field values for the new Purchase Order, e.g. "
            "{'PurchaseOrderType': 'NB', 'Supplier': '1000000', "
            "'PurchasingOrganization': '1010'}"
        ),
    )


class ListProductsInput(BaseModel):
    top: int = Field(default=20, description="Max records to return (1-100)")
    skip: int = Field(default=0, description="Number of records to skip")
    filter_expr: Optional[str] = Field(
        default=None,
        description="OData $filter expression, e.g. \"ProductType eq 'FERT'\"",
    )
    select: Optional[str] = Field(
        default=None,
        description="Comma-separated fields, e.g. 'Product,ProductType,ProductGroup'",
    )


class GetProductInput(BaseModel):
    product: str = Field(..., description="Product/Material number, e.g. 'TG11'")


class ODataQueryInput(BaseModel):
    service_path: str = Field(
        ...,
        description=(
            "Full OData service path after the SAP base URL, e.g. "
            "'API_BUSINESS_PARTNER/A_BusinessPartner' or "
            "'API_SALES_ORDER_SRV/A_SalesOrder'"
        ),
    )
    top: int = Field(default=20, description="Max records to return")
    skip: int = Field(default=0, description="Number of records to skip")
    filter_expr: Optional[str] = Field(
        default=None, description="OData $filter expression"
    )
    select: Optional[str] = Field(
        default=None, description="Comma-separated fields to return"
    )
    expand: Optional[str] = Field(
        default=None,
        description="Navigation properties to expand, e.g. 'to_Item'",
    )


# ---------------------------------------------------------------------------
# Tool implementations — Business Partners
# ---------------------------------------------------------------------------

def _make_list_business_partners(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        top: int = 20,
        skip: int = 0,
        filter_expr: Optional[str] = None,
        select: Optional[str] = None,
    ) -> str:
        params = _odata_list_params(top, skip, filter_expr, select)
        result = await client.get(f"{_BP_SERVICE}/A_BusinessPartner", params=params)
        records = _extract_results(result)
        return json.dumps({"count": len(records), "results": records}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_list_business_partners",
        description=(
            "List SAP S/4HANA Business Partners. Supports pagination ($top/$skip) "
            "and OData $filter expressions."
        ),
        args_schema=ListBusinessPartnersInput,
    )


def _make_get_business_partner(client: NangoProxyClient) -> StructuredTool:
    async def _run(business_partner_id: str = "") -> str:
        result = await client.get(
            f"{_BP_SERVICE}/A_BusinessPartner('{business_partner_id}')",
            params={"$format": "json"},
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_get_business_partner",
        description="Get a single SAP Business Partner by ID.",
        args_schema=GetBusinessPartnerInput,
    )


def _make_create_business_partner(client: NangoProxyClient) -> StructuredTool:
    async def _run(data: Optional[dict[str, Any]] = None) -> str:
        result = await client.post(
            f"{_BP_SERVICE}/A_BusinessPartner", json_body=data or {}
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_create_business_partner",
        description="Create a new SAP Business Partner with the given field values.",
        args_schema=CreateBusinessPartnerInput,
    )


def _make_update_business_partner(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        business_partner_id: str = "",
        data: Optional[dict[str, Any]] = None,
    ) -> str:
        await client.patch(
            f"{_BP_SERVICE}/A_BusinessPartner('{business_partner_id}')",
            json_body=data or {},
        )
        return json.dumps(
            {"success": True, "BusinessPartner": business_partner_id}, indent=2
        )

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_update_business_partner",
        description="Update an existing SAP Business Partner by ID.",
        args_schema=UpdateBusinessPartnerInput,
    )


# ---------------------------------------------------------------------------
# Tool implementations — Sales Orders
# ---------------------------------------------------------------------------

def _make_list_sales_orders(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        top: int = 20,
        skip: int = 0,
        filter_expr: Optional[str] = None,
        select: Optional[str] = None,
    ) -> str:
        params = _odata_list_params(top, skip, filter_expr, select)
        result = await client.get(f"{_SO_SERVICE}/A_SalesOrder", params=params)
        records = _extract_results(result)
        return json.dumps({"count": len(records), "results": records}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_list_sales_orders",
        description=(
            "List SAP S/4HANA Sales Orders. Supports pagination and OData filtering."
        ),
        args_schema=ListSalesOrdersInput,
    )


def _make_get_sales_order(client: NangoProxyClient) -> StructuredTool:
    async def _run(sales_order: str = "") -> str:
        result = await client.get(
            f"{_SO_SERVICE}/A_SalesOrder('{sales_order}')",
            params={"$format": "json"},
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_get_sales_order",
        description="Get a single SAP Sales Order by number.",
        args_schema=GetSalesOrderInput,
    )


def _make_create_sales_order(client: NangoProxyClient) -> StructuredTool:
    async def _run(data: Optional[dict[str, Any]] = None) -> str:
        result = await client.post(
            f"{_SO_SERVICE}/A_SalesOrder", json_body=data or {}
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_create_sales_order",
        description=(
            "Create a new SAP Sales Order. Include 'to_Item' for line items."
        ),
        args_schema=CreateSalesOrderInput,
    )


# ---------------------------------------------------------------------------
# Tool implementations — Purchase Orders
# ---------------------------------------------------------------------------

def _make_list_purchase_orders(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        top: int = 20,
        skip: int = 0,
        filter_expr: Optional[str] = None,
        select: Optional[str] = None,
    ) -> str:
        params = _odata_list_params(top, skip, filter_expr, select)
        result = await client.get(f"{_PO_SERVICE}/A_PurchaseOrder", params=params)
        records = _extract_results(result)
        return json.dumps({"count": len(records), "results": records}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_list_purchase_orders",
        description=(
            "List SAP S/4HANA Purchase Orders. Supports pagination and OData filtering."
        ),
        args_schema=ListPurchaseOrdersInput,
    )


def _make_get_purchase_order(client: NangoProxyClient) -> StructuredTool:
    async def _run(purchase_order: str = "") -> str:
        result = await client.get(
            f"{_PO_SERVICE}/A_PurchaseOrder('{purchase_order}')",
            params={"$format": "json"},
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_get_purchase_order",
        description="Get a single SAP Purchase Order by number.",
        args_schema=GetPurchaseOrderInput,
    )


def _make_create_purchase_order(client: NangoProxyClient) -> StructuredTool:
    async def _run(data: Optional[dict[str, Any]] = None) -> str:
        result = await client.post(
            f"{_PO_SERVICE}/A_PurchaseOrder", json_body=data or {}
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_create_purchase_order",
        description="Create a new SAP Purchase Order with the given field values.",
        args_schema=CreatePurchaseOrderInput,
    )


# ---------------------------------------------------------------------------
# Tool implementations — Products / Materials
# ---------------------------------------------------------------------------

def _make_list_products(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        top: int = 20,
        skip: int = 0,
        filter_expr: Optional[str] = None,
        select: Optional[str] = None,
    ) -> str:
        params = _odata_list_params(top, skip, filter_expr, select)
        result = await client.get(f"{_PRODUCT_SERVICE}/A_Product", params=params)
        records = _extract_results(result)
        return json.dumps({"count": len(records), "results": records}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_list_products",
        description=(
            "List SAP S/4HANA Products/Materials. Supports pagination and OData filtering."
        ),
        args_schema=ListProductsInput,
    )


def _make_get_product(client: NangoProxyClient) -> StructuredTool:
    async def _run(product: str = "") -> str:
        result = await client.get(
            f"{_PRODUCT_SERVICE}/A_Product('{product}')",
            params={"$format": "json"},
        )
        return json.dumps(_extract_single(result), indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_get_product",
        description="Get a single SAP Product/Material by number.",
        args_schema=GetProductInput,
    )


# ---------------------------------------------------------------------------
# Tool implementations — Generic OData Query
# ---------------------------------------------------------------------------

def _make_odata_query(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        service_path: str = "",
        top: int = 20,
        skip: int = 0,
        filter_expr: Optional[str] = None,
        select: Optional[str] = None,
        expand: Optional[str] = None,
    ) -> str:
        params = _odata_list_params(top, skip, filter_expr, select)
        if expand:
            params["$expand"] = expand
        full_path = f"{_ODATA_BASE}/{service_path.lstrip('/')}"
        result = await client.get(full_path, params=params)
        records = _extract_results(result)
        return json.dumps({"count": len(records), "results": records}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_sap_odata_query",
        description=(
            "Execute a generic OData query against any SAP S/4HANA Cloud API. "
            "Provide the service path (e.g. 'API_BUSINESS_PARTNER/A_BusinessPartner') "
            "and optional OData query parameters ($filter, $select, $expand)."
        ),
        args_schema=ODataQueryInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_sap_s4hana_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed SAP S/4HANA Cloud OData tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(
        PROVIDER_CONFIG_KEY,
        connection_id=connection_id,
        extra_headers=_ODATA_JSON_HEADERS,
    )
    return [
        _make_list_business_partners(client),
        _make_get_business_partner(client),
        _make_create_business_partner(client),
        _make_update_business_partner(client),
        _make_list_sales_orders(client),
        _make_get_sales_order(client),
        _make_create_sales_order(client),
        _make_list_purchase_orders(client),
        _make_get_purchase_order(client),
        _make_create_purchase_order(client),
        _make_list_products(client),
        _make_get_product(client),
        _make_odata_query(client),
    ]
