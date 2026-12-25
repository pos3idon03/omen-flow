"""A fresh installation has one agent, which everybody may use and nobody can delete."""

import pytest

from app import main
from app.dal import tool_dal
from app.features.agents.deep_agent_orchestrator import _build_agents_catalogue
from app.features.agents.general_agent import seed_general_agent
from app.features.tools.tool_manager import get_tools_and_instructions_for_node
from app.features.tools.tool_seeder import seed_builtin_tools
from app.graph.nodes.agent_node.settings import read_settings
from tests.features.agents.plan_story import waits
from tests.features.auth.test_conversation_owners import AGENT, CONV, ON_PLAN, PLAN, began  # noqa: F401
from tests.features.queue.test_redis_comes_later import server  # noqa: F401

GENERAL = "00000000-0000-4000-8000-000000000001"  # the chat app has the same text
ANN = "00000000-0000-0000-0000-0000000000b1"
SOURCES = ["searxng_search", "crawl4ai", "file_download_toolkit"]


def plan_of(agent_id: str) -> dict:
    return {**ON_PLAN, "plan": {"steps": [{**PLAN["steps"][0], "agent_id": agent_id}]}}


def agents(fake_db) -> list[dict]:
    return fake_db.rows("standalone_agents")


async def test_a_start_creates_it_once(server, fake_db, monkeypatch):  # noqa: F811
    server.up = True
    monkeypatch.setattr(main, "seed_builtin_tools", seed_builtin_tools)
    monkeypatch.setattr(main, "seed_general_agent", seed_general_agent)
    for _ in range(2):
        async with main.lifespan(main.app):
            pass
        [agent] = agents(fake_db)
        assert (agent["id"], agent["name"]) == (GENERAL, "General Assistant")
        sources = {t["id"]: t["source_tool"] for t in fake_db.rows("tools")}
        assert [sources[skill] for skill in agent["config"]["skills"]] == SOURCES


async def test_its_tools_load_and_need_no_reviewer(fake_db):
    await seed_builtin_tools()
    await seed_general_agent()
    config = agents(fake_db)[0]["config"]
    _, _, metadata, _, failed = await get_tools_and_instructions_for_node(config["skills"], user_id="")
    assert {m["source_tool"] for m in metadata} == set(SOURCES) and failed == []
    assert all(m["tool_names"] for m in metadata) and not config.get("skill_approval_configs")


async def test_it_is_told_to_search_for_a_few_rounds_only(fake_db):
    await seed_general_agent()
    settings = read_settings(agents(fake_db)[0]["config"], {})
    assert (settings.finish_after_rounds, settings.max_tool_rounds) == (5, 30)
    assert "As soon as you can answer the question well, stop and answer." in settings.prompt_data["constraints"]


async def test_the_builder_accepts_its_configuration(client, fake_db):
    await seed_builtin_tools()
    await seed_general_agent()
    config = agents(fake_db)[0]["config"]
    created = await client.post("/agents", json={"name": "Copy", "description": "", "config": config})
    assert created.status_code == 201 and created.json()["config"] == config


async def test_a_tool_that_is_missing_is_left_out(fake_db):
    fake_db.seed("tools", {"id": "t-1", "name": "Search", "source_tool": "searxng_search"})
    await seed_general_agent()
    assert agents(fake_db)[0]["config"]["skills"] == ["t-1"]


async def test_what_a_builder_changed_is_kept(client, fake_db):
    await seed_general_agent()
    changed = {"name": "Our helper", "description": "Ours", "config": {"prompt": {"role": "Helper"}, "skills": []}}
    assert (await client.put(f"/agents/{GENERAL}", json=changed)).status_code == 200
    await seed_general_agent()
    [agent] = agents(fake_db)
    assert {key: agent[key] for key in changed} == changed


async def test_another_server_that_starts_at_once_is_no_error(fake_db, monkeypatch):
    async def meanwhile(source):
        if not agents(fake_db):
            fake_db.seed("standalone_agents", {"id": GENERAL, "name": "Of the other", "config": {}})

    monkeypatch.setattr(tool_dal, "find_by_source_tool", meanwhile)
    await seed_general_agent()
    assert [a["name"] for a in agents(fake_db)] == ["Of the other"]


async def test_everybody_may_use_it_and_no_other_agent(client, fake_db, began, as_role):  # noqa: F811
    await seed_general_agent()
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann"})
    as_role("Viewer", "ann")
    for agent_id, status in ((AGENT, 403), (GENERAL, 200)):
        chat = await client.post(f"/agents/{agent_id}/chat/start", json={"message": "hi"})
        waits(fake_db, CONV, plan_of(agent_id)["plan"])
        plan = await client.post("/deep-agent/runs/start", json=plan_of(agent_id))
        assert (chat.status_code, plan.status_code) == (status, status)
    assert [a["id"] for a in await _build_agents_catalogue("ann", has_full_access=False)] == [GENERAL]


async def test_nobody_is_listed_with_a_grant_for_it(client, fake_db):
    await seed_general_agent()
    fake_db.seed("agent_access", {"user_id": ANN, "agent_id": AGENT})
    for path in ("/agent-access", f"/agent-access/user/{ANN}"):
        assert [a["agent_id"] for a in (await client.get(path)).json()["accesses"]] == [AGENT]
    saved = await client.put(f"/agent-access/user/{ANN}", json={"agents": []})
    assert saved.status_code == 200 and fake_db.rows("agent_access") == []


async def test_it_cannot_be_deleted_and_others_can(client, fake_db):
    await seed_general_agent()
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "Mailer", "config": {}})
    refused = await client.delete(f"/agents/{GENERAL}")
    assert refused.status_code == 409 and "cannot be deleted" in refused.json()["detail"]
    assert (await client.delete(f"/agents/{AGENT}")).status_code == 204
    assert (await client.delete(f"/agents/{AGENT}")).status_code == 404
    assert [a["id"] for a in agents(fake_db)] == [GENERAL]
