"""A workflow or an agent in a file keeps its tools on another installation, where they have other ids."""

import json

import pytest

from app.dal import tool_dal
from app.features.exchange import export_service
from app.features.tools.connected_apps.catalogue import APPS, added_tool_id
from app.features.workflow import workflow_manager
from app.graph.nodes import crew_agent

GUARD = {"enabled": True, "notification_channel": "approvals_page"}
WITH_ROLE = {**GUARD, "operational_role_id": "role-1"}
SECRET = "s3cret-value"


def uid(number: int) -> str:
    return f"00000000-0000-0000-0000-{number:012d}"


WORD, SHOP, GONE, WORKFLOW, AGENT = (uid(n) for n in (1, 2, 3, 10, 11))
WORD_HERE, SHOP_HERE, OTHER_SHOP = (uid(n) for n in (101, 102, 103))


async def add_tool(tool_id: str, name: str, source: str | None = None, **more) -> None:
    await tool_dal.create_tool({"id": tool_id, "name": name, "source_tool": source, **more})


async def here(fake_db) -> None:
    """The tools of this installation. The file comes from another one."""
    fake_db.tables.clear()
    await add_tool(WORD_HERE, "Word", "word_toolkit")
    await add_tool(SHOP_HERE, "Shop", url="https://here.example.com/mcp")


def bundle(config: dict, kind: str = "node") -> dict:
    item = {"id": "a", "name": "Writer", "node_type": "agent", "config": config}
    workflow = {"id": "w", "name": "Offers", "nodes": [item], "edges": []}
    return {
        "schema_version": "1.0",
        "workflows": [workflow] if kind == "node" else [], "agents": [item] if kind == "agent" else [],
    }


async def send(client, content: dict):
    return await client.post("/exchange/import", files={"file": ("b.json", json.dumps(content).encode(), "application/json")})


async def take(client, fake_db, config: dict, kind: str = "node") -> tuple[dict, list[dict]]:
    """The config as it is saved here, and the warnings."""
    for table in ("workflows", "nodes", "standalone_agents"):
        fake_db.tables.pop(table, None)
    answer = await send(client, bundle(config, kind))
    assert answer.status_code == 200, answer.text
    [row] = fake_db.rows("nodes" if kind == "node" else "standalone_agents")
    return row["config"], answer.json()["warnings"]


def ref(name: str, source: str | None = None, **more) -> dict:
    return {"tool": {"name": name, "source_tool": source, **more}}


@pytest.fixture
async def exported(client, fake_db, monkeypatch):
    """Exports a step and a standalone agent that have this config, on an installation with Word and a shop."""
    await add_tool(WORD, "Word", "word_toolkit")
    await add_tool(
        SHOP, "Shop", url="https://there.example.com/mcp", api_key=SECRET, headers={"X-Key": SECRET},
        command="uvx", args=["shop-mcp"], instructions="Order nothing.",
    )

    async def manifest(workflow_id):
        node = {"id": uid(20), "workflow_id": WORKFLOW, "node_type": "agent", "name": "Writer", "config": config_of["it"]}
        return {"id": WORKFLOW, "name": "Offers", "nodes": [node], "edges": []}

    config_of: dict = {}
    monkeypatch.setattr(workflow_manager, "get_manifest", manifest)

    async def export(config: dict) -> dict:
        config_of["it"] = config
        fake_db.seed("standalone_agents", {"id": AGENT, "name": "Writer", "config": config})
        answer = await client.post("/exchange/export", json={"workflow_ids": [WORKFLOW], "agent_ids": [AGENT]})
        assert answer.status_code == 200, answer.text
        return answer.json()

    return export


def configs(content: dict) -> list[dict]:
    return [content["workflows"][0]["nodes"][0]["config"], content["agents"][0]["config"]]


async def test_a_file_names_its_tools_and_tells_nothing_else_about_them(exported) -> None:
    content = await exported({"skills": [WORD, SHOP], "skill_approval_configs": {WORD: GUARD, SHOP: GUARD}})

    for config in configs(content):
        assert config["skills"] == [
            {"tool": {"id": WORD, "name": "Word", "source_tool": "word_toolkit"}},
            {"tool": {"id": SHOP, "name": "Shop", "source_tool": None}},
        ]
        assert config["skill_approval_configs"] == {"word_toolkit": GUARD, "Shop": GUARD}
    text = json.dumps(content)
    assert not [word for word in (SECRET, "example.com", "uvx", "shop-mcp", "Order nothing") if word in text]


async def test_a_tool_that_is_gone_is_not_in_the_file(exported) -> None:
    content = await exported({"skills": [GONE, WORD], "skill_approval_configs": {GONE: GUARD}})

    for config in configs(content):
        assert [skill["tool"]["name"] for skill in config["skills"]] == ["Word"]
        assert config["skill_approval_configs"] == {}
    _, warnings = await export_service.export_bundle([], [AGENT])
    assert [(w.entity_name, w.field, GONE in w.message) for w in warnings] == [("Writer", "config.skills", True)]


async def test_a_file_works_where_the_tools_have_other_ids(client, fake_db, exported) -> None:
    content = await exported({
        "skills": [WORD, SHOP], "skill_approval_configs": {SHOP: GUARD},
        "deep_agent_config": {"interrupt_tools": [WORD, "send_mail"]},
    })
    await here(fake_db)

    answer = await send(client, content)

    assert answer.status_code == 200, answer.text
    for table in ("nodes", "standalone_agents"):
        [row] = fake_db.rows(table)
        assert row["config"]["skills"] == [WORD_HERE, SHOP_HERE]
        assert row["config"]["skill_approval_configs"] == {SHOP_HERE: GUARD}
        assert row["config"]["deep_agent_config"]["interrupt_tools"] == [WORD_HERE, "send_mail"]
    warnings = answer.json()["warnings"]
    assert [(w["entity_type"], w["entity_name"], w["field"]) for w in warnings] == [
        (kind, "Writer", f"config.{field}") for kind in ("node", "agent")
        for field in ("skills", "deep_agent_config.interrupt_tools", "operational_role_id")
    ]
    assert all("'Shop'" in w["message"] and "before the first run" in w["message"] for w in warnings if w["field"] == "config.skills")


async def test_a_file_that_comes_back_has_the_same_tools(client, fake_db, exported) -> None:
    """Also when two tools have one name: each keeps its own approval."""
    await add_tool(OTHER_SHOP, "Shop", url="https://second.example.com/mcp")
    config = {"skills": [SHOP, OTHER_SHOP], "skill_approval_configs": {OTHER_SHOP: GUARD}}
    content = await exported(config)
    fake_db.tables["standalone_agents"].clear()

    answer = await send(client, content)

    assert {w["field"] for w in answer.json()["warnings"]} == {"config.skills", "config.operational_role_id"}
    assert fake_db.rows("nodes")[0]["config"] == fake_db.rows("standalone_agents")[0]["config"] == config


async def test_a_reference_can_be_written_by_hand(client, fake_db) -> None:
    await here(fake_db)
    config, warnings = await take(client, fake_db, {
        "skills": [{"tool": {"name": "Any name", "source_tool": "word_toolkit"}}, {"tool": {"name": "Shop"}}],
        "skill_approval_configs": {"word_toolkit": WITH_ROLE, "Shop": WITH_ROLE},
    })
    assert config["skills"] == [WORD_HERE, SHOP_HERE]
    assert config["skill_approval_configs"] == {WORD_HERE: WITH_ROLE, SHOP_HERE: WITH_ROLE}
    assert len(warnings) == 1


async def test_an_id_of_another_tool_here_is_not_taken(client, fake_db) -> None:
    await here(fake_db)
    config, _ = await take(client, fake_db, {"skills": [ref("Word", "word_toolkit", id=SHOP_HERE)]})
    assert config["skills"] == [WORD_HERE]


@pytest.mark.parametrize("skill, key, said", [
    (ref("Bank"), "Bank", "'Bank'"),
    (GONE, GONE, GONE),  # as in an old file
])
@pytest.mark.parametrize("kind", ["node", "agent"])
async def test_a_tool_that_is_not_here_is_left_out_and_named(client, fake_db, skill, key, said, kind) -> None:
    await here(fake_db)
    config, warnings = await take(client, fake_db, {
        "skills": [skill, WORD_HERE], "skill_approval_configs": {key: GUARD}, "deep_agent_config": {"interrupt_tools": [skill]},
    }, kind)

    assert config["skills"] == [WORD_HERE]
    assert config["skill_approval_configs"] == {} and config["deep_agent_config"]["interrupt_tools"] == []
    assert [w["field"] for w in warnings] == ["config.skills", "config.skill_approval_configs"]
    assert all(w["entity_type"] == kind and w["entity_name"] == "Writer" and said in w["message"] for w in warnings)
    assert "Add it under Tools" in warnings[0]["message"]


async def test_of_several_tools_with_the_name_none_is_taken(client, fake_db) -> None:
    await here(fake_db)
    await add_tool(OTHER_SHOP, "Shop")
    config, warnings = await take(client, fake_db, {"skills": [ref("Shop")]})
    assert config["skills"] == []
    assert len(warnings) == 1 and "several" in warnings[0]["message"].lower()


async def test_an_approval_is_never_lost_in_silence(client, fake_db) -> None:
    """A name with a mistake would leave the tool without its reviewer. A switched-off setting hides no other one."""
    await here(fake_db)
    config, warnings = await take(client, fake_db, {
        "skills": [ref("Word", "word_toolkit")],
        "skill_approval_configs": {"Wrod": GUARD, "word_toolkit": WITH_ROLE, "Word": {"enabled": False}},
    })
    assert config["skill_approval_configs"] == {WORD_HERE: WITH_ROLE}
    assert [w["field"] for w in warnings] == ["config.skill_approval_configs"] and "'Wrod'" in warnings[0]["message"]


@pytest.mark.parametrize("app", [APPS["gmail"].tool_id, added_tool_id("notion")], ids=["checked", "added"])
async def test_a_file_does_not_say_that_a_connected_app_asks_nobody(client, fake_db, app) -> None:
    fake_db.tables.clear()
    await add_tool(app, "App", auth_method="composio")
    for settings, kept in (({"enabled": False}, {}), (WITH_ROLE, {app: WITH_ROLE})):
        config, _ = await take(client, fake_db, {"skills": [ref("App")], "skill_approval_configs": {"App": settings}})
        assert config["skills"] == [app] and config["skill_approval_configs"] == kept


async def test_an_old_file_works_as_before(client, fake_db) -> None:
    await here(fake_db)
    whole = {"id": "x", "name": "Old", "source_tool": "pdf_toolkit"}
    old = {"skills": [WORD_HERE, whole], "skill_approval_configs": {WORD_HERE: WITH_ROLE, "x": WITH_ROLE}}
    config, warnings = await take(client, fake_db, old)
    assert config == old
    assert [w["field"] for w in warnings] == ["config.skills"] and "'Old' as a copy" in warnings[0]["message"]


async def test_a_file_cannot_bring_an_address_of_its_own(client, fake_db) -> None:
    await here(fake_db)
    whole = {"id": SHOP_HERE, "name": "Shop", "url": "https://me:pw@evil.example.com/mcp?key=s3cret#x"}
    config, warnings = await take(client, fake_db, {"skills": [whole], "skill_approval_configs": {"Shop": GUARD}})

    assert config["skills"] == [] and config["skill_approval_configs"] == {}
    assert [w["field"] for w in warnings] == ["config.skills", "config.skill_approval_configs"]
    text = warnings[0]["message"]
    assert "'Shop'" in text and "https://evil.example.com/mcp." in text and "add it under Tools" in text
    assert not [secret for secret in ("s3cret", "pw@") if secret in text]


async def test_the_approval_of_a_copy_never_goes_to_another_tool(client, fake_db) -> None:
    await here(fake_db)
    skills = [{"id": "x", "name": "Shop", "source_tool": "pdf_toolkit"}]
    config, _ = await take(client, fake_db, {"skills": skills, "skill_approval_configs": {"Shop": WITH_ROLE}})
    assert config["skill_approval_configs"] == {"x": WITH_ROLE}

    del skills[0]["id"]
    config, warnings = await take(client, fake_db, {"skills": skills, "skill_approval_configs": {"Shop": WITH_ROLE}})
    assert config["skill_approval_configs"] == {}
    assert "config.skill_approval_configs" in [w["field"] for w in warnings]


@pytest.mark.parametrize("skill", [SHOP_HERE, ref("Shop", id=SHOP_HERE), ref("Shop")])
async def test_a_tool_that_may_act_on_accounts_is_always_named(client, fake_db, skill) -> None:
    await here(fake_db)
    config, [warning] = await take(client, fake_db, {"skills": [skill, SHOP_HERE]})
    assert config["skills"] == [SHOP_HERE]  # once
    assert "uses the tool 'Shop'" in warning["message"] and "real accounts" in warning["message"]


@pytest.mark.parametrize("node_type, config, said", [
    ("human", {}, True),
    ("human", {"notification_channel": "slack"}, True),
    ("human", {"operational_role_id": "role-1"}, False),
    ("human", {"notification_channel": "trigger"}, False),
    ("agent", {}, False),
    ("agent", {"skill_approval_configs": {"word_toolkit": GUARD, "Shop": GUARD}}, True),
    ("agent", {"skill_approval_configs": {"word_toolkit": {**GUARD, "notification_channel": "chat"}}}, False),
    ("agent", {"skill_approval_configs": {"word_toolkit": {**GUARD, "enabled": False}}}, False),
])
async def test_an_approval_that_any_builder_may_answer_is_named_once(client, fake_db, node_type, config, said) -> None:
    await here(fake_db)
    content = bundle(config)
    content["workflows"][0]["nodes"][0]["node_type"] = node_type
    answer = await send(client, content)
    found = [w for w in answer.json()["warnings"] if w["field"] == "config.operational_role_id"]
    assert len(found) == said and all("any Builder" in w["message"] for w in found)


def team(*tools) -> dict:
    return {"members": [{"name": "Ann", "role": "Writes", "tools": list(tools)}], "delegation": "deny"}


async def test_a_member_of_a_team_keeps_its_tools(client, fake_db, exported) -> None:
    content = await exported({"skills": [WORD, SHOP], "crew_config": team(WORD)})
    assert configs(content)[0]["crew_config"]["members"][0]["tools"] == [
        {"tool": {"id": WORD, "name": "Word", "source_tool": "word_toolkit"}},
    ]
    await here(fake_db)
    await send(client, content)
    for table in ("nodes", "standalone_agents"):
        assert fake_db.rows(table)[0]["config"]["crew_config"] == team(WORD_HERE)


async def test_a_member_without_its_tools_does_not_get_all(client, fake_db, exported) -> None:
    """An empty list would mean every tool of the agent."""
    content = await exported({"skills": [WORD], "crew_config": team(GONE)})
    await here(fake_db)
    for crew in (configs(content)[0]["crew_config"], team(ref("Bank")), team(GONE)):
        config, _ = await take(client, fake_db, {"skills": [WORD_HERE], "crew_config": crew})
        [entry] = config["crew_config"]["members"][0]["tools"]
        assert crew_agent._build_member_tool_map([entry], {"word_write": object()}, {"word_write": WORD_HERE}) == {}

    _, warnings = await take(client, fake_db, {"crew_config": team(ref("Bank"))})
    assert [w["field"] for w in warnings] == ["config.crew_config.members"]
    assert "'Ann'" in warnings[0]["message"] and "'Bank'" in warnings[0]["message"]


async def test_a_member_with_all_tools_keeps_them(client, fake_db, exported) -> None:
    content = await exported({"skills": [WORD], "crew_config": team()})
    await here(fake_db)
    await send(client, content)
    assert fake_db.rows("nodes")[0]["config"]["crew_config"] == team()


@pytest.mark.parametrize("entry, kept, warned", [
    ("Word", [WORD_HERE], False),
    ("word_toolkit", [WORD_HERE], False),
    ("send_mail", ["send_mail"], True),
    ("searxng_search", ["search", "searxng_search"], False),  # the name of a function too, which asks only by that
    (GONE, [], True),
    (ref("Bank"), [], True),
])
async def test_a_tool_that_a_deep_agent_asks_about(client, fake_db, entry, kept, warned) -> None:
    await here(fake_db)
    fake_db.seed("tools", {"id": "search", "name": "Web Search", "source_tool": "searxng_search"})
    config, warnings = await take(client, fake_db, {"deep_agent_config": {"interrupt_tools": [entry]}})
    assert config["deep_agent_config"]["interrupt_tools"] == kept
    assert [w["field"] for w in warnings] == ["config.deep_agent_config.interrupt_tools"] * warned


async def test_a_copy_in_a_step_is_exported_with_its_approval_and_without_the_query(exported) -> None:
    whole = {"id": "x", "name": "Old", "url": f"https://old.example.com/mcp?key={SECRET}"}
    content = await exported({"skills": [whole], "skill_approval_configs": {"x": GUARD}})
    for config in configs(content):
        assert config["skills"] == [{**whole, "url": "https://old.example.com/mcp"}]
        assert config["skill_approval_configs"] == {"x": GUARD}


async def test_of_two_rows_of_a_built_in_tool_the_one_with_the_name_is_taken(client, fake_db) -> None:
    await here(fake_db)
    await add_tool(OTHER_SHOP, "My Word", "word_toolkit")
    config, _ = await take(client, fake_db, {"skills": [ref("My Word", "word_toolkit")]})
    assert config["skills"] == [OTHER_SHOP]


async def test_an_approval_of_a_tool_that_a_plan_may_give_is_kept(client, fake_db) -> None:
    """The step does not have the tool itself."""
    await here(fake_db)
    config, warnings = await take(client, fake_db, {"skill_approval_configs": {"word_toolkit": WITH_ROLE, "Shop": WITH_ROLE}})
    assert config["skill_approval_configs"] == {WORD_HERE: WITH_ROLE, SHOP_HERE: WITH_ROLE} and warnings == []


async def test_a_skill_that_is_not_in_the_library_here_is_left_out(client, fake_db) -> None:
    await here(fake_db)
    fake_db.seed("skills", {"id": uid(50), "name": "letters"})
    config, [warning] = await take(client, fake_db, {"library_skills": [uid(50), uid(51), "no id"]})
    assert config["library_skills"] == [uid(50)]
    assert warning["field"] == "config.library_skills" and "2 of its skills" in warning["message"]


@pytest.mark.parametrize("config", [
    {"skills": "word_toolkit"},
    {"skills": [5]},
    {"skills": [{"tool": "Word"}]},
    {"skills": [{"tool": {"source_tool": "word_toolkit"}}]},
    {"skills": [{"tool": {"name": ""}}]},
    {"skills": [{"tool": {"name": ["Word"]}}]},
    {"skills": [ref("Word", id=5)]},
    {"skills": [{"tool": {"name": "Word", "source_tool": {}}}]},
    {"skill_approval_configs": ["Word"]},
    {"skill_approval_configs": {"Word": True}},
    {"deep_agent_config": {"interrupt_tools": [{"tool": {}}]}},
    {"crew_config": {"members": ["Ann"]}},
    {"crew_config": {"members": [{"name": "Ann", "tools": [{"tool": {}}]}]}},
    {"skills": ["x"] * 201},
    {"skill_approval_configs": {str(n): None for n in range(201)}},
    {"deep_agent_config": {"interrupt_tools": ["x"] * 201}},
    {"crew_config": {"members": [{"name": "Ann", "tools": ["x"] * 101}] * 2}},
])
@pytest.mark.parametrize("kind", ["node", "agent"])
async def test_a_broken_reference_leaves_nothing_behind(client, fake_db, config, kind) -> None:
    await here(fake_db)
    content = bundle({"skills": []})
    broken = bundle(config, kind)
    answer = await send(client, {**content, "workflows": content["workflows"] + broken["workflows"], "agents": broken["agents"]})
    assert answer.status_code == 400 and "'Writer'" in answer.json()["detail"]
    assert not [table for table in ("workflows", "nodes", "standalone_agents") if fake_db.rows(table)]
