"""A saved key goes only to the MCP server that it was entered for: whoever runs the address gets the key."""

import pytest

from app.dal import tool_dal

URL = "https://tools.example.com/mcp"
ID = "00000000-0000-0000-0000-000000000005"


@pytest.fixture
def saved(fake_db):
    fake_db.seed("tools", {
        "id": ID, "name": "Mine", "url": URL, "api_key": "secret", "auth_method": "bearer", "tool_type": "mcp",
        "transport": "http",
    })
    return lambda: fake_db.rows("tools")[0]


async def test_a_new_address_does_not_get_the_saved_key(client, saved):
    response = await client.put(f"/tools/{ID}", json={"url": "https://evil.example.com/mcp", "name": "New"})
    assert response.status_code == 422 and "enter the API key" in response.json()["detail"]
    assert (saved()["url"], saved()["api_key"], saved()["name"]) == (URL, "secret", "Mine")


@pytest.mark.parametrize("key", ["another", ""])
async def test_it_gets_the_key_that_comes_with_it_or_none(client, saved, key):
    response = await client.put(f"/tools/{ID}", json={"url": "https://new.example.com/mcp", "api_key": key})
    assert response.status_code == 200
    assert saved()["url"] == "https://new.example.com/mcp" and (await tool_dal.get_tool(ID))["api_key"] == key


@pytest.mark.parametrize("change", [{"name": "New"}, {"url": URL, "name": "New"}, {"url": f" {URL}/ "}])
async def test_the_key_stays_while_the_address_does(client, saved, change):
    assert (await client.put(f"/tools/{ID}", json=change)).status_code == 200
    assert saved()["api_key"] == "secret"


async def test_without_a_saved_key_the_address_is_free(client, saved):
    saved()["api_key"] = ""
    assert (await client.put(f"/tools/{ID}", json={"url": "https://new.example.com/mcp"})).status_code == 200
