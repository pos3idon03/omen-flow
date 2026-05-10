"""MCP server exposing AADE myDATA API tools."""

from __future__ import annotations

import json
import logging
import os
from typing import Optional

from fastmcp.server.dependencies import get_http_headers
from mcp.server.fastmcp import FastMCP

from mydata_mcp.models import Invoice
from mydata_mcp.mydata_client import MyDataClient
from mydata_mcp.xml_builder import build_invoices_xml

logger = logging.getLogger(__name__)

mcp = FastMCP(
    "mydata-gov",
    host=os.environ.get("FASTMCP_HOST", "0.0.0.0"),
    port=int(os.environ.get("FASTMCP_PORT", "8022")),
    instructions=(
        "AADE myDATA MCP Server for Greek electronic invoicing. "
        "Provides tools to query income/expenses and submit/cancel invoices."
    ),
)


def _get_client() -> MyDataClient:
    """Build a MyDataClient from per-request HTTP headers."""
    headers = get_http_headers(include_all=True)
    user_id = headers.get("x-mydata-user-id", "")
    subscription_key = headers.get("x-mydata-subscription-key", "")
    if not user_id or not subscription_key:
        raise ValueError(
            "Missing myDATA credentials. Provide x-mydata-user-id and "
            "x-mydata-subscription-key headers."
        )
    return MyDataClient(user_id=user_id, subscription_key=subscription_key)


@mcp.tool()
async def request_my_income(
    date_from: str,
    date_to: str,
    counter_vat_number: Optional[str] = None,
    entity_vat_number: Optional[str] = None,
    inv_type: Optional[str] = None,
    next_partition_key: Optional[str] = None,
    next_row_key: Optional[str] = None,
) -> str:
    """Retrieve income records from AADE myDATA for a date range.

    Args:
        date_from: Start date in dd/MM/yyyy format (required).
        date_to: End date in dd/MM/yyyy format (required).
        counter_vat_number: Optional counterparty VAT number filter.
        entity_vat_number: Optional entity VAT number (for third-party queries).
        inv_type: Optional invoice type code filter.
        next_partition_key: Pagination token from a previous response.
        next_row_key: Pagination token from a previous response.

    Returns:
        JSON string with a list of income records.
    """
    client = _get_client()
    records = await client.request_my_income(
        date_from=date_from,
        date_to=date_to,
        counter_vat_number=counter_vat_number,
        entity_vat_number=entity_vat_number,
        inv_type=inv_type,
        next_partition_key=next_partition_key,
        next_row_key=next_row_key,
    )
    return json.dumps(records, ensure_ascii=False, default=str)


@mcp.tool()
async def request_my_expenses(
    date_from: str,
    date_to: str,
    counter_vat_number: Optional[str] = None,
    entity_vat_number: Optional[str] = None,
    inv_type: Optional[str] = None,
    next_partition_key: Optional[str] = None,
    next_row_key: Optional[str] = None,
) -> str:
    """Retrieve expense records from AADE myDATA for a date range.

    Args:
        date_from: Start date in dd/MM/yyyy format (required).
        date_to: End date in dd/MM/yyyy format (required).
        counter_vat_number: Optional counterparty VAT number filter.
        entity_vat_number: Optional entity VAT number (for third-party queries).
        inv_type: Optional invoice type code filter.
        next_partition_key: Pagination token from a previous response.
        next_row_key: Pagination token from a previous response.

    Returns:
        JSON string with a list of expense records.
    """
    client = _get_client()
    records = await client.request_my_expenses(
        date_from=date_from,
        date_to=date_to,
        counter_vat_number=counter_vat_number,
        entity_vat_number=entity_vat_number,
        inv_type=inv_type,
        next_partition_key=next_partition_key,
        next_row_key=next_row_key,
    )
    return json.dumps(records, ensure_ascii=False, default=str)


@mcp.tool()
async def send_invoices(invoices_json: str) -> str:
    """Submit one or more invoices to AADE myDATA.

    Args:
        invoices_json: A JSON string representing a list of invoice objects.
            Each invoice must include: invoiceHeader (series, aa, issueDate,
            invoiceType), invoiceDetails (list of line items with lineNumber,
            netValue, vatCategory, vatAmount), and invoiceSummary (totalNetValue,
            totalVatAmount, totalGrossValue). Optional: issuer, counterpart,
            paymentMethods.

    Returns:
        JSON string with submission results (statusCode, invoiceMark, invoiceUid,
        or errors for each invoice).
    """
    client = _get_client()
    raw_invoices = json.loads(invoices_json)
    if isinstance(raw_invoices, dict):
        raw_invoices = [raw_invoices]

    invoices = [Invoice.model_validate(inv) for inv in raw_invoices]
    xml_body = build_invoices_xml(invoices)

    results = await client.send_invoices(xml_body)
    return json.dumps(results, ensure_ascii=False, default=str)


@mcp.tool()
async def cancel_invoice(
    mark: int,
    entity_vat_number: Optional[str] = None,
) -> str:
    """Cancel a previously submitted invoice on AADE myDATA.

    Args:
        mark: The unique MARK number of the invoice to cancel.
        entity_vat_number: Optional VAT number of the issuing entity
            (required only when cancelling on behalf of a third party).

    Returns:
        JSON string with cancellation result (cancellationMark on success,
        or errors on failure).
    """
    client = _get_client()
    results = await client.cancel_invoice(
        mark=mark,
        entity_vat_number=entity_vat_number,
    )
    return json.dumps(results, ensure_ascii=False, default=str)
