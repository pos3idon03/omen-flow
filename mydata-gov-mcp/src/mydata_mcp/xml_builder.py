"""Build XML documents for the AADE myDATA SendInvoices endpoint."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mydata_mcp.models import Invoice

NS_INV = "http://www.aade.gr/myDATA/invoice/v1.0"
NS_ICLS = "https://www.aade.gr/myDATA/incomeClassificaton/v1.0"
NS_ECLS = "https://www.aade.gr/myDATA/expensesClassificaton/v1.0"


def _register_namespaces() -> None:
    ET.register_namespace("", NS_INV)
    ET.register_namespace("icls", NS_ICLS)
    ET.register_namespace("ecls", NS_ECLS)


def _add_text_element(parent: ET.Element, tag: str, value: str | int | float | bool | None, ns: str = NS_INV) -> None:
    if value is None:
        return
    el = ET.SubElement(parent, f"{{{ns}}}{tag}")
    if isinstance(value, bool):
        el.text = "true" if value else "false"
    else:
        el.text = str(value)


def _build_party(parent: ET.Element, tag: str, party) -> None:
    if party is None:
        return
    el = ET.SubElement(parent, f"{{{NS_INV}}}{tag}")
    _add_text_element(el, "vatNumber", party.vatNumber)
    _add_text_element(el, "country", party.country)
    _add_text_element(el, "branch", party.branch)
    if party.name:
        _add_text_element(el, "name", party.name)
    if party.address:
        addr_el = ET.SubElement(el, f"{{{NS_INV}}}address")
        if party.address.street:
            _add_text_element(addr_el, "street", party.address.street)
        if party.address.number:
            _add_text_element(addr_el, "number", party.address.number)
        _add_text_element(addr_el, "postalCode", party.address.postalCode)
        _add_text_element(addr_el, "city", party.address.city)


def _build_payment_methods(parent: ET.Element, methods: list | None) -> None:
    if not methods:
        return
    container = ET.SubElement(parent, f"{{{NS_INV}}}paymentMethods")
    for pm in methods:
        detail_el = ET.SubElement(container, f"{{{NS_INV}}}paymentMethodDetails")
        _add_text_element(detail_el, "type", pm.type)
        _add_text_element(detail_el, "amount", f"{pm.amount:.2f}")
        if pm.paymentMethodInfo:
            _add_text_element(detail_el, "paymentMethodInfo", pm.paymentMethodInfo)


def _build_income_classifications(parent: ET.Element, classifications: list | None) -> None:
    if not classifications:
        return
    for cls in classifications:
        cls_el = ET.SubElement(parent, f"{{{NS_INV}}}incomeClassification")
        if cls.classificationType:
            _add_text_element(cls_el, "classificationType", cls.classificationType, NS_ICLS)
        _add_text_element(cls_el, "classificationCategory", cls.classificationCategory, NS_ICLS)
        _add_text_element(cls_el, "amount", f"{cls.amount:.2f}", NS_ICLS)


def _build_expenses_classifications(parent: ET.Element, classifications: list | None) -> None:
    if not classifications:
        return
    for cls in classifications:
        cls_el = ET.SubElement(parent, f"{{{NS_INV}}}expensesClassification")
        if cls.classificationType:
            _add_text_element(cls_el, "classificationType", cls.classificationType, NS_ECLS)
        if cls.classificationCategory:
            _add_text_element(cls_el, "classificationCategory", cls.classificationCategory, NS_ECLS)
        _add_text_element(cls_el, "amount", f"{cls.amount:.2f}", NS_ECLS)
        if cls.vatAmount is not None:
            _add_text_element(cls_el, "vatAmount", f"{cls.vatAmount:.2f}", NS_ECLS)
        if cls.vatCategory is not None:
            _add_text_element(cls_el, "vatCategory", cls.vatCategory, NS_ECLS)


def _build_invoice_header(parent: ET.Element, header) -> None:
    hdr_el = ET.SubElement(parent, f"{{{NS_INV}}}invoiceHeader")
    _add_text_element(hdr_el, "series", header.series)
    _add_text_element(hdr_el, "aa", header.aa)
    _add_text_element(hdr_el, "issueDate", header.issueDate)
    _add_text_element(hdr_el, "invoiceType", header.invoiceType)
    _add_text_element(hdr_el, "currency", header.currency)
    if header.selfPricing is not None:
        _add_text_element(hdr_el, "selfPricing", header.selfPricing)
    if header.correlatedInvoices:
        for mark in header.correlatedInvoices:
            _add_text_element(hdr_el, "correlatedInvoices", mark)
    if header.movePurpose is not None:
        _add_text_element(hdr_el, "movePurpose", header.movePurpose)


def _build_invoice_details(parent: ET.Element, rows: list) -> None:
    for row in rows:
        row_el = ET.SubElement(parent, f"{{{NS_INV}}}invoiceDetails")
        _add_text_element(row_el, "lineNumber", row.lineNumber)
        if row.quantity is not None:
            _add_text_element(row_el, "quantity", row.quantity)
        if row.measurementUnit is not None:
            _add_text_element(row_el, "measurementUnit", row.measurementUnit)
        if row.invoiceDetailType is not None:
            _add_text_element(row_el, "invoiceDetailType", row.invoiceDetailType)
        _add_text_element(row_el, "netValue", f"{row.netValue:.2f}")
        _add_text_element(row_el, "vatCategory", row.vatCategory)
        _add_text_element(row_el, "vatAmount", f"{row.vatAmount:.2f}")
        if row.withheldAmount:
            _add_text_element(row_el, "withheldAmount", f"{row.withheldAmount:.2f}")
        if row.feesAmount:
            _add_text_element(row_el, "feesAmount", f"{row.feesAmount:.2f}")
        if row.stampDutyAmount:
            _add_text_element(row_el, "stampDutyAmount", f"{row.stampDutyAmount:.2f}")
        if row.otherTaxesAmount:
            _add_text_element(row_el, "otherTaxesAmount", f"{row.otherTaxesAmount:.2f}")
        if row.deductionsAmount:
            _add_text_element(row_el, "deductionsAmount", f"{row.deductionsAmount:.2f}")
        _build_income_classifications(row_el, row.incomeClassification)
        _build_expenses_classifications(row_el, row.expensesClassification)


def _build_invoice_summary(parent: ET.Element, summary) -> None:
    sum_el = ET.SubElement(parent, f"{{{NS_INV}}}invoiceSummary")
    _add_text_element(sum_el, "totalNetValue", f"{summary.totalNetValue:.2f}")
    _add_text_element(sum_el, "totalVatAmount", f"{summary.totalVatAmount:.2f}")
    _add_text_element(sum_el, "totalWithheldAmount", f"{summary.totalWithheldAmount:.2f}")
    _add_text_element(sum_el, "totalFeesAmount", f"{summary.totalFeesAmount:.2f}")
    _add_text_element(sum_el, "totalStampDutyAmount", f"{summary.totalStampDutyAmount:.2f}")
    _add_text_element(sum_el, "totalOtherTaxesAmount", f"{summary.totalOtherTaxesAmount:.2f}")
    _add_text_element(sum_el, "totalDeductionsAmount", f"{summary.totalDeductionsAmount:.2f}")
    _add_text_element(sum_el, "totalGrossValue", f"{summary.totalGrossValue:.2f}")
    _build_income_classifications(sum_el, summary.incomeClassification)
    _build_expenses_classifications(sum_el, summary.expensesClassification)


def build_invoices_xml(invoices: list[Invoice]) -> str:
    """Build the InvoicesDoc XML body for SendInvoices.

    Returns an XML string with proper AADE namespaces.
    """
    _register_namespaces()

    root = ET.Element(f"{{{NS_INV}}}InvoicesDoc")

    for inv in invoices:
        inv_el = ET.SubElement(root, f"{{{NS_INV}}}invoice")

        _build_party(inv_el, "issuer", inv.issuer)
        _build_party(inv_el, "counterpart", inv.counterpart)
        _build_invoice_header(inv_el, inv.invoiceHeader)
        _build_payment_methods(inv_el, inv.paymentMethods)
        _build_invoice_details(inv_el, inv.invoiceDetails)
        _build_invoice_summary(inv_el, inv.invoiceSummary)

    return ET.tostring(root, encoding="unicode", xml_declaration=True)
