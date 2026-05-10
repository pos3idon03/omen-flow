"""Yahoo Finance data retrieval logic using the yfinance library.

Each function corresponds to one MCP tool.  All network I/O goes through
yfinance; results are returned as JSON-serialisable Python primitives
(dicts, lists, str, float, int, None) so FastMCP can forward them to the
caller without further serialisation steps.
"""

from __future__ import annotations

import logging
from typing import Any

import yfinance as yf

from yahoo_finance_mcp.session_manager import get_ticker, throttle

logger = logging.getLogger(__name__)


def _safe_value(v: Any) -> Any:
    """Convert pandas/numpy types to plain Python for JSON serialisation."""
    import math

    try:
        import numpy as np
        if isinstance(v, (np.integer,)):
            return int(v)
        if isinstance(v, (np.floating,)):
            f = float(v)
            return None if math.isnan(f) or math.isinf(f) else f
        if isinstance(v, np.ndarray):
            return v.tolist()
    except ImportError:
        pass

    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    return v


def _clean_dict(d: dict[str, Any]) -> dict[str, Any]:
    """Recursively sanitise a dict for JSON serialisation."""
    return {k: _safe_value(v) for k, v in d.items()}


def get_stock_info(symbol: str) -> dict[str, Any]:
    """Return comprehensive information for a single ticker symbol.

    Fetches the full `.info` dict from Yahoo Finance and sanitises non-JSON
    values (NaN / Inf floats, numpy scalars).
    """
    ticker = get_ticker(symbol)
    info = ticker.info
    if not info or info.get("trailingPegRatio") is None and len(info) < 5:
        raise ValueError(f"No data found for symbol '{symbol}'")

    fields = [
        "symbol", "shortName", "longName", "sector", "industry",
        "country", "website", "longBusinessSummary",
        "currentPrice", "previousClose", "open", "dayLow", "dayHigh",
        "regularMarketVolume", "averageVolume", "marketCap",
        "fiftyTwoWeekLow", "fiftyTwoWeekHigh",
        "trailingPE", "forwardPE", "trailingEps", "forwardEps",
        "dividendYield", "dividendRate", "beta",
        "bookValue", "priceToBook", "returnOnEquity", "returnOnAssets",
        "totalRevenue", "grossProfits", "ebitda",
        "totalDebt", "totalCash", "freeCashflow",
        "recommendationMean", "recommendationKey",
        "numberOfAnalystOpinions",
    ]
    result: dict[str, Any] = {f: _safe_value(info.get(f)) for f in fields}
    result["raw_info_keys"] = list(info.keys())
    return result


def get_historical_data(symbol: str, period: str = "1mo", interval: str = "1d") -> dict[str, Any]:
    """Retrieve OHLCV history for *symbol* over *period* at *interval* granularity."""
    ticker = get_ticker(symbol)
    df = ticker.history(period=period, interval=interval)
    if df.empty:
        raise ValueError(
            f"No historical data for '{symbol}' with period='{period}', interval='{interval}'"
        )

    records = []
    for ts, row in df.iterrows():
        records.append({
            "date": str(ts),
            "open": _safe_value(row.get("Open")),
            "high": _safe_value(row.get("High")),
            "low": _safe_value(row.get("Low")),
            "close": _safe_value(row.get("Close")),
            "volume": _safe_value(row.get("Volume")),
            "dividends": _safe_value(row.get("Dividends")),
            "stock_splits": _safe_value(row.get("Stock Splits")),
        })
    return {
        "symbol": symbol.upper(),
        "period": period,
        "interval": interval,
        "count": len(records),
        "data": records,
    }


def get_dividends(symbol: str) -> dict[str, Any]:
    """Return the full dividend payment history for *symbol*."""
    ticker = get_ticker(symbol)
    dividends = ticker.dividends
    if dividends.empty:
        return {"symbol": symbol.upper(), "count": 0, "dividends": []}

    records = [
        {"date": str(ts), "amount": _safe_value(amount)}
        for ts, amount in dividends.items()
    ]
    return {"symbol": symbol.upper(), "count": len(records), "dividends": records}


def get_splits(symbol: str) -> dict[str, Any]:
    """Return the stock-split history for *symbol*."""
    ticker = get_ticker(symbol)
    splits = ticker.splits
    if splits.empty:
        return {"symbol": symbol.upper(), "count": 0, "splits": []}

    records = [
        {"date": str(ts), "ratio": _safe_value(ratio)}
        for ts, ratio in splits.items()
    ]
    return {"symbol": symbol.upper(), "count": len(records), "splits": records}


def _dataframe_to_records(df: Any) -> list[dict[str, Any]]:
    """Convert a pandas DataFrame (with DatetimeIndex columns) to a list of dicts."""
    if df is None or (hasattr(df, "empty") and df.empty):
        return []
    records = []
    for col in df.columns:
        row: dict[str, Any] = {"period": str(col)}
        for idx in df.index:
            row[str(idx)] = _safe_value(df.loc[idx, col])
        records.append(row)
    return records


def get_financials(symbol: str, quarterly: bool = False) -> dict[str, Any]:
    """Return income statement, balance sheet, and cash-flow for *symbol*."""
    ticker = get_ticker(symbol)

    if quarterly:
        income = getattr(ticker, "quarterly_income_stmt", None)
        balance = getattr(ticker, "quarterly_balance_sheet", None)
        cashflow = getattr(ticker, "quarterly_cashflow", None)
    else:
        income = getattr(ticker, "income_stmt", None)
        balance = getattr(ticker, "balance_sheet", None)
        cashflow = getattr(ticker, "cashflow", None)

    return {
        "symbol": symbol.upper(),
        "quarterly": quarterly,
        "income_statement": _dataframe_to_records(income),
        "balance_sheet": _dataframe_to_records(balance),
        "cash_flow": _dataframe_to_records(cashflow),
    }


def get_earnings(symbol: str) -> dict[str, Any]:
    """Return annual and quarterly earnings data for *symbol*."""
    ticker = get_ticker(symbol)

    annual_records: list[dict[str, Any]] = []
    quarterly_records: list[dict[str, Any]] = []

    annual_df = getattr(ticker, "earnings", None)
    if annual_df is not None and not annual_df.empty:
        for year, row in annual_df.iterrows():
            annual_records.append({
                "year": str(year),
                "revenue": _safe_value(row.get("Revenue")),
                "earnings": _safe_value(row.get("Earnings")),
            })

    quarterly_df = getattr(ticker, "quarterly_earnings", None)
    if quarterly_df is not None and not quarterly_df.empty:
        for period, row in quarterly_df.iterrows():
            quarterly_records.append({
                "period": str(period),
                "revenue": _safe_value(row.get("Revenue")),
                "earnings": _safe_value(row.get("Earnings")),
            })

    eps_trend = getattr(ticker, "earnings_trend", None)
    eps_data: list[dict[str, Any]] = []
    if eps_trend is not None and not eps_trend.empty:
        for ts, row in eps_trend.iterrows():
            eps_data.append({
                "date": str(ts),
                **{str(k): _safe_value(v) for k, v in row.items()},
            })

    return {
        "symbol": symbol.upper(),
        "annual_earnings": annual_records,
        "quarterly_earnings": quarterly_records,
        "earnings_trend": eps_data,
    }


def get_news(symbol: str, count: int = 10) -> dict[str, Any]:
    """Return up to *count* recent news articles for *symbol*."""
    ticker = get_ticker(symbol)
    raw_news = ticker.news or []
    articles = []
    for item in raw_news[:count]:
        content = item.get("content", {}) if isinstance(item, dict) else {}
        articles.append({
            "title": content.get("title") or item.get("title", ""),
            "link": (content.get("canonicalUrl") or {}).get("url") or item.get("link", ""),
            "publisher": (content.get("provider") or {}).get("displayName") or item.get("publisher", ""),
            "published_at": content.get("pubDate") or str(item.get("providerPublishTime", "")),
            "summary": content.get("summary") or item.get("summary", ""),
            "type": content.get("contentType") or item.get("type", ""),
        })
    return {"symbol": symbol.upper(), "count": len(articles), "articles": articles}


def get_recommendations(symbol: str) -> dict[str, Any]:
    """Return analyst recommendations for *symbol*."""
    ticker = get_ticker(symbol)
    recs = getattr(ticker, "recommendations", None)
    if recs is None or (hasattr(recs, "empty") and recs.empty):
        return {"symbol": symbol.upper(), "count": 0, "recommendations": []}

    records = []
    for ts, row in recs.iterrows():
        records.append({
            "date": str(ts),
            "firm": str(row.get("Firm", "")),
            "to_grade": str(row.get("To Grade", "")),
            "from_grade": str(row.get("From Grade", "")),
            "action": str(row.get("Action", "")),
        })
    return {
        "symbol": symbol.upper(),
        "count": len(records),
        "recommendations": records,
    }


def search_stocks(query: str, limit: int = 10) -> dict[str, Any]:
    """Search for stocks matching *query* (company name or ticker).

    Uses ``yfinance.Search`` to query the Yahoo Finance search API.
    """
    search = yf.Search(query, max_results=limit)
    quotes = search.quotes or []
    results = []
    for q in quotes[:limit]:
        results.append({
            "symbol": q.get("symbol", ""),
            "short_name": q.get("shortname", "") or q.get("longname", ""),
            "long_name": q.get("longname", ""),
            "exchange": q.get("exchange", ""),
            "type": q.get("quoteType", ""),
            "score": _safe_value(q.get("score")),
        })
    return {"query": query, "count": len(results), "results": results}


def get_multiple_quotes(symbols: list[str]) -> dict[str, Any]:
    """Fetch current quotes for multiple tickers in a single call.

    Uses ``yf.download()`` to retrieve the latest OHLCV data for all symbols
    in one HTTP request, then enriches each entry with metadata from
    ``ticker.info`` (throttled to avoid rate limiting).
    """
    upper_symbols = [s.upper() for s in symbols]
    quotes: dict[str, Any] = {}

    # Batch price fetch — one HTTP call for all symbols
    batch_closes: dict[str, float | None] = {}
    if upper_symbols:
        try:
            dl = yf.download(
                " ".join(upper_symbols),
                period="2d",
                interval="1d",
                progress=False,
            )
            if not dl.empty:
                close_col = dl.get("Close", dl)
                if len(upper_symbols) == 1:
                    last = close_col.iloc[-1]
                    batch_closes[upper_symbols[0]] = _safe_value(last)
                else:
                    for sym in upper_symbols:
                        if sym in close_col.columns:
                            batch_closes[sym] = _safe_value(close_col[sym].iloc[-1])
        except Exception as exc:
            logger.warning("Batch yf.download failed, falling back to per-ticker: %s", exc)

    # Per-ticker metadata — throttled
    for symbol in upper_symbols:
        throttle()
        try:
            ticker = get_ticker(symbol)
            info = ticker.info or {}
            price = batch_closes.get(symbol) or _safe_value(
                info.get("currentPrice") or info.get("regularMarketPrice")
            )
            quotes[symbol] = {
                "symbol": symbol,
                "short_name": info.get("shortName"),
                "current_price": price,
                "previous_close": _safe_value(info.get("previousClose")),
                "open": _safe_value(info.get("open")),
                "day_low": _safe_value(info.get("dayLow")),
                "day_high": _safe_value(info.get("dayHigh")),
                "volume": _safe_value(info.get("regularMarketVolume") or info.get("volume")),
                "market_cap": _safe_value(info.get("marketCap")),
                "currency": info.get("currency"),
            }
        except Exception as exc:
            logger.warning("Failed to fetch quote for %s: %s", symbol, exc)
            quotes[symbol] = {"symbol": symbol, "error": str(exc)}

    return {"count": len(quotes), "quotes": quotes}


# ---------------------------------------------------------------------------
# Sector ETF mapping (SPDR Select Sector ETFs)
# ---------------------------------------------------------------------------

_SECTOR_ETFS: dict[str, str] = {
    "Technology": "XLK",
    "Energy": "XLE",
    "Healthcare": "XLV",
    "Financial Services": "XLF",
    "Financials": "XLF",
    "Consumer Cyclical": "XLY",
    "Consumer Discretionary": "XLY",
    "Consumer Defensive": "XLP",
    "Consumer Staples": "XLP",
    "Industrials": "XLI",
    "Basic Materials": "XLB",
    "Materials": "XLB",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Communication Services": "XLC",
}

# ---------------------------------------------------------------------------
# Technical indicator helpers (pure pandas/numpy, no extra deps)
# ---------------------------------------------------------------------------


def _rsi(closes: Any, period: int = 14) -> float | None:
    """Compute Wilder's RSI for the last bar in *closes*."""
    import math

    import numpy as np

    if len(closes) < period + 1:
        return None
    delta = closes.diff().dropna()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period, adjust=False).mean()
    last_gain = avg_gain.iloc[-1]
    last_loss = avg_loss.iloc[-1]
    if last_loss == 0:
        return 100.0
    rs = last_gain / last_loss
    value = 100.0 - 100.0 / (1.0 + rs)
    return None if math.isnan(value) else round(value, 2)


def _macd(closes: Any) -> dict[str, float | None]:
    """Compute MACD line, signal line, and histogram for the last bar."""
    ema12 = closes.ewm(span=12, adjust=False).mean()
    ema26 = closes.ewm(span=26, adjust=False).mean()
    macd_line = ema12 - ema26
    signal_line = macd_line.ewm(span=9, adjust=False).mean()
    histogram = macd_line - signal_line
    return {
        "macd": _safe_value(macd_line.iloc[-1]),
        "signal": _safe_value(signal_line.iloc[-1]),
        "histogram": _safe_value(histogram.iloc[-1]),
    }


def _sma(closes: Any, window: int) -> float | None:
    """Return the simple moving average over *window* periods for the last bar."""
    if len(closes) < window:
        return None
    return _safe_value(closes.rolling(window).mean().iloc[-1])


def _historical_volatility(closes: Any) -> float | None:
    """Return annualised historical volatility (%) from daily log-returns."""
    import math

    import numpy as np

    if len(closes) < 2:
        return None
    log_returns = np.log(closes / closes.shift(1)).dropna()
    hv = log_returns.std() * math.sqrt(252) * 100
    return None if math.isnan(hv) else round(float(hv), 2)


# ---------------------------------------------------------------------------
# 1. Fundamental Analysis & KPIs
# ---------------------------------------------------------------------------


def calculate_valuation_multiples(symbol: str) -> dict[str, Any]:
    """Return a suite of valuation multiples for *symbol*.

    Computes EV/EBITDA, Price-to-Book, PEG Ratio, and related metrics so the
    caller can assess whether a stock is cheap or expensive relative to
    earnings, assets, and growth.
    """
    ticker = get_ticker(symbol)
    info = ticker.info or {}

    current_price = _safe_value(info.get("currentPrice") or info.get("regularMarketPrice"))
    market_cap = _safe_value(info.get("marketCap"))
    total_debt = _safe_value(info.get("totalDebt", 0) or 0)
    total_cash = _safe_value(info.get("totalCash", 0) or 0)
    ebitda = _safe_value(info.get("ebitda"))
    enterprise_value = _safe_value(info.get("enterpriseValue"))

    if enterprise_value is None and market_cap is not None:
        enterprise_value = _safe_value((market_cap or 0) + (total_debt or 0) - (total_cash or 0))

    ev_to_ebitda: float | None = None
    if enterprise_value and ebitda and ebitda != 0:
        ev_to_ebitda = _safe_value(enterprise_value / ebitda)

    return {
        "symbol": symbol.upper(),
        "current_price": current_price,
        "trailing_pe": _safe_value(info.get("trailingPE")),
        "forward_pe": _safe_value(info.get("forwardPE")),
        "price_to_book": _safe_value(info.get("priceToBook")),
        "peg_ratio": _safe_value(info.get("trailingPegRatio")),
        "enterprise_value": enterprise_value,
        "ev_to_ebitda": ev_to_ebitda,
        "ev_to_revenue": _safe_value(info.get("enterpriseToRevenue")),
        "price_to_sales": _safe_value(info.get("priceToSalesTrailing12Months")),
        "market_cap": market_cap,
        "ebitda": ebitda,
    }


def get_profitability_metrics(symbol: str) -> dict[str, Any]:
    """Return profitability KPIs for *symbol*.

    Includes Return on Equity, Return on Assets, and margin metrics so the
    caller can assess how efficiently management converts revenue into profit.
    """
    ticker = get_ticker(symbol)
    info = ticker.info or {}

    return {
        "symbol": symbol.upper(),
        "return_on_equity": _safe_value(info.get("returnOnEquity")),
        "return_on_assets": _safe_value(info.get("returnOnAssets")),
        "net_profit_margin": _safe_value(info.get("profitMargins")),
        "gross_margin": _safe_value(info.get("grossMargins")),
        "operating_margin": _safe_value(info.get("operatingMargins")),
        "ebitda_margin": _safe_value(
            info.get("ebitda") / info.get("totalRevenue")
            if info.get("ebitda") and info.get("totalRevenue")
            else None
        ),
        "revenue": _safe_value(info.get("totalRevenue")),
        "gross_profit": _safe_value(info.get("grossProfits")),
        "ebitda": _safe_value(info.get("ebitda")),
        "net_income": _safe_value(info.get("netIncomeToCommon")),
    }


def assess_solvency(symbol: str) -> dict[str, Any]:
    """Return solvency and liquidity metrics for *symbol*.

    Calculates Debt-to-Equity, Current Ratio, and Quick Ratio so the caller
    can determine whether a company can cover its short- and long-term
    obligations.
    """
    ticker = get_ticker(symbol)
    info = ticker.info or {}

    total_debt = _safe_value(info.get("totalDebt"))
    total_cash = _safe_value(info.get("totalCash"))
    equity = _safe_value(info.get("bookValue"))
    market_cap = _safe_value(info.get("marketCap"))
    shares = _safe_value(info.get("sharesOutstanding"))

    total_equity_value: float | None = None
    if equity and shares:
        total_equity_value = _safe_value(equity * shares)

    debt_to_equity: float | None = None
    if total_debt is not None and total_equity_value and total_equity_value != 0:
        debt_to_equity = _safe_value(total_debt / total_equity_value)
    elif info.get("debtToEquity") is not None:
        debt_to_equity = _safe_value(info.get("debtToEquity"))

    net_debt: float | None = None
    if total_debt is not None and total_cash is not None:
        net_debt = _safe_value(total_debt - total_cash)

    return {
        "symbol": symbol.upper(),
        "debt_to_equity": debt_to_equity,
        "current_ratio": _safe_value(info.get("currentRatio")),
        "quick_ratio": _safe_value(info.get("quickRatio")),
        "total_debt": total_debt,
        "total_cash": total_cash,
        "net_debt": net_debt,
        "free_cashflow": _safe_value(info.get("freeCashflow")),
        "operating_cashflow": _safe_value(info.get("operatingCashflow")),
        "interest_coverage": _safe_value(info.get("interestCoverage")),
        "solvency_summary": _solvency_signal(
            debt_to_equity,
            info.get("currentRatio"),
            info.get("quickRatio"),
        ),
    }


def _solvency_signal(
    d2e: float | None,
    current: Any,
    quick: Any,
) -> str:
    """Return a plain-language solvency signal for the LLM."""
    signals: list[str] = []
    if d2e is not None:
        if d2e < 0.5:
            signals.append("low leverage")
        elif d2e < 1.5:
            signals.append("moderate leverage")
        else:
            signals.append("high leverage")
    cr = _safe_value(current)
    if cr is not None:
        signals.append("liquid" if cr >= 1.5 else "potentially illiquid")
    qr = _safe_value(quick)
    if qr is not None:
        signals.append("strong quick coverage" if qr >= 1.0 else "tight quick coverage")
    return ", ".join(signals) if signals else "insufficient data"


def get_growth_rates(symbol: str) -> dict[str, Any]:
    """Calculate Year-over-Year revenue and net-income growth rates for *symbol*.

    Derives growth from the last three annual income statements so the caller
    can assess whether the business is expanding or contracting.
    """
    ticker = get_ticker(symbol)
    income = getattr(ticker, "income_stmt", None)

    if income is None or (hasattr(income, "empty") and income.empty):
        return {
            "symbol": symbol.upper(),
            "revenue_growth_yoy": None,
            "net_income_growth_yoy": None,
            "revenue_periods": [],
            "net_income_periods": [],
            "note": "No income statement data available",
        }

    def _extract_row(df: Any, *candidates: str) -> Any:
        for name in candidates:
            if name in df.index:
                return df.loc[name]
        return None

    rev_row = _extract_row(income, "Total Revenue", "Revenue", "TotalRevenue")
    ni_row = _extract_row(income, "Net Income", "NetIncome", "Net Income Common Stockholders")

    def _growth_records(row: Any) -> tuple[list[dict[str, Any]], float | None]:
        if row is None:
            return [], None
        periods = sorted(row.index, reverse=True)
        records = [{"period": str(p), "value": _safe_value(row[p])} for p in periods[:3]]
        yoy: float | None = None
        if len(records) >= 2:
            latest = records[0]["value"]
            prior = records[1]["value"]
            if latest is not None and prior is not None and prior != 0:
                yoy = round((latest - prior) / abs(prior) * 100, 2)
        return records, yoy

    rev_records, rev_yoy = _growth_records(rev_row)
    ni_records, ni_yoy = _growth_records(ni_row)

    return {
        "symbol": symbol.upper(),
        "revenue_growth_yoy_pct": rev_yoy,
        "net_income_growth_yoy_pct": ni_yoy,
        "revenue_periods": rev_records,
        "net_income_periods": ni_records,
    }


# ---------------------------------------------------------------------------
# 2. Comparative & Benchmarking
# ---------------------------------------------------------------------------


def _peer_snapshot(symbol: str) -> dict[str, Any]:
    """Fetch a compact valuation snapshot for a single ticker."""
    try:
        info = get_ticker(symbol).info or {}
        return {
            "symbol": symbol.upper(),
            "short_name": info.get("shortName"),
            "sector": info.get("sector"),
            "market_cap": _safe_value(info.get("marketCap")),
            "current_price": _safe_value(info.get("currentPrice") or info.get("regularMarketPrice")),
            "trailing_pe": _safe_value(info.get("trailingPE")),
            "forward_pe": _safe_value(info.get("forwardPE")),
            "price_to_book": _safe_value(info.get("priceToBook")),
            "ev_to_ebitda": _safe_value(info.get("enterpriseToEbitda")),
            "dividend_yield": _safe_value(info.get("dividendYield")),
            "beta": _safe_value(info.get("beta")),
            "revenue": _safe_value(info.get("totalRevenue")),
            "profit_margin": _safe_value(info.get("profitMargins")),
            "return_on_equity": _safe_value(info.get("returnOnEquity")),
        }
    except Exception as exc:
        logger.warning("Peer snapshot failed for %s: %s", symbol, exc)
        return {"symbol": symbol.upper(), "error": str(exc)}


def compare_peers(symbol: str, peer_symbols: list[str]) -> dict[str, Any]:
    """Return a side-by-side valuation comparison of *symbol* against its peers.

    Fetches P/E, P/B, EV/EBITDA, dividend yield, market cap, and profitability
    for every ticker so the caller can rank and compare them directly.
    """
    all_symbols = [symbol] + list(peer_symbols)
    snapshots: list[dict[str, Any]] = []
    for s in all_symbols:
        throttle()
        snapshots.append(_peer_snapshot(s))
    primary = snapshots[0]
    peers = snapshots[1:]

    metrics = [
        "trailing_pe", "forward_pe", "price_to_book", "ev_to_ebitda",
        "dividend_yield", "beta", "profit_margin", "return_on_equity",
    ]
    leaders: dict[str, str] = {}
    for m in metrics:
        candidates = [s for s in snapshots if s.get(m) is not None]
        if candidates:
            best = min(candidates, key=lambda s: s[m])  # type: ignore[arg-type]
            leaders[m] = best["symbol"]

    return {
        "primary": primary,
        "peers": peers,
        "comparison_leaders": leaders,
        "note": "comparison_leaders shows which ticker has the lowest value for each metric (lower P/E / P/B is generally more attractive for value investors)",
    }


def get_sector_performance(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Compare *symbol*'s price performance against its sector ETF benchmark.

    Maps the stock's Yahoo Finance sector to the corresponding SPDR Select
    Sector ETF, then computes the percentage return for both over *period* so
    the caller can see whether the stock is outperforming or lagging its
    industry peers.
    """
    ticker = get_ticker(symbol)
    info = ticker.info or {}
    sector = info.get("sector", "")
    etf = _SECTOR_ETFS.get(sector)

    stock_hist = ticker.history(period=period, interval="1d")
    stock_return: float | None = None
    if not stock_hist.empty and len(stock_hist) >= 2:
        first = stock_hist["Close"].iloc[0]
        last = stock_hist["Close"].iloc[-1]
        if first and first != 0:
            stock_return = round((last - first) / first * 100, 2)

    etf_return: float | None = None
    etf_history: list[dict[str, Any]] = []
    if etf:
        throttle()
        etf_hist = get_ticker(etf).history(period=period, interval="1d")
        if not etf_hist.empty and len(etf_hist) >= 2:
            first_e = etf_hist["Close"].iloc[0]
            last_e = etf_hist["Close"].iloc[-1]
            if first_e and first_e != 0:
                etf_return = round((last_e - first_e) / first_e * 100, 2)

    outperformance: float | None = None
    if stock_return is not None and etf_return is not None:
        outperformance = round(stock_return - etf_return, 2)

    signal: str = "unavailable"
    if outperformance is not None:
        signal = "outperforming sector" if outperformance > 0 else "underperforming sector"

    return {
        "symbol": symbol.upper(),
        "sector": sector,
        "sector_etf": etf,
        "period": period,
        "stock_return_pct": stock_return,
        "sector_etf_return_pct": etf_return,
        "outperformance_pct": outperformance,
        "signal": signal,
    }


# ---------------------------------------------------------------------------
# 3. Technical & Momentum
# ---------------------------------------------------------------------------


def get_technical_summary(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Return RSI, MACD, and moving averages for *symbol*.

    Computes all indicators from daily close prices over *period* so the
    caller can answer "when should I buy / sell?" style intents.
    """
    ticker = get_ticker(symbol)
    hist = ticker.history(period=period, interval="1d")

    if hist.empty:
        raise ValueError(f"No price history for '{symbol}' with period='{period}'")

    closes = hist["Close"]
    current_price = _safe_value(closes.iloc[-1])
    sma50 = _sma(closes, 50)
    sma200 = _sma(closes, 200)

    trend_signal = "neutral"
    if sma50 is not None and sma200 is not None:
        if sma50 > sma200:
            trend_signal = "bullish (golden cross)" if current_price and current_price > sma50 else "bullish (above 200 SMA)"
        else:
            trend_signal = "bearish (death cross)" if current_price and current_price < sma50 else "bearish (below 50 SMA)"

    rsi_value = _rsi(closes)
    rsi_signal = "neutral"
    if rsi_value is not None:
        if rsi_value >= 70:
            rsi_signal = "overbought"
        elif rsi_value <= 30:
            rsi_signal = "oversold"

    macd_data = _macd(closes)
    macd_signal_str = "neutral"
    if macd_data["histogram"] is not None:
        macd_signal_str = "bullish momentum" if macd_data["histogram"] > 0 else "bearish momentum"

    return {
        "symbol": symbol.upper(),
        "period": period,
        "current_price": current_price,
        "sma_50": sma50,
        "sma_200": sma200,
        "trend_signal": trend_signal,
        "rsi_14": rsi_value,
        "rsi_signal": rsi_signal,
        "macd": macd_data,
        "macd_signal": macd_signal_str,
        "data_points": len(closes),
    }


def calculate_volatility(symbol: str, period: str = "1y") -> dict[str, Any]:
    """Return beta and historical volatility for *symbol*.

    Provides both the market-relative beta (from Yahoo Finance) and the
    annualised standard deviation of log-returns over *period* so the caller
    can assess absolute and relative risk.
    """
    ticker = get_ticker(symbol)
    info = ticker.info or {}
    beta = _safe_value(info.get("beta"))

    hist = ticker.history(period=period, interval="1d")
    hv = None
    std_daily = None
    if not hist.empty:
        closes = hist["Close"]
        hv = _historical_volatility(closes)
        import numpy as np
        log_returns = np.log(closes / closes.shift(1)).dropna()
        std_daily = _safe_value(log_returns.std() * 100)

    risk_signal = "unavailable"
    if hv is not None and beta is not None:
        if beta > 1.5 or hv > 40:
            risk_signal = "high risk"
        elif beta > 1.0 or hv > 20:
            risk_signal = "moderate risk"
        else:
            risk_signal = "low risk"

    return {
        "symbol": symbol.upper(),
        "period": period,
        "beta": beta,
        "historical_volatility_annualized_pct": hv,
        "daily_std_pct": std_daily,
        "risk_signal": risk_signal,
        "note": "Historical volatility is annualised standard deviation of daily log-returns × √252",
    }


# ---------------------------------------------------------------------------
# 4. Advanced Intent Tools
# ---------------------------------------------------------------------------


def get_insider_institutional_sentiment(symbol: str) -> dict[str, Any]:
    """Return insider ownership and institutional holder data for *symbol*.

    High institutional ownership often signals large-cap stability; rising
    insider buys can indicate management confidence.
    """
    ticker = get_ticker(symbol)

    major_holders_data: dict[str, Any] = {}
    mh = getattr(ticker, "major_holders", None)
    if mh is not None and not mh.empty:
        for idx, row in mh.iterrows():
            key = str(row.iloc[1]) if len(row) > 1 else str(idx)
            val = _safe_value(row.iloc[0]) if len(row) > 0 else None
            major_holders_data[key] = val

    institutional_data: list[dict[str, Any]] = []
    ih = getattr(ticker, "institutional_holders", None)
    if ih is not None and not ih.empty:
        for _, row in ih.iterrows():
            institutional_data.append({
                "institution": str(row.get("Holder", row.get("holder", ""))),
                "shares": _safe_value(row.get("Shares", row.get("shares"))),
                "date_reported": str(row.get("Date Reported", row.get("dateReported", ""))),
                "pct_held": _safe_value(row.get("% Out", row.get("pctHeld"))),
                "value": _safe_value(row.get("Value", row.get("value"))),
            })

    insider_data: list[dict[str, Any]] = []
    try:
        it = ticker.insider_transactions
        if it is not None and not it.empty:
            for _, row in it.head(20).iterrows():
                insider_data.append({
                    "insider": str(row.get("Insider Trading", row.get("Name", ""))),
                    "relation": str(row.get("Relationship", "")),
                    "transaction": str(row.get("Transaction", "")),
                    "shares": _safe_value(row.get("Shares", row.get("shares"))),
                    "value": _safe_value(row.get("Value", row.get("value"))),
                    "date": str(row.get("Start Date", row.get("date", ""))),
                })
    except Exception as exc:
        logger.debug("Insider transactions unavailable for %s: %s", symbol, exc)

    pct_institutions = major_holders_data.get("% Held by Institutions") or major_holders_data.get("institutionsPercentHeld")
    pct_insiders = major_holders_data.get("% Held by Insiders") or major_holders_data.get("insidersPercentHeld")

    sentiment = "neutral"
    if isinstance(pct_institutions, float) and pct_institutions > 0.70:
        sentiment = "strong institutional confidence"
    elif isinstance(pct_institutions, float) and pct_institutions > 0.40:
        sentiment = "moderate institutional interest"

    return {
        "symbol": symbol.upper(),
        "major_holders": major_holders_data,
        "top_institutional_holders": institutional_data[:10],
        "recent_insider_transactions": insider_data,
        "pct_held_by_institutions": _safe_value(pct_institutions),
        "pct_held_by_insiders": _safe_value(pct_insiders),
        "sentiment_signal": sentiment,
    }


def summarize_earnings_trend(symbol: str) -> dict[str, Any]:
    """Summarise the last four quarters of EPS surprises for *symbol*.

    Returns actual vs. estimated EPS and the surprise percentage so the caller
    can determine whether the company has a history of beating or missing
    analyst expectations.
    """
    ticker = get_ticker(symbol)

    history_df = getattr(ticker, "earnings_history", None)
    quarterly: list[dict[str, Any]] = []

    if history_df is not None and not history_df.empty:
        for ts, row in history_df.tail(4).iloc[::-1].iterrows():
            actual = _safe_value(row.get("epsActual"))
            estimate = _safe_value(row.get("epsEstimate"))
            surprise = _safe_value(row.get("surprisePercent") or row.get("epsDifference"))
            quarterly.append({
                "quarter": str(ts),
                "eps_actual": actual,
                "eps_estimate": estimate,
                "surprise_pct": _safe_value(surprise * 100) if surprise is not None and abs(surprise) <= 1 else surprise,
                "beat": actual > estimate if actual is not None and estimate is not None else None,
            })

    beat_count = sum(1 for q in quarterly if q.get("beat") is True)
    miss_count = sum(1 for q in quarterly if q.get("beat") is False)
    avg_surprise = None
    surprises = [q["surprise_pct"] for q in quarterly if q.get("surprise_pct") is not None]
    if surprises:
        avg_surprise = round(sum(surprises) / len(surprises), 2)

    trend_signal = "no data"
    if quarterly:
        if beat_count == len(quarterly):
            trend_signal = "consistent beater"
        elif beat_count > miss_count:
            trend_signal = "more beats than misses"
        elif miss_count > beat_count:
            trend_signal = "more misses than beats"
        else:
            trend_signal = "mixed"

    return {
        "symbol": symbol.upper(),
        "quarters_analysed": len(quarterly),
        "beat_count": beat_count,
        "miss_count": miss_count,
        "avg_surprise_pct": avg_surprise,
        "trend_signal": trend_signal,
        "quarterly_breakdown": quarterly,
    }


def get_options_summary(symbol: str) -> dict[str, Any]:
    """Return options market sentiment metrics for *symbol*.

    Computes the Put/Call Ratio from open interest on the nearest expiry and
    the at-the-money implied volatility, giving the caller a sense of
    directional market bets and anticipated price swings.
    """
    ticker = get_ticker(symbol)
    expirations = getattr(ticker, "options", ())

    if not expirations:
        return {
            "symbol": symbol.upper(),
            "expirations_available": 0,
            "nearest_expiry": None,
            "put_call_ratio": None,
            "atm_call_iv": None,
            "atm_put_iv": None,
            "sentiment_signal": "no options data",
        }

    nearest = expirations[0]
    chain = ticker.option_chain(nearest)
    calls = chain.calls
    puts = chain.puts

    total_call_oi = _safe_value(calls["openInterest"].sum()) if "openInterest" in calls.columns else None
    total_put_oi = _safe_value(puts["openInterest"].sum()) if "openInterest" in puts.columns else None

    pc_ratio: float | None = None
    if total_call_oi and total_put_oi is not None and total_call_oi != 0:
        pc_ratio = round(total_put_oi / total_call_oi, 3)

    info = ticker.info or {}
    current_price = _safe_value(info.get("currentPrice") or info.get("regularMarketPrice"))

    atm_call_iv: float | None = None
    atm_put_iv: float | None = None
    if current_price:
        if "strike" in calls.columns and "impliedVolatility" in calls.columns:
            calls_sorted = calls.iloc[(calls["strike"] - current_price).abs().argsort()]
            atm_call_iv = _safe_value(calls_sorted.iloc[0]["impliedVolatility"] * 100) if not calls_sorted.empty else None
        if "strike" in puts.columns and "impliedVolatility" in puts.columns:
            puts_sorted = puts.iloc[(puts["strike"] - current_price).abs().argsort()]
            atm_put_iv = _safe_value(puts_sorted.iloc[0]["impliedVolatility"] * 100) if not puts_sorted.empty else None

    sentiment_signal = "neutral"
    if pc_ratio is not None:
        if pc_ratio > 1.2:
            sentiment_signal = "bearish (heavy put buying)"
        elif pc_ratio > 0.8:
            sentiment_signal = "slightly bearish"
        elif pc_ratio < 0.5:
            sentiment_signal = "bullish (heavy call buying)"
        else:
            sentiment_signal = "neutral"

    return {
        "symbol": symbol.upper(),
        "expirations_available": len(expirations),
        "nearest_expiry": nearest,
        "total_call_open_interest": total_call_oi,
        "total_put_open_interest": total_put_oi,
        "put_call_ratio": pc_ratio,
        "atm_call_iv_pct": atm_call_iv,
        "atm_put_iv_pct": atm_put_iv,
        "sentiment_signal": sentiment_signal,
        "note": "Put/Call ratio > 1 signals more puts than calls (bearish bias); < 1 signals more calls (bullish bias)",
    }
