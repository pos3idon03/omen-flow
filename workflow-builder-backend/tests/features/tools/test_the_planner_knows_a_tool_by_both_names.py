"""The catalogue shows a tool with two names, and the model may recommend it by either. The app goes on with its own."""

import json

import pytest

from app.features.agents import agent_planner_manager

LINKS = "File Download Links"
KEY = "file_download_toolkit"


@pytest.fixture
def plan(fake_db, monkeypatch):
    """Run the planner with this analysis of the model. Returns the events by type, and what the model was asked."""
    fake_db.seed("tools", {"id": "1", "name": LINKS, "description": "Gives files out", "source_tool": KEY})
    fake_db.seed("tools", {"id": "2", "name": "Weather", "description": "", "source_tool": "mcp"})
    fake_db.seed("tools", {"id": "3", "name": "CRM", "description": "", "source_tool": "mcp"})
    fake_db.seed("tools", {"id": "4", "name": "Notes", "description": "", "source_tool": None})

    async def go(analysis=None, **request):
        asked = []

        async def invoke(llm, system_prompt, user_prompt):
            asked.append(system_prompt)
            return json.dumps(analysis) if analysis is not None and len(asked) == 1 else "# Prompt"

        monkeypatch.setattr(agent_planner_manager, "init_chat_llm_from_db", lambda config: None)
        monkeypatch.setattr(agent_planner_manager, "_invoke_llm", invoke)
        events = [json.loads(line[6:]) async for line in agent_planner_manager.stream_agent_planner("go", [], **request)]
        assert "error" not in [event["type"] for event in events], events
        return {event["type"]: event for event in events}, asked

    return go


def named(*names):
    return [{"name": name, "reason": "r"} for name in names]


@pytest.mark.parametrize("recommended,expected", [
    (named(KEY), named(LINKS)),
    (named(f" {KEY.upper()} "), named(LINKS)),
    (named("file download links "), named(LINKS)),
    (named(KEY, "Weather", LINKS), named(LINKS, "Weather")),  # the first of two that become the same
    (named("Unknown"), named("Unknown")),
    (named("mcp"), named("mcp")),  # of two tools: nobody knows which
    (named(""), named("")),
    ([KEY, None, {"reason": "r"}, {"name": 5}, *named(KEY)], [KEY, None, {"reason": "r"}, {"name": 5}, *named(LINKS)]),
    ("none", "none"),
    (None, None),
])
async def test_what_the_model_recommends_gets_the_name_of_the_app(plan, recommended, expected):
    events, _ = await plan({"recommended_tools": recommended})
    asks = events["awaiting_tool_selection"]
    assert asks["recommended_tools"] == expected == asks["planner_analysis"]["recommended_tools"]
    events, asked = await plan({"recommended_tools": recommended}, skip_tool_selection=True)
    assert events["result"]["recommended_tools"] == expected
    assert json.dumps({"recommended_tools": expected}, indent=2) in asked[1]


async def test_an_analysis_without_tools_stays_so(plan):
    events, _ = await plan({"logic_archetype": "x"})
    assert events["awaiting_tool_selection"]["recommended_tools"] == []


@pytest.mark.parametrize("ticked", [LINKS, KEY])
@pytest.mark.parametrize("recommended", [LINKS, KEY])
async def test_the_tool_that_was_ticked_is_in_the_prompt(plan, ticked, recommended):
    """A page that was open before still sends the other name."""
    events, [asked] = await plan(
        planner_analysis={"recommended_tools": named(recommended, "Weather")}, selected_tool_names=[ticked],
    )
    assert events["result"]["recommended_tools"] == named(LINKS)
    assert events["result"]["selected_tool_names"] == [LINKS]
    assert f"**{LINKS}** ({KEY})" in asked and "Weather" not in asked
