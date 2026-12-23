"""A workflow of the workflow planner asks before each call of a tool that may act on real accounts."""

import json

import pytest

from app.dal import workflow_dal
from app.features.agents.tool_catalogue import entry_of
from app.features.workflow import workflow_manager
from app.features.workflow_planner.builder import build_bundle
from app.features.workflow_planner.checks import find_problems
from app.features.workflow_planner.plan import check_plan
from tests.features.approvals.agent_kit import asks, call
from tests.features.workflow_planner.demo_plans import agent, plan

MAIL = {"id": "mail", "name": "Gmail", "source_tool": None, "tool_type": "mcp", "url": "https://mail.example/mcp"}


@pytest.fixture
def planned(client, fake_db, flow, monkeypatch):
    """Import a plan of one step that has the mail tool, and compile what was saved."""
    async def no_names(**kwargs):
        return []

    monkeypatch.setattr(workflow_dal, "list_workflows", no_names)
    fake_db.seed("tools", MAIL)

    async def make(**step):
        tools, made = [entry_of(MAIL)], check_plan(plan(agent("Send", "End", tools=["Gmail"], **step), name="Planned"))
        assert await find_problems(made, tools) == []
        file = json.dumps(build_bundle(made, tools))
        answer = await client.post("/exchange/import", files={"file": ("plan.json", file, "application/json")})
        assert answer.status_code == 200, answer.text
        [workflow] = [row for row in fake_db.rows("workflows") if row["name"] == "Planned"]
        await flow.compile(await workflow_manager.get_manifest(workflow["id"]))

    return make


@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_an_action_waits_shows_what_it_does_and_is_not_done_after_a_rejection(planned, flow, team, answer, rows, decision):
    await planned()
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "That is all.")

    assert (await flow.start())["interrupted"] and team.ran == []
    assert "a@example.com" in json.dumps(rows("pending"))
    result, _ = await answer(decision)

    assert result["status"] == "completed"
    assert team.ran == ([("send_mail", {"to": "a@example.com"})] if decision == "approved" else [])


async def test_a_step_that_only_reads_does_not_wait(planned, flow, team, rows):
    await planned(only_reads=True)
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "That is all.")
    assert not (await flow.start()).get("interrupted") and rows() == [] and len(team.ran) == 1
