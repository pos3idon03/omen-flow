"""Pydantic models for myDATA invoice entities and API responses."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class InvoiceAddress(BaseModel):
    street: Optional[str] = None
    number: Optional[str] = None
    postalCode: str
    city: str


class InvoiceParty(BaseModel):
    vatNumber: str
    country: str
    branch: int = 0
    name: Optional[str] = None
    address: Optional[InvoiceAddress] = None


class InvoiceHeader(BaseModel):
    series: str
    aa: str
    issueDate: str = Field(description="Date in YYYY-MM-DD format")
    invoiceType: str = Field(description="Invoice type code, e.g. '1.1', '2.1'")
    currency: str = "EUR"
    selfPricing: Optional[bool] = None
    correlatedInvoices: Optional[list[int]] = None
    movePurpose: Optional[int] = None


class IncomeClassification(BaseModel):
    classificationType: Optional[str] = None
    classificationCategory: str
    amount: float


class ExpensesClassification(BaseModel):
    classificationType: Optional[str] = None
    classificationCategory: Optional[str] = None
    amount: float
    vatAmount: Optional[float] = None
    vatCategory: Optional[int] = None


class InvoiceRow(BaseModel):
    lineNumber: int
    netValue: float
    vatCategory: int
    vatAmount: float
    quantity: Optional[float] = None
    measurementUnit: Optional[int] = None
    invoiceDetailType: Optional[int] = None
    withheldAmount: Optional[float] = 0.0
    feesAmount: Optional[float] = 0.0
    stampDutyAmount: Optional[float] = 0.0
    otherTaxesAmount: Optional[float] = 0.0
    deductionsAmount: Optional[float] = 0.0
    incomeClassification: Optional[list[IncomeClassification]] = None
    expensesClassification: Optional[list[ExpensesClassification]] = None


class PaymentMethodDetail(BaseModel):
    type: int = Field(ge=1, le=7, description="Payment type: 1-5 standard, 7=POS")
    amount: float
    paymentMethodInfo: Optional[str] = None


class InvoiceSummary(BaseModel):
    totalNetValue: float
    totalVatAmount: float
    totalWithheldAmount: float = 0.0
    totalFeesAmount: float = 0.0
    totalStampDutyAmount: float = 0.0
    totalOtherTaxesAmount: float = 0.0
    totalDeductionsAmount: float = 0.0
    totalGrossValue: float
    incomeClassification: Optional[list[IncomeClassification]] = None
    expensesClassification: Optional[list[ExpensesClassification]] = None


class Invoice(BaseModel):
    issuer: Optional[InvoiceParty] = None
    counterpart: Optional[InvoiceParty] = None
    paymentMethods: Optional[list[PaymentMethodDetail]] = None
    invoiceHeader: InvoiceHeader
    invoiceDetails: list[InvoiceRow]
    invoiceSummary: InvoiceSummary


class IncomeExpenseRecord(BaseModel):
    """A single row from RequestMyIncome / RequestMyExpenses response."""

    counterVatNumber: Optional[str] = None
    issueDate: str
    invType: str
    selfpricing: Optional[bool] = None
    invoiceDetailType: Optional[int] = None
    netValue: Optional[float] = None
    vatAmount: Optional[float] = None
    withheldAmount: Optional[float] = None
    otherTaxesAmount: Optional[float] = None
    stampDutyAmount: Optional[float] = None
    feesAmount: Optional[float] = None
    deductionsAmount: Optional[float] = None
    thirdPartyAmount: Optional[float] = None
    grossValue: Optional[float] = None
    count: int = 0
    minMark: Optional[str] = None
    maxMark: Optional[str] = None


class ResponseItem(BaseModel):
    """A single response entry from SendInvoices / CancelInvoice."""

    index: Optional[int] = None
    statusCode: str
    invoiceUid: Optional[str] = None
    invoiceMark: Optional[int] = None
    classificationMark: Optional[int] = None
    authenticationCode: Optional[str] = None
    cancellationMark: Optional[int] = None
    qrUrl: Optional[str] = None
    errors: Optional[list[dict]] = None
