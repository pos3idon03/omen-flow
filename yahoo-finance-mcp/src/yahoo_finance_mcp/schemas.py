"""Pydantic input schemas for Yahoo Finance MCP tools."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StockSymbolInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol (e.g. 'AAPL', 'GOOGL')")


class HistoricalDataInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    period: str = Field(
        default="1mo",
        description=(
            "Time period: 1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, 10y, ytd, max"
        ),
    )
    interval: str = Field(
        default="1d",
        description=(
            "Data interval: 1m, 2m, 5m, 15m, 30m, 60m, 90m, 1h, 1d, 5d, 1wk, 1mo, 3mo"
        ),
    )


class FinancialsInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    quarterly: bool = Field(
        default=False,
        description="Return quarterly data when True, annual data when False",
    )


class NewsInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    count: int = Field(default=10, ge=1, le=50, description="Number of articles to return")


class SearchStocksInput(BaseModel):
    query: str = Field(..., description="Search query (company name or ticker symbol)")
    limit: int = Field(default=10, ge=1, le=50, description="Maximum results to return")


class MultipleQuotesInput(BaseModel):
    symbols: list[str] = Field(..., description="List of stock ticker symbols")


class ComparePeersInput(BaseModel):
    symbol: str = Field(..., description="Primary stock ticker symbol")
    peer_symbols: list[str] = Field(
        ...,
        description="List of peer/competitor ticker symbols to compare against",
    )


class SectorPerformanceInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    period: str = Field(
        default="1y",
        description="Comparison period: 1mo, 3mo, 6mo, 1y, 2y, 5y",
    )


class TechnicalSummaryInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    period: str = Field(
        default="1y",
        description="History window used to compute indicators (e.g. '1y', '2y')",
    )


class VolatilityInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
    period: str = Field(
        default="1y",
        description="History window for historical volatility calculation",
    )


class OptionsSummaryInput(BaseModel):
    symbol: str = Field(..., description="Stock ticker symbol")
