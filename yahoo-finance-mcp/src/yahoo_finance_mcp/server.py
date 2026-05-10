"""FastMCP server exposing Yahoo Finance stock data tools.

Each tool delegates to ``finance_manager`` for all yfinance interactions,
keeping network I/O and data transformation cleanly separated from the
MCP protocol layer.
"""

from __future__ import annotations

import logging
from typing import Any

from mcp.server.fastmcp import FastMCP

from yahoo_finance_mcp import finance_manager
from yahoo_finance_mcp.schemas import (
    ComparePeersInput,
    FinancialsInput,
    HistoricalDataInput,
    MultipleQuotesInput,
    NewsInput,
    OptionsSummaryInput,
    SearchStocksInput,
    SectorPerformanceInput,
    StockSymbolInput,
    TechnicalSummaryInput,
    VolatilityInput,
)

_logger = logging.getLogger(__name__)

mcp = FastMCP("yahoo-finance-mcp")


@mcp.tool()
async def get_stock_info(symbol: str) -> dict[str, Any]:
    """Get comprehensive stock information including current price, market cap, and financial metrics.

    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'GOOGL').

    Returns:
        Stock information including price, market cap, P/E ratio, dividend yield,
        52-week range, volume, beta, and company details.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_stock_info(inp.symbol)


@mcp.tool()
async def get_historical_data(
    symbol: str,
    period: str = "1mo",
    interval: str = "1d",
) -> dict[str, Any]:
    """Retrieve historical stock price data with flexible time periods and intervals.

    Args:
        symbol: Stock ticker symbol.
        period: Time period — one of: 1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, 10y, ytd, max.
        interval: Data interval — one of: 1m, 2m, 5m, 15m, 30m, 60m, 90m, 1h, 1d, 5d, 1wk, 1mo, 3mo.

    Returns:
        Historical OHLCV data with dates and volume information.
    """
    inp = HistoricalDataInput(symbol=symbol, period=period, interval=interval)
    return finance_manager.get_historical_data(inp.symbol, inp.period, inp.interval)


@mcp.tool()
async def get_dividends(symbol: str) -> dict[str, Any]:
    """Get dividend payment history for a stock.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        List of dividend payments with dates and amounts.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_dividends(inp.symbol)


@mcp.tool()
async def get_splits(symbol: str) -> dict[str, Any]:
    """Retrieve stock split history.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        List of stock splits with dates and split ratios.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_splits(inp.symbol)


@mcp.tool()
async def get_financials(symbol: str, quarterly: bool = False) -> dict[str, Any]:
    """Get comprehensive financial statements.

    Args:
        symbol: Stock ticker symbol.
        quarterly: Return quarterly data when True, annual data when False.

    Returns:
        Income statement, balance sheet, and cash flow statement data.
    """
    inp = FinancialsInput(symbol=symbol, quarterly=quarterly)
    return finance_manager.get_financials(inp.symbol, inp.quarterly)


@mcp.tool()
async def get_earnings(symbol: str) -> dict[str, Any]:
    """Retrieve earnings data for analysis.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Annual and quarterly earnings data plus earnings trend.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_earnings(inp.symbol)


@mcp.tool()
async def get_news(symbol: str, count: int = 10) -> dict[str, Any]:
    """Get recent news articles related to a stock.

    Args:
        symbol: Stock ticker symbol.
        count: Number of articles to return (default: 10, max: 50).

    Returns:
        List of news articles with titles, links, publishers, and timestamps.
    """
    inp = NewsInput(symbol=symbol, count=count)
    return finance_manager.get_news(inp.symbol, inp.count)


@mcp.tool()
async def get_recommendations(symbol: str) -> dict[str, Any]:
    """Get analyst recommendations and ratings.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        List of analyst recommendations with firms, ratings, and actions.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_recommendations(inp.symbol)


@mcp.tool()
async def search_stocks(query: str, limit: int = 10) -> dict[str, Any]:
    """Search for stocks by company name or ticker symbol.

    Args:
        query: Search query (company name or ticker).
        limit: Maximum results to return (default: 10, max: 50).

    Returns:
        List of matching stocks with symbols, names, and exchange information.
    """
    inp = SearchStocksInput(query=query, limit=limit)
    return finance_manager.search_stocks(inp.query, inp.limit)


@mcp.tool()
async def get_multiple_quotes(symbols: list[str]) -> dict[str, Any]:
    """Get current quotes for multiple stocks simultaneously.

    Args:
        symbols: List of stock ticker symbols.

    Returns:
        Dictionary of stock quotes with current prices, changes, and basic metrics.
    """
    inp = MultipleQuotesInput(symbols=symbols)
    return finance_manager.get_multiple_quotes(inp.symbols)


# ---------------------------------------------------------------------------
# Fundamental Analysis & KPIs
# ---------------------------------------------------------------------------


@mcp.tool()
async def calculate_valuation_multiples(symbol: str) -> dict[str, Any]:
    """Calculate a comprehensive suite of valuation multiples for a stock.

    Answers "Is this stock cheap or expensive?" by returning P/E, P/B, PEG,
    EV/EBITDA, EV/Revenue, and Price-to-Sales in a single call.

    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL').

    Returns:
        Valuation multiples including EV/EBITDA, P/B, PEG, forward/trailing P/E,
        price-to-sales, enterprise value, and market cap.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.calculate_valuation_multiples(inp.symbol)


@mcp.tool()
async def get_profitability_metrics(symbol: str) -> dict[str, Any]:
    """Return profitability KPIs that show how efficiently a company converts revenue to profit.

    Answers "Is this a profitable business?" with ROE, ROA, and margin metrics.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Return on equity, return on assets, net profit margin, gross margin,
        operating margin, EBITDA margin, and absolute revenue/income figures.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_profitability_metrics(inp.symbol)


@mcp.tool()
async def assess_solvency(symbol: str) -> dict[str, Any]:
    """Assess a company's ability to meet its short- and long-term obligations.

    Answers "Can this company pay its bills?" with debt, liquidity, and coverage
    ratios plus a plain-language solvency signal.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Debt-to-equity ratio, current ratio, quick ratio, net debt, free cash flow,
        operating cash flow, and a solvency_summary signal.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.assess_solvency(inp.symbol)


@mcp.tool()
async def get_growth_rates(symbol: str) -> dict[str, Any]:
    """Calculate Year-over-Year revenue and net-income growth rates.

    Answers "Is this company growing?" by comparing the last two annual periods
    from the income statement.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        YoY revenue growth %, YoY net income growth %, and the underlying
        period-by-period values used in the calculation.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_growth_rates(inp.symbol)


# ---------------------------------------------------------------------------
# Comparative & Benchmarking
# ---------------------------------------------------------------------------


@mcp.tool()
async def compare_peers(symbol: str, peer_symbols: list[str]) -> dict[str, Any]:
    """Compare a stock against a list of peers on key valuation and profitability metrics.

    Answers "Is AAPL a better buy than MSFT?" by placing P/E, P/B, EV/EBITDA,
    dividend yield, beta, and ROE side by side.

    Args:
        symbol: Primary stock ticker symbol.
        peer_symbols: List of competitor/peer ticker symbols (e.g. ['MSFT', 'GOOGL']).

    Returns:
        Primary stock snapshot, peer snapshots, and a comparison_leaders dict
        showing which ticker has the most attractive value for each metric.
    """
    inp = ComparePeersInput(symbol=symbol, peer_symbols=peer_symbols)
    return finance_manager.compare_peers(inp.symbol, inp.peer_symbols)


@mcp.tool()
async def get_sector_performance(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Compare a stock's price return against its sector ETF benchmark.

    Answers "Is this stock beating its industry?" by computing the return of
    the stock and the matching SPDR Select Sector ETF over the chosen period.

    Args:
        symbol: Stock ticker symbol.
        period: Comparison window — one of: 1mo, 3mo, 6mo, 1y, 2y, 5y.

    Returns:
        Stock return %, sector ETF return %, outperformance %, and a signal
        ('outperforming sector' / 'underperforming sector').
    """
    inp = SectorPerformanceInput(symbol=symbol, period=period)
    return finance_manager.get_sector_performance(inp.symbol, inp.period)


# ---------------------------------------------------------------------------
# Technical & Momentum
# ---------------------------------------------------------------------------


@mcp.tool()
async def get_technical_summary(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Return key technical indicators: RSI, MACD, and 50/200-day moving averages.

    Answers "When should I buy?" by combining momentum (RSI, MACD) and trend
    (SMA crossovers) signals into a single response.

    Args:
        symbol: Stock ticker symbol.
        period: History window used to compute indicators (e.g. '1y', '2y').

    Returns:
        RSI-14 with overbought/oversold signal, MACD line/signal/histogram,
        SMA-50, SMA-200, trend signal (golden/death cross), and current price.
    """
    inp = TechnicalSummaryInput(symbol=symbol, period=period)
    return finance_manager.get_technical_summary(inp.symbol, inp.period)


@mcp.tool()
async def calculate_volatility(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Calculate beta and historical (realised) volatility for a stock.

    Answers "How risky is this stock?" with both market-relative beta and the
    annualised standard deviation of log-returns over the chosen window.

    Args:
        symbol: Stock ticker symbol.
        period: History window for volatility calculation (e.g. '1y').

    Returns:
        Beta, annualised historical volatility (%), daily std (%), and a
        risk_signal ('low risk' / 'moderate risk' / 'high risk').
    """
    inp = VolatilityInput(symbol=symbol, period=period)
    return finance_manager.calculate_volatility(inp.symbol, inp.period)


# ---------------------------------------------------------------------------
# Advanced Intent Tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def get_insider_institutional_sentiment(symbol: str) -> dict[str, Any]:
    """Return insider ownership and top institutional holder data.

    Answers "Who owns this stock and do they believe in it?" — high
    institutional ownership signals large-cap stability; recent insider buys
    can indicate management confidence.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Major-holder breakdown (% insiders / % institutions), top-10
        institutional holders with share counts, recent insider transactions,
        and a sentiment_signal.
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.get_insider_institutional_sentiment(inp.symbol)


@mcp.tool()
async def summarize_earnings_trend(symbol: str) -> dict[str, Any]:
    """Summarise the last four quarters of EPS surprises.

    Answers "Does this company beat earnings?" by comparing actual EPS against
    analyst estimates for each of the last four quarters.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Per-quarter actual EPS, estimated EPS, surprise %, beat/miss flag,
        aggregate beat/miss counts, average surprise %, and a trend_signal
        ('consistent beater' / 'more beats than misses' / etc.).
    """
    inp = StockSymbolInput(symbol=symbol)
    return finance_manager.summarize_earnings_trend(inp.symbol)


@mcp.tool()
async def get_options_summary(symbol: str) -> dict[str, Any]:
    """Return options market sentiment metrics for a stock.

    Answers "What does the market expect?" using the Put/Call Ratio and
    at-the-money implied volatility from the nearest expiry options chain.

    Args:
        symbol: Stock ticker symbol.

    Returns:
        Put/Call ratio, ATM call/put implied volatility, total open interest
        for calls and puts, nearest expiry date, and a sentiment_signal
        ('bullish' / 'neutral' / 'bearish' based on put/call ratio).
    """
    inp = OptionsSummaryInput(symbol=symbol)
    return finance_manager.get_options_summary(inp.symbol)
