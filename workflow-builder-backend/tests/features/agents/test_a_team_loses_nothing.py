"""A member of a team that ends without a text still hands on what it has found."""

import pytest
from langchain_core.messages import HumanMessage

from app.features.workflow.agent_text import NOT_SUMMED_UP
from app.graph.nodes import crew_agent
from app.graph.nodes.agent_node import create_agent_node
from tests.features.agents.test_a_plan_of_an_agent_loses_nothing import blocks_it, breaks, finds, is_valid, look
from tests.features.approvals.agent_kit import agent_config, asks, call, fills_in_forms, in_agent_node
from tests.features.approvals.conftest import team  # noqa: F401
from tests.features.llm.test_unknown_tools import at_once  # noqa: F401


@pytest.fixture
def crew(team, monkeypatch):  # noqa: F811
    async def go(rounds: int = 1, where: str = "chat", **config) -> str:
        fills_in_forms(monkeypatch, team.model, go.asked, next_member="Ann", instruction="Go", finish=False)
        in_agent_node(monkeypatch, fallback_models=lambda *a, **k: [])
        members = {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": rounds}
        node = await create_agent_node(agent_config("crew", skill_approval_configs={}, crew_config=members, **config))
        result = await node({"messages": [HumanMessage("Go")], "actions": [], "invocations": {}, "channel_type": where})
        [go.feedback] = result["agent_feedback"].values()
        return result["messages"][-1].content

    go.asked = []
    return go


async def test_a_member_with_a_text_costs_no_more_calls(crew, team):  # noqa: F811
    team.says(look(1), "Lamps cost 5 euros.", "All done.")
    assert await crew() == "All done." and len(team.model.seen) == 3


async def test_one_that_uses_up_its_rounds_writes_down_its_findings(crew, team):  # noqa: F811
    rounds = crew_agent.MAX_TOOL_ROUNDS_PER_MEMBER
    team.says(*map(look, range(rounds + 1)), "Lamps cost 5 euros.", "All done.")
    assert await crew() == "All done." and len(team.ran) == rounds
    assert is_valid(team.model.seen[-2]) and "[Ann] Lamps cost 5 euros." in str(team.model.seen[-1][-1].content)


async def test_when_no_model_writes_them_down_its_tools_tell_them(crew, team):  # noqa: F811
    finds(team, "LAMPS COST 5 EUROS")
    team.says(look(1), "", "", "", "All done.")
    assert await crew() == "All done." and crew.feedback["status"] == "success"
    assert "LAMPS COST" in str(team.model.seen[-1][-1].content) and "--- begin" in str(team.model.seen[-1][-1].content)


@pytest.mark.parametrize("last", [["", "", "", "", ""], [breaks]])
async def test_so_they_do_to_the_person_when_nobody_answers(crew, team, last):  # noqa: F811
    finds(team, "LAMPS COST 5 EUROS")
    team.says(look(1), *last)
    assert await crew() == f"{NOT_SUMMED_UP}\n\n[Ann] LAMPS COST 5 EUROS"


async def test_not_what_the_guard_has_blocked(crew, team):  # noqa: F811
    finds(team, "LAMPS COST 5 EUROS")
    team.says(look(1), blocks_it)
    assert "LAMPS COST" not in await crew()


async def test_one_that_says_and_does_nothing_has_failed(crew, team):  # noqa: F811
    team.says("", "", "")
    assert "(no result)" not in await crew() and crew.feedback["status"].startswith("failure")


async def test_one_that_only_did_something_is_asked_nothing_more(crew, team):  # noqa: F811
    team.says(asks(call("create_note", "c1", text="x")), "", "All done.")
    assert await crew() == "All done." and len(team.model.seen) == 3
