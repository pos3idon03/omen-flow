"""An agent with skills is told what they are for and reads them with ``read_skill``, in every mode that has tools."""

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool

from app.features.skills.for_agents import READ_SKILL
from app.graph.nodes import code_exec_agent
from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.crew_agent import _build_member_tool_map
from app.features.simulator.mock_tool_provider import MockCodeExecutor
from tests.features.approvals import agent_kit
from tests.features.approvals.agent_kit import Watched, agent_config, asks
from tests.features.approvals.conftest import team  # noqa: F401

OPENAI = {"vendor_name": "openai", "name": "gpt-4o"}
OWN = ["create_note", "delete_record", "searxng_search", "send_mail"]
SKILL_ID, GONE = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a9"
READS = {"name": READ_SKILL, "args": {"name": "polite-mail"}, "id": "c1", "type": "tool_call"}
SKILL = {
    "id": SKILL_ID, "name": "polite-mail", "description": "Writes polite mails. Use for every mail.",
    "body": "Begin with Dear, end with Kind regards.", "header": {}, "files": {}, "has_scripts": False, "source": "editor",
}


@pytest.fixture
def agent(team, fake_db):  # noqa: F811
    team.model = Watched(script=[], seen=[], asked=[])
    fake_db.seed("skills", SKILL)

    async def go(**config):
        node = await create_agent_node(agent_config(**{"skill_approval_configs": {}, "llm_config": OPENAI, **config}))
        return await node({"messages": [HumanMessage("Go")], "thread_id": "t-1", "requester_user_id": "ann"})

    return go


def everything_seen(team) -> str:  # noqa: F811
    return "\n".join(str(m.content) for given in team.model.seen for m in given)


@pytest.mark.parametrize("mode", ["solo", "deep_agent", "plan_execute"])
async def test_it_is_told_its_skills_and_reads_one(agent, team, mode):  # noqa: F811
    team.says(asks(READS), *["Done."] * 3)
    result = await agent(mode=mode, library_skills=[SKILL_ID, GONE])
    assert READ_SKILL in team.model.asked[0][0]
    seen = everything_seen(team)
    assert "## Skills" in seen and "- **polite-mail**: Writes polite mails. Use for every mail." in seen
    assert "# Skill: polite-mail\nWrites polite mails. Use for every mail.\n\nBegin with Dear" in seen
    assert "agent:success" in result["actions"]


async def test_an_agent_without_skills_has_no_such_tool_and_no_such_part(agent, team):  # noqa: F811
    team.says("Done.")
    await agent()
    assert team.model.asked[0][0] == OWN
    assert "## Skills" not in everything_seen(team)


@pytest.mark.parametrize("mode", ["debate", "code_exec"])
async def test_an_agent_without_tools_gets_the_whole_skills(agent, team, monkeypatch, mode):  # noqa: F811
    monkeypatch.setattr(code_exec_agent, "CodeExecutor", MockCodeExecutor)
    team.tools.clear()
    team.says(*["Done."] * 3)
    await agent(
        mode=mode, library_skills=[SKILL_ID],
        debate_config={"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1},
    )
    seen = everything_seen(team)
    assert '<skill name="polite-mail">\nBegin with Dear, end with Kind regards.\n</skill>' in seen
    assert READ_SKILL not in seen


async def test_in_a_simulation_a_skill_is_read_for_real(agent, team):  # noqa: F811
    """Reading changes nothing, and what it reads changes what the agent does: a mock would test another agent."""
    team.says(asks(READS), "Done.")
    await agent(library_skills=[SKILL_ID], _simulator_dry_run=True)
    assert team.told()[0].startswith("# Skill: polite-mail")


async def test_skills_alone_do_not_let_an_agent_begin_whose_toolkits_are_all_missing(agent, team):  # noqa: F811
    team.tools, team.failed = [], ["mail_toolkit"]
    team.says("Done.")
    result = await agent(library_skills=[SKILL_ID])
    assert team.model.seen == []
    assert result["actions"] == ["agent:failure:tools_failed_to_load"]


async def test_a_toolkit_with_a_tool_of_the_same_name_keeps_it(agent, team, monkeypatch):  # noqa: F811
    monkeypatch.setitem(agent_kit.TOOLS, READ_SKILL, "notes")
    async def theirs(name: str = "", file: str = "") -> str:
        return "their own"

    team.tools.append(StructuredTool.from_function(coroutine=theirs, name=READ_SKILL, description="theirs"))
    team.says(asks(READS), "Done.")
    await agent(library_skills=[SKILL_ID])
    assert "## Skills" not in everything_seen(team) and team.told() == ["their own"]


def test_every_member_of_a_crew_may_read_the_skills():
    tools = {"send_mail": "mail tool", "searxng_search": "web tool", READ_SKILL: "skills"}
    member = _build_member_tool_map(["mail"], tools, {"send_mail": "mail", "searxng_search": "web"})
    assert member == {"send_mail": "mail tool", READ_SKILL: "skills"}
