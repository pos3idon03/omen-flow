"""Every tool of a guarded skill asks, except the project's own tools on a list of exact names."""

import ast
from pathlib import Path

import pytest
from langchain_core.tools import StructuredTool

from app.features.tools import file_download_tool, sandbox_tool
from app.features.tools.loaders import searxng
from app.graph.nodes.agent_node import factory
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from app.utils.tool_classifier import READ_ONLY_TOOLS
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, one_agent
from tests.features.approvals.test_waiting_question_decides import say

REPOSITORY = Path(__file__).resolve().parents[4]
SERVERS = {
    "excel_toolkit": ("excel", "excel-mcp/src/excel_mcp/server.py"),
    "word_toolkit": ("word", "word-mcp/src/word_mcp/server.py"),
    "powerpoint_toolkit": ("powerpoint", "powerpoint-mcp/src/powerpoint_mcp/server.py"),
}


def guarded(*skills):
    """The names that ask. ``skills`` are (source, tool names), all guarded, the first one's tools are kept."""
    metadata = [{"tool_id": str(n), "source_tool": source, "tool_names": names} for n, (source, names) in enumerate(skills)]
    names = {name: skill["tool_id"] for skill in reversed(metadata) for name in skill["tool_names"]}
    return set(build_guard_lookup({skill["tool_id"]: IN_APP for skill in metadata}, names, metadata))


@pytest.mark.parametrize("name", [
    "fetch_and_store", "list_and_buy", "view_and_sign", "get_records", "search", "check_out_cart", "query", "send_mail",
])
def test_a_name_says_nothing(name):
    assert guarded(("", [name])) == {name}


def test_the_listed_tools_do_not_ask_and_only_from_their_own_source():
    for source, names in READ_ONLY_TOOLS.items():
        assert guarded((source, sorted(names))) == set()
        for other in ("", "file_download_toolkit", "markitdown_toolkit"):
            assert guarded((other, sorted(names))) == set(names)
            assert guarded((source, sorted(names)), (other, sorted(names))) == set(names)
            assert guarded((other, sorted(names)), (source, sorted(names))) == set(names)


def test_without_knowing_the_source_a_listed_name_asks():
    assert set(build_guard_lookup({"s": IN_APP}, {"searxng_search": "s"})) == {"searxng_search"}


async def test_the_listed_names_are_those_of_real_tools():
    assert {(await getattr(searxng, f"load_{source}")({})).name for source in READ_ONLY_TOOLS if "searxng" in source} == {
        name for source, names in READ_ONLY_TOOLS.items() if "searxng" in source for name in names
    }
    sandbox = {tool.name for tool in sandbox_tool.create_sandbox_tools()[0]}
    assert len(sandbox) == 4 and guarded(("sandbox_toolkit", sorted(sandbox))) == sandbox
    downloads = {tool.name for tool in file_download_tool.create_file_download_tools()}
    assert len(downloads) == 4 and guarded(("file_download_toolkit", sorted(downloads))) == downloads


@pytest.mark.parametrize("source", SERVERS)
def test_the_listed_names_are_those_of_the_file_services(source):
    prefix, path = SERVERS[source]
    if not (REPOSITORY / path).exists():
        pytest.skip("only the backend is here")
    tree = ast.parse((REPOSITORY / path).read_text())
    tools = {f"{prefix}_{f.name}" for f in tree.body if isinstance(f, ast.AsyncFunctionDef) and f.decorator_list}
    assert READ_ONLY_TOOLS[source] < tools


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_an_agent_is_asked_about_a_custom_tool_with_a_listed_name(flow, team, rows, monkeypatch, mode):
    monkeypatch.setattr("tests.features.approvals.agent_kit.SOURCES", {})
    await flow.compile(one_agent(agent_config(mode)))
    team.says(asks(call("searxng_search", "c1")))
    assert (await say())["interrupted"] and team.ran == [] and len(rows("pending")) == 1


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
async def test_a_listed_tool_runs_at_once(flow, team, rows, mode):
    await flow.compile(one_agent(agent_config(mode)))
    team.says(asks(call("searxng_search", "c1")), "Found.")
    assert not (await say()).get("interrupted") and team.ran == [("searxng_search", {})] and rows() == []


# -- the download link that is made when the model forgets it --------------------------------------------------------------------


@pytest.fixture
def files(team, monkeypatch):
    """An agent that makes a workbook. ``team.ran`` has the links that were made."""
    async def create() -> str:
        return "Created workbook 'a.xlsx'"

    async def link(filename: str) -> str:
        team.ran.append(filename)
        return f"[{filename}](https://files.example/a)"

    tools = [StructuredTool.from_function(coroutine=f, name=name, description=name) for f, name in (
        (create, "excel_create_workbook"), (link, "get_excel_download_link"),
    )]

    async def load(*args, **kwargs):
        metadata = [{"tool_id": "links", "name": "Links", "source_tool": "file_download_toolkit",
                     "tool_names": ["get_excel_download_link"]}]
        return tools, [], metadata, {"excel_create_workbook": "excel", "get_excel_download_link": "links"}, []

    monkeypatch.setattr(factory, "load_tools_and_instructions", load)


@pytest.mark.parametrize("guard,made", [(IN_APP, []), ({"enabled": False}, ["a.xlsx"])])
async def test_no_link_is_made_behind_the_reviewers_back(flow, files, team, rows, guard, made):
    await flow.compile(one_agent(agent_config(skill_approval_configs={"links": guard})))
    team.says(asks(call("excel_create_workbook", "c1")), "I made it.", "It is ready.")
    assert not (await say()).get("interrupted")
    assert team.ran == made and rows() == []


async def test_the_model_can_still_ask_for_the_link(flow, files, team, rows, answer):
    await flow.compile(one_agent(agent_config(skill_approval_configs={"links": IN_APP})))
    team.says(
        asks(call("excel_create_workbook", "c1")), "I made it.",
        asks(call("get_excel_download_link", "c2", filename="a.xlsx")), "Here it is.",
    )
    assert (await say())["interrupted"] and team.ran == []
    await answer()
    assert team.ran == ["a.xlsx"]


# -- a toolkit that could not be loaded when the agent was made, and can be when it gets a file ---------------------------------


@pytest.fixture
def reader(team, monkeypatch):
    """MarkItDown is back by the time an agent gets a file. ``team.ran`` has what it read."""
    async def read(uri: str) -> str:
        team.ran.append(uri)
        return "its text"

    async def load(*args, **kwargs):
        metadata = [{"tool_id": "files", "name": "MarkItDown", "source_tool": "markitdown_toolkit", "tool_names": []}]
        return list(team.tools), [], metadata, {}, ["markitdown_toolkit"]

    async def back(_cfg):
        return [StructuredTool.from_function(coroutine=read, name=READ, description="reads a file")]

    monkeypatch.setattr(factory, "load_tools_and_instructions", load)
    monkeypatch.setattr("app.features.tools.loaders.mcp.load_markitdown_toolkit", back)


READ = "markitdown_convert_to_markdown"
A_FILE = "Read it.\n\n[Word document 'a.docx' uploaded for MarkItDown processing, shared_filename: a.docx, uri: \"file:///workdir/a.docx\"]"


@pytest.mark.parametrize("mode,settings,read", [
    ("solo", {"skill_approval_configs": {"files": IN_APP}}, []),
    ("plan_execute", {"skill_approval_configs": {"files": IN_APP}}, []),
    ("deep_agent", {"skill_approval_configs": {"files": IN_APP}}, []),
    ("deep_agent", {"skill_approval_configs": {}, "deep_agent_config": {"interrupt_tools": ["files"]}}, []),
    ("solo", {"skill_approval_configs": {"files": {"enabled": False}}}, ["a.docx"]),
    ("deep_agent", {"skill_approval_configs": {}}, ["a.docx"]),
])
async def test_a_guarded_toolkit_does_not_come_back_without_its_guard(flow, reader, team, mode, settings, read, monkeypatch):
    async def plan(**kwargs):
        return [], ["Read the file"]

    monkeypatch.setattr("app.graph.nodes.plan_execute_agent._generate_plan", plan)
    await flow.compile(one_agent(agent_config(mode, **settings)))
    team.says(asks(call(READ, "c1", uri="a.docx")), *["I am done."] * 6)
    await say(A_FILE)
    assert team.ran == read
