"""Which tools the steps of a plan may be given is a setting of the tool (``deep_agents``)."""

import pytest

from app.features.tools import tool_seeder
from app.features.versioning import version_service
from app.features.versioning.git_repo import version_repo

ID = "00000000-0000-0000-0000-000000000006"


@pytest.fixture
def saved(fake_db):
    def seed(**more):
        fake_db.seed("tools", {
            "id": ID, "name": "Slides", "source_tool": "powerpoint_toolkit", "url": "", "api_key": "",
            "tool_type": "mcp", "transport": "http", **more,
        })
        return fake_db.rows("tools")[0]

    return seed


@pytest.mark.parametrize("sent,stored", [({}, False), ({"deep_agents": False}, False), ({"deep_agents": True}, True)])
async def test_a_new_tool_is_not_for_deep_agents_unless_told(client, fake_db, sent, stored):
    answer = await client.post("/tools", json={"name": "CRM", "url": "https://crm.example/mcp", **sent})
    assert answer.status_code == 201 and answer.json()["deep_agents"] is stored
    assert fake_db.rows("tools")[0]["deep_agents"] is stored


@pytest.mark.parametrize("before,sent,after", [
    (True, {"deep_agents": False}, False), (False, {"deep_agents": True}, True),
    (True, {"name": "New"}, True), (True, {"deep_agents": None}, True),
])
async def test_the_setting_can_be_changed_both_ways(client, saved, before, sent, after):
    row = saved(deep_agents=before)
    answer = await client.put(f"/tools/{ID}", json=sent)
    assert answer.status_code == 200 and answer.json()["deep_agents"] is after and row["deep_agents"] is after


async def test_a_row_from_before_the_setting_counts_as_no(client, saved):
    saved()
    assert (await client.get("/tools")).json()["tools"][0]["deep_agents"] is False


async def test_a_new_builtin_tool_is_for_deep_agents_and_one_that_exists_is_left_alone(fake_db, saved):
    row = saved(deep_agents=False)
    before = dict(row)
    await tool_seeder.seed_builtin_tools()
    others = [tool for tool in fake_db.rows("tools") if tool["id"] != ID]
    assert row == before and len(others) == len(tool_seeder.BUILTIN_TOOLS) - 1
    assert all(tool["deep_agents"] is True for tool in others)


@pytest.mark.parametrize("now", [True, False])
async def test_going_back_to_an_old_version_does_not_change_the_setting(client, saved, monkeypatch, tmp_path, now):
    monkeypatch.setattr(version_repo, "_path", str(tmp_path))
    monkeypatch.setattr(version_repo, "_repo", None)
    sha = await version_service.snapshot_tool(ID, {"name": "Old", "deep_agents": not now})
    row = saved(deep_agents=now)
    assert (await client.post(f"/tools/{ID}/versions/{sha}/revert", json={})).status_code == 200
    assert row["name"] == "Old" and row["deep_agents"] is now
