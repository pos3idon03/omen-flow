"""What tools have answered is shown only to a signed-in user in our own app. Everybody else gets what models have said."""

import pytest

from app.features.workflow import agent_tester, node_tester, workflow_executor
from app.features.workflow.agent_text import NOT_SUMMED_UP, TOOLS_WORKED
from app.graph.nodes.agent_node import factory
from tests.features.agents.plan_story import PlanStory, ends
from tests.features.agents.test_a_plan_of_an_agent_loses_nothing import agent, breaks, finds, look  # noqa: F401
from tests.features.agents.test_a_team_loses_nothing import crew  # noqa: F401
from tests.features.approvals.agent_kit import TOOLS, agent_config, asks, call, one_agent
from tests.features.approvals.conftest import agents, flow, run, team, work  # noqa: F401
from tests.features.llm.test_unknown_tools import at_once  # noqa: F401
from tests.features.workflow.test_only_replies_reach_a_channel import from_slack  # noqa: F401
from tests.features.workflow.test_run_origin import origins, said, steps  # noqa: F401

SECRET = "internal margin 40%"


@pytest.mark.parametrize("where", ["telegram", "slack", "trigger", "simulator_v2", "", None])
@pytest.mark.parametrize("last", [["", "", "", "", ""], [breaks, breaks]])
async def test_it_is_not_shown_elsewhere_but_models_get_it(agent, team, where, last):  # noqa: F811
    finds(team, SECRET)
    team.says(look(1), *last)
    told = (await agent(where=where))[-1].content
    assert told == f"{NOT_SUMMED_UP}\n\n{TOOLS_WORKED}" and SECRET in str(agent.seen[-1][-1].content)


async def test_what_models_have_said_is_told_everywhere(agent, team):  # noqa: F811
    finds(team, SECRET)
    team.says(look(1), "Lamps cost 5 euros.", look(2), breaks, breaks)
    told = (await agent(steps=["a", "b"], where="telegram"))[-1].content
    assert told == f"{NOT_SUMMED_UP}\n\nLamps cost 5 euros.\n\n{TOOLS_WORKED}"


async def test_so_with_a_team(crew, team):  # noqa: F811
    finds(team, SECRET)
    team.says(look(1), breaks)
    assert await crew(where="slack") == f"{NOT_SUMMED_UP}\n\n[Ann] {TOOLS_WORKED}"


async def test_links_to_finished_files_are_still_told(agent, team, monkeypatch):  # noqa: F811
    monkeypatch.setitem(TOOLS, "get_pdf_download_link", "web")
    finds(team, f"[a.pdf](https://files.example/a.pdf) {SECRET}")
    team.tools = [t.model_copy(update={"name": "get_pdf_download_link"}) if t.name == "searxng_search" else t for t in team.tools]
    team.says(asks(call("get_pdf_download_link", "c1", text="x")), breaks, breaks)
    told = (await agent(where="telegram"))[-1].content
    assert "[a.pdf](https://files.example/a.pdf)" in told and SECRET not in told


# -- where a run says that it was started in the app ----------------------------------------------------------------------


@pytest.fixture
def seen(monkeypatch):
    """Whether the agent at work may show it, each time."""
    origins, real = [], factory._work_on

    async def work_on(agent, state, *args):  # noqa: F811
        origins.append(state.get("channel_type") == "chat")
        return await real(agent, state, *args)

    monkeypatch.setattr(factory, "_work_on", work_on)
    return origins


async def test_the_chat_of_an_agent_and_a_bot_on_the_same_thread(agents, team, fake_redis, seen):  # noqa: F811
    team.says(*["Hi."] * 4)
    await agent_tester.run_agent_to_stream("r1", "a-1", "go", "t-1", requester_user_id="u")
    assert [e async for e in agent_tester.run_standalone_agent_stream("a-1", "go", "t-1")][-1]["type"] == "done"
    assert seen == [True, False], "the saved state of the run before does not count"


async def test_a_workflow_from_the_chat_and_from_a_schedule(flow, team, fake_redis, seen):  # noqa: F811
    await flow.compile(one_agent(agent_config()))
    team.says(*["Hi."] * 4)
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1", requester_user_id="u")
    await workflow_executor.execute_workflow("wf-1", "go", "t-1", requester_user_id="u")
    assert seen == [True, False]


async def test_a_workflow_from_slack(from_slack, team, seen):  # noqa: F811
    team.says("Hi.", "Hi.")
    await from_slack("solo")
    assert seen == [False]


async def test_the_test_of_a_node_in_the_builder():
    assert node_tester._build_initial_state("go")["channel_type"] == "chat"


async def test_a_step_of_a_plan_belongs_to_the_one_who_started_the_plan(fake_db, fake_redis, monkeypatch):
    story = PlanStory(fake_db, fake_redis, monkeypatch)
    await story.go([ends("One."), ends("Two."), ends("Three.")])
    assert all('"channel_type": "chat"' in given for given in story.given) and len(story.given) == 3
