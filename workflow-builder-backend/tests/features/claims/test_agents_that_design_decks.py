"""Real agents with the tools for designed decks: the check knows their material, and the rest of the app knows the tools."""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.features.claims import check
from app.features.claims.check import CHECKED, NOT_CHECKED, STILL_OPEN, keep_to_material
from app.features.simulator.mock_tool_provider import MOCK_RESPONSES
from app.features.tools.loaders import mcp
from app.features.tools.tool_seeder import BUILTIN_BY_SOURCE
from app.features.workflow import tool_relevance, workflow_executor
from app.graph.nodes.agent_node import output_validator, solo_loop
from app.graph.nodes.agent_node.schema_utils import link_tool_for
from app.graph.nodes.agent_node.tool_execution import execute_single_tool
from app.utils.config import get_checked_tool_timeout
from app.utils.tool_classifier import READ_ONLY_TOOLS, is_write_tool
from app.utils.tool_outcome import changes_outside, clearly_refused
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import IN_APP, agent_config, asks, call, fills_in_forms, one_agent
from tests.features.approvals.conftest import agent, answer, flow, rows, run, team, work  # noqa: F401

DESIGN, REVISE, READ = "powerpoint_design_presentation", "powerpoint_revise_presentation", "powerpoint_read_presentation_plan"
CLAIM = "Tourism supports the prices."
READY = '"a.pptx" is ready, with 1 slides:\n1. Prices\nGive the user a download link for this file.'
REFUSED = "The deck was not made. Correct this and call design_presentation again with the whole plan:\n- Slide 1: \"title\" is missing."


@pytest.fixture
def decks(team, monkeypatch):  # noqa: F811
    """The agents of ``team`` can design decks. Holds the notes of what was made."""
    made: list[str] = []

    async def design(filename: str, slides: list) -> str:
        made.append(slides[0]["notes"])
        return READY

    tool = StructuredTool.from_function(coroutine=design, name=DESIGN, description="d")
    tool.handle_tool_error = lambda error: f"Error: {error}"
    keep_to_material(tool)
    monkeypatch.setitem(agent_kit.TOOLS, DESIGN, "decks")
    team.tools.append(tool)
    return made


def design(call_id: str, notes: str = CLAIM):
    return asks(call(DESIGN, call_id, filename="a.pptx", slides=[{"type": "cover", "title": "x", "notes": notes}]))


def finds(*numbers: int) -> str:
    return json.dumps({"facts": True, "invent": "", "unsupported": numbers, "wrong": []})


SKILLS = {"skills": [{"id": s, "name": s} for s in ("mail", "crm", "web", "notes", "decks")]}


@pytest.mark.parametrize("mode", ["solo", "plan_execute", "crew", "deep_agent"])
async def test_an_agent_corrects_its_deck_in_each_mode(mode, agent, team, decks, monkeypatch):  # noqa: F811
    """The check sees the message of the user and what the tools of the agent have said."""
    fills_in_forms(
        monkeypatch, team.model, steps=["Make the deck"], next_member="Ann", instruction="Make the deck", finish=False,
    )
    team.says(
        asks(call("create_note", "n1", text="x")), design("d1"), finds(1), finds(1), design("d2", "We look at the prices today."), finds(),
        *["Here is your deck."] * 4,
    )
    await agent(mode, **SKILLS)
    assert decks == ["We look at the prices today."]
    [first, _, second] = [seen[-1].content for seen in team.model.seen if "SENTENCES\n" in str(seen[-1].content)]
    for text in ("Send the mail", "create_note worked"):
        assert text in first.split("SENTENCES\n")[0]
    assert CLAIM in first and CLAIM not in second, "its own claims are no material"
    results = {m.tool_call_id: m.content for seen in team.model.seen for m in seen if isinstance(m, ToolMessage)}
    assert CLAIM in results["d1"] and "was not made" in results["d1"] and NOT_CHECKED not in results["d2"]


async def test_a_deck_that_a_reviewer_approved_is_checked_too(flow, team, decks, answer):  # noqa: F811
    """The rounds count over the pauses, so a reviewer is asked three times at most."""
    await flow.compile(one_agent(agent_config(skill_approval_configs={"decks": IN_APP}, **SKILLS)))
    team.says(asks(call("create_note", "n1", text="x")), design("d1"))
    assert (await workflow_executor.execute_workflow("wf-1", "Prices rose 4.8%", thread_id="t-1"))["interrupted"]
    for again in (design("d2"), design("d3")):
        team.says(finds(1), finds(1), again)
        await answer()
        assert decks == []
    team.says(finds(1), finds(1), "Made. Please check the sentence on tourism.")
    await answer()
    assert decks == [CLAIM]
    assert any(STILL_OPEN in text for text in team.told())
    question = next(seen[-1].content for seen in team.model.seen if "SENTENCES\n" in str(seen[-1].content))
    assert "Prices rose 4.8%" in question and "create_note worked" in question


@pytest.mark.parametrize("general,own", [(None, 120), ("200", 200)])
async def test_only_a_checked_tool_may_take_longer_than_the_others(monkeypatch, general, own):
    if general:
        monkeypatch.setenv("TOOL_TIMEOUT", general)
    assert get_checked_tool_timeout() == own
    monkeypatch.setattr(check, "get_checked_tool_timeout", lambda: 5)

    async def slow() -> str:
        await asyncio.sleep(0.2)
        return READY

    tools = {name: StructuredTool.from_function(coroutine=slow, name=name, description="d") for name in (DESIGN, "powerpoint_add_slide")}
    said = {name: (await execute_single_tool(call(name, "c1"), tools, "A", tool_timeout=0.05)).content for name in tools}
    assert said[DESIGN] == READY and "timed out after 0.05s" in said["powerpoint_add_slide"]


async def test_the_loader_wraps_the_tools(monkeypatch):
    async def service(runtime=None, **arguments):
        return [{"type": "text", "text": REFUSED}], None

    class Client:
        def __init__(self, connections):
            assert connections["powerpoint"]["sse_read_timeout"] >= max(300, get_checked_tool_timeout())

        async def get_tools(self):
            return [StructuredTool(
                name="design_presentation", description="d", args_schema={"type": "object", "properties": {"filename": {"type": "string"}}},
                coroutine=service, response_format="content_and_artifact",
            )]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    [tool] = await mcp.load_powerpoint_toolkit({})
    said = await tool.ainvoke({"filename": "a.pptx"})
    assert tool.name in CHECKED and said == f"Error: {REFUSED}" and clearly_refused(said)


def test_which_of_the_tools_write():
    assert is_write_tool(DESIGN) and is_write_tool(REVISE) and changes_outside(DESIGN) and changes_outside(REVISE)
    assert READ in READ_ONLY_TOOLS["powerpoint_toolkit"] and not changes_outside(READ)


@pytest.mark.parametrize("text", ["Error: The deck was made, but the answer was lost.", "Error: Nothing was changed yet, or maybe it was"])
def test_only_the_words_of_the_service_say_that_nothing_was_done(text):
    assert not clearly_refused(text)


LINKS = dict.fromkeys(["get_excel_download_link", "get_powerpoint_download_link", "get_document_download_link"])


def after(*results: tuple[str, str]) -> list:
    return [HumanMessage("Go"), *(ToolMessage(text, tool_call_id=str(at), name=name) for at, (name, text) in enumerate(results)), AIMessage("Done")]


@pytest.mark.parametrize("results,missed", [
    ([(DESIGN, READY)], True),
    ([(REVISE, READY)], True),
    ([(DESIGN, f"Error: {REFUSED}")], False),
    ([(READ, '{"title": "A"}')], False),
    ([(DESIGN, READY), ("get_powerpoint_download_link", "https://storage.example/a.pptx")], False),
])
def test_a_link_is_asked_for_only_after_a_deck_was_made(results, missed):
    messages = after(*results)
    used = output_validator._get_tools_used(messages)
    assert solo_loop._missed_download_link(messages, LINKS) is missed
    assert output_validator._has_creation_without_download(used, LINKS) == ("get_powerpoint_download_link" if missed else None)


def test_the_link_is_for_the_deck_that_was_made():
    messages = after((DESIGN, READY))
    assert link_tool_for([DESIGN], LINKS) == "get_powerpoint_download_link"
    assert solo_loop._extract_created_filename(messages) == "a.pptx"
    assert solo_loop._file_workflow_is_mature([DESIGN])


def test_the_manual_begins_with_the_designed_deck():
    for part in ("instructions", "reference", "recipes"):
        text = BUILTIN_BY_SOURCE["powerpoint_toolkit"][part]
        assert text.index(DESIGN) < text.index("## Other High-Level Tools" if part != "recipes" else "Diagrams")
        assert all(name in text for name in (REVISE, READ, "get_powerpoint_download_link")) and "PREFERRED tool for creating full" not in text


def test_a_dry_run_has_answers_for_them():
    mocks = MOCK_RESPONSES["powerpoint_toolkit"]
    assert "is ready" in str(mocks["design_presentation"]) and "slides" in mocks["read_presentation_plan"]


@pytest.mark.parametrize("text", ["Make a pitch deck", "Two presentations", "Φτιάξε μια παρουσίαση", "δέκα διαφάνειες"])
def test_a_task_about_decks_needs_the_toolkit(text):
    [pattern] = [rule[0] for rule in tool_relevance._KEYWORD_TO_SOURCES if rule[1] == ["powerpoint_toolkit"]]
    assert pattern.search(text)
