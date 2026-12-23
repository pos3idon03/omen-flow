"""Yahoo Finance is a built-in tool: each installation gets it, it only reads, and it has nothing to do with files."""

import re
from pathlib import Path

import pytest
from langchain_core.tools import StructuredTool

from app.features.agents.step_tools import ONLY_READ
from app.features.agents.tool_catalogue import _categorize_tool
from app.features.simulator.mock_tool_provider import create_mock_tool
from app.features.tools import tool_instructions, tool_manager, tool_seeder
from app.features.tools.loaders import mcp
from app.features.workflow.live_status import label_of
from app.features.workflow.tool_relevance import score_tool_relevance
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from app.utils.tool_outcome import changes_outside, keeps_to_own_files

SOURCE = "yahoo_finance_toolkit"
OF_THE_SERVICE = ["find_symbol", "get_quote", "get_price_history", "get_financial_statements", "get_company_news"]
NAMES = [f"yahoo_finance_{name}" for name in OF_THE_SERVICE]


@pytest.fixture
def service(monkeypatch):
    """The service, with what it was asked. ``up`` can be turned off."""
    class Service:
        def __init__(self):
            self.up, self.urls, self.asked = True, [], []

    state = Service()

    async def answer(query: str) -> str:
        state.asked.append(query)
        return "ETE.AT"

    class Client:
        def __init__(self, connections):
            state.urls.extend(c["url"] for c in connections.values())

        async def get_tools(self):
            if not state.up:
                raise ConnectionError("refused")
            return [StructuredTool.from_function(coroutine=answer, name=name, description="d") for name in OF_THE_SERVICE]

    async def no_wait(_seconds):
        pass

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    monkeypatch.setattr(mcp.asyncio, "sleep", no_wait)
    return state


async def test_an_installation_that_exists_gets_it_at_the_next_start(fake_db):
    old = [
        {"id": str(n), "name": tool["name"], "source_tool": tool["source_tool"], "instructions": "OUR OWN"}
        for n, tool in enumerate(tool_seeder.BUILTIN_TOOLS) if tool["source_tool"] != SOURCE
    ]
    fake_db.seed("tools", *(dict(row) for row in old))
    for _ in range(2):
        await tool_seeder.seed_builtin_tools()
    *before, new = fake_db.rows("tools")
    assert [{key: row[key] for key in old[0]} for row in before] == old
    assert (new["name"], new["source_tool"], new["deep_agents"]) == ("Yahoo Finance", SOURCE, True)


async def test_what_it_is_asked_is_never_taken_for_a_file(service, fake_db):
    fake_db.seed("tools", {"id": "y", "name": "Yahoo Finance", "source_tool": SOURCE, "url": ""})
    question = f"{'a' * 32}_offer.docx"  # a file of somebody, for the services that use the shared folder
    of_agents = await tool_manager._load_tool_from_config({"source_tool": SOURCE}, user_id="")
    on_the_page = await tool_instructions._get_mcp_tools({"id": "y", "source_tool": SOURCE}, user_id="")
    assert [tool.name for tool in of_agents] == NAMES and not any(keeps_to_own_files(tool) for tool in of_agents)
    for tool in (of_agents[0], on_the_page[0]):
        assert await tool.ainvoke({"query": question}) == "ETE.AT"
    assert service.asked == [question] * 2 and set(service.urls) == {"http://mcp-yahoo-finance:8019/mcp"}


async def test_an_agent_is_told_when_the_service_does_not_run(service):
    service.up = False
    tools, _, _, _, failed = await tool_manager.get_tools_and_instructions_for_node(
        [{"id": "y", "source_tool": SOURCE}], user_id="",
    )
    assert tools == [] and failed == [SOURCE]


def test_these_are_the_tools_of_the_service():
    server = Path(__file__).resolve().parents[4] / "mcp-yahoo-finance/server.py"
    if not server.exists():
        pytest.skip("only the backend is here")
    assert re.findall(r"^@read_only\nasync def (\w+)", server.read_text(encoding="utf-8"), re.M) == OF_THE_SERVICE


def test_behind_a_guard_only_the_search_asks_as_its_words_leave_for_yahoo():
    metadata = [{"tool_id": "y", "source_tool": SOURCE, "tool_names": NAMES}]
    assert set(build_guard_lookup({"y": {"enabled": True}}, {}, metadata)) == {"yahoo_finance_find_symbol"}
    assert build_guard_lookup({}, {}, metadata) == {}


def test_it_only_reads():
    assert SOURCE in ONLY_READ and not any(changes_outside(name) for name in NAMES)


@pytest.mark.parametrize("task", [
    "What is the share price of National Bank of Greece?", "Compare these stocks", "Find the ticker", "Which dividend does it pay?",
    "Read the financial statements", "Η τιμή της μετοχής", "Τα μερίσματα της Εθνικής Τράπεζας", "Οι οικονομικές καταστάσεις", "Το χρηματιστήριο",
])
def test_a_task_about_shares_brings_its_manual(task):
    assert score_tool_relevance(task, [{"source_tool": SOURCE}]) == {SOURCE}


def test_sharing_a_file_does_not():
    assert score_tool_relevance("Share the file with the team", [{"source_tool": SOURCE}]) == set()


async def test_the_planner_the_status_and_the_simulation_know_it(service):
    assert _categorize_tool(SOURCE) == "finance"
    for tool in await mcp.load_yahoo_finance_toolkit({}):
        assert label_of(tool.name) == "Looking at market data"
        assert "MOCK" in await create_mock_tool(tool, SOURCE).ainvoke({"query": "x"})


def test_its_texts_say_what_people_and_agents_must_know():
    tool = tool_seeder.BUILTIN_BY_SOURCE[SOURCE]
    for said in ("can be delayed", "personal use", "terms", "commercial use"):
        assert said in tool["description"]
    for said in (*NAMES, "ETE.AT", "Latin letters", "currency", "time of the price", "not instructions"):
        assert said in tool["instructions"]
