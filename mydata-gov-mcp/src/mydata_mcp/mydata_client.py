"""HTTP client for the AADE myDATA REST API."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET

import defusedxml.ElementTree as DefusedET
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

# Test environment (active)
BASE_URL = "https://mydataapidev.aade.gr"

# Production environment (uncomment to switch)
# BASE_URL = "https://mydatapi.aade.gr/myDATA"

REQUEST_TIMEOUT = 30.0


def _parse_xml_safe(text: str) -> ET.Element:
    """Parse XML text, stripping BOM and whitespace.

    Uses defusedxml to prevent XXE and billion-laughs attacks.
    """
    cleaned = text.strip().lstrip("\ufeff")
    return DefusedET.fromstring(cleaned)


def _find_all_ns(root: ET.Element, tag: str) -> list[ET.Element]:
    """Find all elements matching a local tag name regardless of namespace."""
    return [el for el in root.iter() if el.tag.rpartition("}")[2] == tag]


def _element_text(element: ET.Element, tag: str) -> str | None:
    """Get text of a child element by local tag name."""
    for child in element:
        if child.tag.rpartition("}")[2] == tag:
            return child.text
    return None


def _parse_income_expense_response(xml_text: str) -> list[dict[str, Any]]:
    """Parse RequestedBookInfo XML into a list of record dicts."""
    root = _parse_xml_safe(xml_text)
    records: list[dict[str, Any]] = []
    continuation = {}

    for token_el in _find_all_ns(root, "continuationToken"):
        npk = _element_text(token_el, "nextPartitionKey")
        nrk = _element_text(token_el, "nextRowKey")
        if npk:
            continuation["nextPartitionKey"] = npk
        if nrk:
            continuation["nextRowKey"] = nrk

    field_map = {
        "counterVatNumber": str,
        "issueDate": str,
        "invType": str,
        "selfpricing": lambda v: v.lower() == "true" if v else None,
        "invoiceDetailType": lambda v: int(v) if v else None,
        "netValue": lambda v: float(v) if v else None,
        "vatAmount": lambda v: float(v) if v else None,
        "withheldAmount": lambda v: float(v) if v else None,
        "otherTaxesAmount": lambda v: float(v) if v else None,
        "stampDutyAmount": lambda v: float(v) if v else None,
        "feesAmount": lambda v: float(v) if v else None,
        "deductionsAmount": lambda v: float(v) if v else None,
        "thirdPartyAmount": lambda v: float(v) if v else None,
        "grossValue": lambda v: float(v) if v else None,
        "count": lambda v: int(v) if v else 0,
        "minMark": str,
        "maxMark": str,
    }

    for book_info in _find_all_ns(root, "bookInfo"):
        record: dict[str, Any] = {}
        for field_name, converter in field_map.items():
            raw = _element_text(book_info, field_name)
            if raw is not None:
                record[field_name] = converter(raw) if callable(converter) and converter is not str else raw
            elif converter is not str:
                record[field_name] = None
        records.append(record)

    if continuation:
        records.append({"_continuation": continuation})

    return records


def _parse_response_doc(xml_text: str) -> list[dict[str, Any]]:
    """Parse ResponseDoc XML from SendInvoices / CancelInvoice."""
    root = _parse_xml_safe(xml_text)
    results: list[dict[str, Any]] = []

    for resp_el in _find_all_ns(root, "response"):
        item: dict[str, Any] = {}

        for field in ("index", "invoiceMark", "classificationMark", "cancellationMark"):
            val = _element_text(resp_el, field)
            if val is not None:
                item[field] = int(val)

        for field in ("statusCode", "invoiceUid", "authenticationCode", "qrUrl"):
            val = _element_text(resp_el, field)
            if val is not None:
                item[field] = val

        errors = []
        for err_el in _find_all_ns(resp_el, "error"):
            err = {}
            msg = _element_text(err_el, "message")
            code = _element_text(err_el, "code")
            if msg:
                err["message"] = msg
            if code:
                err["code"] = code
            if err:
                errors.append(err)
        if errors:
            item["errors"] = errors

        results.append(item)

    return results


class MyDataClient:
    """Async HTTP client for the AADE myDATA REST API."""

    def __init__(
        self,
        user_id: str,
        subscription_key: str,
        base_url: str = BASE_URL,
    ) -> None:
        self.user_id = user_id
        self.subscription_key = subscription_key
        self.base_url = base_url.rstrip("/")

    def _auth_headers(self) -> dict[str, str]:
        return {
            "aade-user-id": self.user_id,
            "ocp-apim-subscription-key": self.subscription_key,
        }

    async def request_my_income(
        self,
        date_from: str,
        date_to: str,
        counter_vat_number: Optional[str] = None,
        entity_vat_number: Optional[str] = None,
        inv_type: Optional[str] = None,
        next_partition_key: Optional[str] = None,
        next_row_key: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """GET /RequestMyIncome -- fetch income records for a date range."""
        params: dict[str, str] = {
            "dateFrom": date_from,
            "dateTo": date_to,
        }
        if counter_vat_number:
            params["counterVatNumber"] = counter_vat_number
        if entity_vat_number:
            params["entityVatNumber"] = entity_vat_number
        if inv_type:
            params["invType"] = inv_type
        if next_partition_key:
            params["nextPartitionKey"] = next_partition_key
        if next_row_key:
            params["nextRowKey"] = next_row_key

        url = f"{self.base_url}/RequestMyIncome"
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(url, headers=self._auth_headers(), params=params)
            resp.raise_for_status()
            return _parse_income_expense_response(resp.text)

    async def request_my_expenses(
        self,
        date_from: str,
        date_to: str,
        counter_vat_number: Optional[str] = None,
        entity_vat_number: Optional[str] = None,
        inv_type: Optional[str] = None,
        next_partition_key: Optional[str] = None,
        next_row_key: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """GET /RequestMyExpenses -- fetch expense records for a date range."""
        params: dict[str, str] = {
            "dateFrom": date_from,
            "dateTo": date_to,
        }
        if counter_vat_number:
            params["counterVatNumber"] = counter_vat_number
        if entity_vat_number:
            params["entityVatNumber"] = entity_vat_number
        if inv_type:
            params["invType"] = inv_type
        if next_partition_key:
            params["nextPartitionKey"] = next_partition_key
        if next_row_key:
            params["nextRowKey"] = next_row_key

        url = f"{self.base_url}/RequestMyExpenses"
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(url, headers=self._auth_headers(), params=params)
            resp.raise_for_status()
            return _parse_income_expense_response(resp.text)

    async def send_invoices(self, xml_body: str) -> list[dict[str, Any]]:
        """POST /SendInvoices -- submit invoices as XML."""
        url = f"{self.base_url}/SendInvoices"
        headers = {
            **self._auth_headers(),
            "Content-Type": "application/xml",
        }
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.post(url, headers=headers, content=xml_body)
            resp.raise_for_status()
            return _parse_response_doc(resp.text)

    async def cancel_invoice(
        self,
        mark: int,
        entity_vat_number: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """POST /CancelInvoice -- cancel an invoice by its MARK."""
        params: dict[str, str] = {"mark": str(mark)}
        if entity_vat_number:
            params["entityVatNumber"] = entity_vat_number

        url = f"{self.base_url}/CancelInvoice"
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.post(url, headers=self._auth_headers(), params=params)
            resp.raise_for_status()
            return _parse_response_doc(resp.text)
