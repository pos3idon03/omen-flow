"""The client sends the plan back, so the server looks again at the extra tools in it before anything starts."""

import pytest

from tests.features.agents.plan_story import waits
from tests.features.auth.test_conversation_owners import (  # noqa: F401
    CONV,
    ON_PLAN,
    PLAN,
    RESUME_PLAN,
    began,
)

SLIDES, PAYROLL, OLD, GONE = (f"00000000-0000-0000-0000-00000000000{n}" for n in range(1, 5))
PATHS = [("/deep-agent/runs/start", ON_PLAN), ("/deep-agent/runs/resume", RESUME_PLAN)]
REFUSED = {
    "detail": "This plan gives a step a tool that does not exist or that deep agents may not use. Please make a new plan.",
    "code": "tool_not_allowed", "refused": True,
}


@pytest.fixture(autouse=True)
def tools(fake_db, began):  # noqa: F811
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "dev"})
    fake_db.seed(
        "tools", {"id": SLIDES, "name": "PowerPoint", "deep_agents": True},
        {"id": PAYROLL, "name": "Payroll", "deep_agents": False}, {"id": OLD, "name": "From before the migration"},
    )


def with_tools(body: dict, *tools) -> dict:
    return {**body, "plan": {"steps": [PLAN["steps"][0], {**PLAN["steps"][0], "step_number": 2, "tools": list(tools)}]}}


@pytest.mark.parametrize("path,body", PATHS)
async def test_a_plan_with_an_allowed_tool_is_started_with_it(client, fake_db, fake_redis, path, body):
    tool = {"id": SLIDES, "name": "PowerPoint"}
    waits(fake_db, CONV, with_tools(body, tool)["plan"], asks=1)
    assert (await client.post(path, json=with_tools(body, tool))).status_code == 200
    [job] = fake_redis.jobs
    [plan] = [given for given in (*job.args, *job.kwargs.values()) if isinstance(given, dict) and "steps" in given]
    assert [step["tools"] for step in plan["steps"]] == [[], [tool]]


@pytest.mark.parametrize("path,body", PATHS)
@pytest.mark.parametrize("id", [PAYROLL, OLD, GONE, "not a uuid", ""])
async def test_a_plan_with_another_tool_is_refused(client, fake_redis, path, body, id):
    """Its name does not help."""
    answer = await client.post(path, json=with_tools(body, {"id": SLIDES, "name": "x"}, {"id": id, "name": "PowerPoint"}))
    assert answer.status_code == 403 and answer.json() == REFUSED and fake_redis.jobs == []


@pytest.mark.parametrize("path,body", PATHS)
@pytest.mark.parametrize("tool", [None, 5, "PowerPoint", {"name": "PowerPoint"}, {"id": None}])
async def test_a_tool_without_an_id_is_refused(client, fake_redis, path, body, tool):
    assert (await client.post(path, json=with_tools(body, tool))).status_code == 422 and fake_redis.jobs == []


@pytest.mark.parametrize("path,body", PATHS)
async def test_a_plan_without_extra_tools_does_not_need_the_list_of_them(client, monkeypatch, path, body):
    async def down():
        raise ConnectionError("down")

    monkeypatch.setattr("app.dal.tool_dal.list_tools", down)
    assert (await client.post(path, json=body)).status_code == 200
    assert (await client.post(path, json=with_tools(body, {"id": SLIDES}))).status_code == 503


@pytest.mark.parametrize("number,status", [(1, 200), (2, 403), (3, 403)])
async def test_only_the_steps_that_are_still_to_run_are_looked_at(client, fake_db, fake_redis, number, status):
    """A tool of a finished step may have been switched off since. The plan goes on from step 2."""
    step = {**PLAN["steps"][0], "step_number": number, "tools": [{"id": PAYROLL}]}
    steps = [step, *({**PLAN["steps"][0], "step_number": n} for n in (1, 2, 3) if n != number)]
    body = {**RESUME_PLAN, "resume_from_step": 2, "plan": {"steps": steps}}
    waits(fake_db, CONV, body["plan"], asks=2)
    assert (await client.post("/deep-agent/runs/resume", json=body)).status_code == status
    assert len(fake_redis.jobs) == (status == 200)
    start = {**ON_PLAN, "plan": {"steps": steps}}
    assert (await client.post("/deep-agent/runs/start", json=start)).status_code == 403


@pytest.mark.parametrize("path,body", PATHS)
async def test_one_that_has_got_a_reviewer_since_is_refused(client, fake_db, fake_redis, path, body):
    fake_db.seed("nodes", {"id": "n", "config": {"skill_approval_configs": {SLIDES: {"enabled": True}}}})
    answer = await client.post(path, json=with_tools(body, {"id": SLIDES}))
    assert answer.status_code == 403 and answer.json() == REFUSED and fake_redis.jobs == []


@pytest.mark.parametrize("path,body", PATHS)
async def test_when_the_reviewers_cannot_be_read_nothing_is_started(client, monkeypatch, fake_redis, path, body):
    def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr("app.features.approvals.without_reviewer._all_rows", down)
    assert (await client.post(path, json=with_tools(body, {"id": SLIDES}))).status_code == 503 and fake_redis.jobs == []


async def test_an_old_plan_with_repeated_numbers_can_still_be_started(client, fake_db, fake_redis):
    body = {**ON_PLAN, "plan": {"steps": [PLAN["steps"][0], PLAN["steps"][0]]}}
    waits(fake_db, CONV, body["plan"], asks=1)
    assert (await client.post("/deep-agent/runs/start", json=body)).status_code == 200 and len(fake_redis.jobs) == 1
