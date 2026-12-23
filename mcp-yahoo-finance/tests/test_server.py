"""The tools as an agent calls them, through /mcp. Yahoo is replaced with answers of the shape it gave in December 2026."""

import asyncio
import json
import threading
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError
from yfinance.data import YfData
from yfinance.exceptions import YFPricesMissingError, YFRateLimitError, YFTzMissingError

import api_server
import mcp_auth_middleware
import server

KEY = "made-up-key"
NAN = float("nan")
INFO = {
    "longName": "National Bank of Greece S.A.", "fullExchangeName": "Athens", "currency": "EUR", "financialCurrency": "EUR",
    "regularMarketPrice": 15.42, "regularMarketChange": -0.14000034, "regularMarketChangePercent": -0.89974517,
    "regularMarketDayLow": 15.195, "regularMarketDayHigh": 15.84, "fiftyTwoWeekLow": 12.06, "fiftyTwoWeekHigh": 18.025,
    "marketCap": 13674431488, "trailingPE": "Infinity", "forwardPE": 9.034239, "dividendYield": 3.56, "marketState": "PREPRE",
    "regularMarketTime": 1797952483, "exchangeTimezoneName": "Europe/Athens", "exchangeDataDelayedBy": 15,
}  # fmt: skip
QUOTE = {"symbol": "ETE.AT", "longname": "National Bank of Greece S.A.", "exchDisp": "Athens", "typeDisp": "Equity", "score": 20248.0}


class HTTPError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP Error {status}: secret detail")
        self.response = SimpleNamespace(status_code=status)


def prices(rows):
    index = pd.date_range("2024-01-01", periods=rows, freq="D", tz="Europe/Athens")
    names = ["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]
    table = pd.DataFrame([[15.5, 16.0, 15.25, 15.123456, 14.9, 2094965, 0.0, 0.0]] * rows, index=index, columns=names)
    table.iloc[-1, 3] = NAN  # as Yahoo sends it for a day that has just ended
    return table


def article(**changes):
    return {"content": {
        "title": "Profit up", "summary": "s" * 1000, "pubDate": "2026-11-07T03:18:22Z", "provider": {"displayName": "GuruFocus.com"},
        "canonicalUrl": {"url": "https://finance.yahoo.com/a.html"}, **changes,
    }}  # fmt: skip


@pytest.fixture
def yahoo(monkeypatch):
    """What Yahoo answers. An exception is raised, a function is called."""
    says = SimpleNamespace(info=INFO, history=prices(3), statement=pd.DataFrame(), news=[], search={"quotes": [QUOTE]}, asked=[])

    def give(name):
        says.asked.append(name)
        answer = getattr(says, name)
        if isinstance(answer, Exception):
            raise answer
        return answer() if callable(answer) else answer

    class Ticker:
        history_metadata = {"currency": "EUR"}
        info = property(lambda self: give("info"))

        def __init__(self, symbol):
            says.symbol = symbol

        def history(self, period, interval, auto_adjust):
            return give("history")

        def get_income_stmt(self, freq):
            return give("statement")

        get_balance_sheet = get_cashflow = get_income_stmt

        def get_news(self, count):
            return give("news")

    def search(query, **limits):
        response = give("search")
        return SimpleNamespace(response=response, quotes=response.get("quotes", []))

    monkeypatch.setattr(server.yf, "Ticker", Ticker)
    monkeypatch.setattr(server.yf, "Search", search)
    server._cache.clear()
    server._running.clear()
    return says


@pytest.fixture(scope="module")
def client():
    with TestClient(api_server.app) as client:
        yield client


@pytest.fixture
def rpc(client, monkeypatch):
    monkeypatch.setattr(mcp_auth_middleware, "MCP_API_KEY", KEY)

    def send(method, params=None, key=KEY):
        headers = {"accept": "application/json, text/event-stream", **({"x-mcp-api-key": key} if key else {})}
        return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers)

    return send


@pytest.fixture
def call(rpc):
    def send(tool, **arguments):
        response = rpc("tools/call", {"name": tool, "arguments": arguments})
        lines = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        result = json.loads(lines[-1])["result"]
        text = result["content"][0]["text"]
        return text if result.get("isError") else json.loads(text)

    return send


@pytest.mark.parametrize("key", [None, "wrong"])
def test_without_the_key_nothing_is_answered(rpc, yahoo, key):
    assert rpc("tools/call", {"name": "get_quote", "arguments": {"symbol": "MSFT"}}, key).status_code == 403 and yahoo.asked == []


def test_the_health_check_needs_no_key(rpc, client):
    assert client.get("/health").json() == {"status": "ok", "service": "mcp-yahoo-finance"}


def test_every_tool_only_reads(rpc):
    line = next(line for line in rpc("tools/list").text.splitlines() if line.startswith("data: "))
    tools = json.loads(line[6:])["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "find_symbol", "get_quote", "get_price_history", "get_financial_statements", "get_company_news",
    }  # fmt: skip
    assert all(tool["annotations"]["readOnlyHint"] and "personal use" in tool["description"] for tool in tools)


def test_a_name_gives_symbols(call, yahoo):
    match = {"symbol": "ETE.AT", "name": "National Bank of Greece S.A.", "exchange": "Athens", "type": "Equity"}
    assert call("find_symbol", query="National Bank of Greece") == {"matches": [match]}


def test_a_name_that_nobody_has(call, yahoo):
    yahoo.search = {"quotes": []}
    assert "found nothing" in call("find_symbol", query="zzqqxxy")


def test_a_search_that_failed_is_not_an_empty_one(call, yahoo):
    yahoo.search = {"finance": {"error": {"code": "Internal"}}}
    assert "cannot be reached" in call("find_symbol", query="Microsoft")


def test_a_name_in_other_letters_says_which_to_use(call, yahoo):
    yahoo.search = {"finance": {"result": None, "error": {"code": "Bad Request", "description": "Invalid Search Query"}}}
    assert "Latin letters" in call("find_symbol", query="Εθνική Τράπεζα")


def test_a_search_page_that_is_missing_is_no_unknown_symbol(call, yahoo):
    yahoo.search = HTTPError(404)
    assert "cannot be reached" in call("find_symbol", query="Microsoft")


def test_a_long_name_is_cut(call, yahoo):
    yahoo.search = {"quotes": [{**QUOTE, "longname": "n" * 500}]}
    yahoo.info = {**INFO, "longName": "n" * 500}
    assert len(call("find_symbol", query="n")["matches"][0]["name"]) == len(call("get_quote", symbol="N")["name"]) == 100


def test_a_quote(call, yahoo):
    quote = call("get_quote", symbol="ete.at")
    assert yahoo.symbol == "ETE.AT"
    assert (quote["price"], quote["currency"], quote["market_cap"], quote["change"]) == (15.42, "EUR", 13674431488, -0.140000)
    assert quote["price_time"] == "2026-12-22T17:14:43+02:00" and quote["delay_minutes"] == 15
    assert quote["pe_trailing"] is None and quote["dividend_yield_percent"] == 3.56


def test_a_price_in_pence_has_a_market_value_in_pounds(call, yahoo):
    yahoo.info = {**INFO, "currency": "GBp"}
    quote = call("get_quote", symbol="BP.L")
    assert (quote["currency"], quote["market_cap_currency"]) == ("GBp", "GBP")


@pytest.mark.parametrize("symbol", ["", "../x", "A/B", "A B", "A,B", "A?b=1", "MSFT\n", ".AT", "A" * 21])
def test_what_is_no_symbol_never_reaches_yahoo(call, yahoo, symbol):
    assert "symbol" in call("get_quote", symbol=symbol) and yahoo.asked == []


def test_history_with_a_missing_price(call, yahoo):
    history = call("get_price_history", symbol="ETE.AT")
    assert history["columns"] == ["time", "open", "high", "low", "close", "adjusted_close", "volume"]
    assert history["rows"][0] == ["2024-01-01", 15.5, 16, 15.25, 15.1235, 14.9, 2094965]
    assert history["rows"][-1][4] is None and history["currency"] == "EUR" and "shortened" not in history


def test_a_long_history_is_shortened_to_the_newest_and_says_so(call, yahoo):
    yahoo.history = prices(1000)
    history = call("get_price_history", symbol="ETE.AT", period="5y")
    assert len(history["rows"]) == 260 and history["rows"][-1][0] == "2026-09-26"
    assert "260 of 1000" in history["shortened"] and "longer interval" in history["shortened"]


def test_the_time_of_day_within_a_day(call, yahoo):
    assert call("get_price_history", symbol="ETE.AT", period="1d", interval="5m")["rows"][0][0] == "2024-01-01T00:00+02:00"


def test_a_short_interval_over_years_is_refused(call, yahoo):
    assert "1d, 5d, 1mo" in call("get_price_history", symbol="MSFT", period="5y", interval="5m") and yahoo.asked == []


@pytest.mark.parametrize("arguments", [{"period": "3y"}, {"interval": "1m"}])
def test_other_periods_and_intervals_are_refused(call, yahoo, arguments):
    assert "Input should be" in call("get_price_history", symbol="MSFT", **arguments) and yahoo.asked == []


@pytest.mark.parametrize(
    "error,sentence",
    [
        (YFTzMissingError("NOPE"), "does not know the symbol NOPE"),
        (YFPricesMissingError("NOPE", "", "No data found, symbol may be delisted"), "does not know the symbol NOPE"),
        (YFPricesMissingError("NOPE", "(period=1d)"), "no prices of NOPE for the period 1d"),
    ],
)
def test_no_prices(call, yahoo, error, sentence):
    yahoo.history = error
    assert sentence in call("get_price_history", symbol="NOPE", period="1d")


def test_a_statement(call, yahoo):
    ends = pd.to_datetime([f"{year}-12-31" for year in range(2025, 2018, -1)])
    yahoo.statement = pd.DataFrame([[1.5] * 7, [NAN] * 7, [2.81e11, NAN] + [3.0] * 5], index=["BasicEPS", "WriteOff", "TotalRevenue"], columns=ends)
    found = call("get_financial_statements", symbol="ETE.AT", statement="income")
    assert found["items"] == {"TotalRevenue": [281000000000, None, 3, 3, 3], "BasicEPS": [1.5] * 5}
    assert found["period_ends"][0] == "2025-12-31" and found["currency"] == "EUR" and "newest 5" in found["shortened"]


def test_no_statement(call, yahoo):
    assert "no such statement" in call("get_financial_statements", symbol="EURUSD=X", statement="balance")


def test_news_is_cut_and_only_links_to_the_web(call, yahoo):
    yahoo.news = [article(), article(canonicalUrl={"url": "javascript:alert(1)"}), article()]
    found = call("get_company_news", symbol="ETE.AT", limit=2)
    assert [a["link"] for a in found["articles"]] == ["https://finance.yahoo.com/a.html", None]
    assert len(found["articles"][0]["summary"]) == 400 and found["articles"][0]["publisher"] == "GuruFocus.com"


def test_no_news_and_too_many(call, yahoo):
    assert "no news for ETE.AT" in call("get_company_news", symbol="ETE.AT")
    assert "less than or equal to 20" in call("get_company_news", symbol="ETE.AT", limit=21)


@pytest.mark.parametrize(
    "error,sentence",
    [
        (HTTPError(404), "does not know the symbol MSFT"),
        (YFRateLimitError(), "refuses more requests"),
        (HTTPError(429), "refuses more requests"),
        (HTTPError(500), "cannot be reached"),
        (ConnectionError("secret detail"), "cannot be reached"),
    ],
)
def test_failures_become_sentences_and_are_not_kept(call, yahoo, error, sentence):
    yahoo.info = error
    answer = call("get_quote", symbol="MSFT")
    assert sentence in answer and "secret" not in answer and "find_symbol" not in answer
    yahoo.info = INFO
    assert call("get_quote", symbol="MSFT")["price"] == 15.42


@pytest.fixture
def slow(yahoo):
    """Yahoo answers only once this is set."""
    go_on = threading.Event()
    yahoo.info = lambda: go_on.wait(5) and INFO
    yield go_on
    go_on.set()


def test_an_answer_that_comes_too_late_is_there_for_the_next_question(yahoo, slow, monkeypatch):
    async def ask_twice():
        monkeypatch.setattr(server, "TIMEOUT", 0.05)
        with pytest.raises(ToolError, match="did not answer in time"):
            await server.get_quote("MSFT")
        slow.set()
        await asyncio.gather(*server._running.values())
        return await server.get_quote("MSFT")

    assert json.loads(asyncio.run(ask_twice()))["price"] == 15.42 and yahoo.asked == ["info"]


def test_the_same_question_is_asked_once_and_outlives_who_asked_first(yahoo, slow):
    async def ask_together():
        first, second = asyncio.create_task(server.get_quote("MSFT")), asyncio.create_task(server.get_quote("msft"))
        await asyncio.sleep(0.01)
        first.cancel()
        await asyncio.sleep(0.01)
        slow.set()
        return first, await second

    first, answer = asyncio.run(ask_together())
    assert first.cancelled() and json.loads(answer)["price"] == 15.42 and yahoo.asked == ["info"]


def test_when_too_many_wait_a_new_question_is_refused_at_once(yahoo, slow):
    async def ask_many():
        waiting = [asyncio.create_task(server.get_quote(f"S{number}")) for number in range(12)]  # 4 at work, 8 wait
        await asyncio.sleep(0.01)
        with pytest.raises(ToolError, match="Too many questions"):
            await server.get_quote("ONE-MORE")
        waiting.append(asyncio.create_task(server.get_quote("S0")))  # nothing new to ask
        await asyncio.sleep(0.01)
        slow.set()
        answers = await asyncio.gather(*waiting)
        await asyncio.sleep(0)
        return answers, await server.get_quote("ONE-MORE")

    answers, later = asyncio.run(ask_many())
    assert len(answers) == 13 and later and len(yahoo.asked) == 13


@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("find_symbol", {"query": "Microsoft"}),
        ("get_quote", {"symbol": "MSFT"}),
        ("get_price_history", {"symbol": "MSFT"}),
        ("get_financial_statements", {"symbol": "MSFT", "statement": "income"}),
        ("get_company_news", {"symbol": "MSFT"}),
    ],
)
def test_no_tool_uses_an_answer_that_yfinance_kept(call, yahoo, monkeypatch, tool, arguments):
    monkeypatch.setattr(YfData, "get", lambda self, *_: "a bad answer")
    YfData().cache_get("https://query2.finance.yahoo.com/")
    assert YfData.cache_get.cache_info().currsize == 1
    call(tool, **arguments)
    assert YfData.cache_get.cache_info().currsize == 0


def test_answers_are_kept_for_a_minute(call, yahoo, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(server, "time", SimpleNamespace(monotonic=lambda: now[0]))
    for symbol in ("MSFT", "msft", "ETE.AT"):
        call("get_quote", symbol=symbol)
    assert len(yahoo.asked) == 2
    now[0] += 61
    call("get_quote", symbol="MSFT")
    assert len(yahoo.asked) == 3


def test_the_kept_answers_are_bounded(call, yahoo, monkeypatch):
    monkeypatch.setattr(server, "MAX_CACHED", 2)
    for symbol in ("A", "B", "C", "A"):
        call("get_quote", symbol=symbol)
    assert len(server._cache) == 2 and len(yahoo.asked) == 4
