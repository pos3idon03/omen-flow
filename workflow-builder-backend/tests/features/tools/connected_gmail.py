"""Gmail as a connected app, turned on at a Composio on this computer, and Notion as one that an admin has added. The
fixtures are for the tests that import them."""

import pytest

from app.features.tools.connected_apps import added, composio
from app.features.tools.connected_apps.catalogue import APPS, added_tool_id
from tests.features.tools.composio_server import CREATE_PAGE, KEY, READ_PAGE, SEARCH_PAGES, FakeComposio
from tests.features.tools.mcp_servers import serving

ADMIN = "00000000-0000-0000-0000-00000000ad01"
ANN = "00000000-0000-0000-0000-00000000a001"
BOB = "00000000-0000-0000-0000-00000000b001"
GMAIL = APPS["gmail"].tool_id
NOTION = added_tool_id("notion")


@pytest.fixture
async def server(monkeypatch, fake_db, fake_redis):
    monkeypatch.setenv("COMPOSIO_API_KEY", KEY)
    monkeypatch.setenv("FRONTEND_URL", "https://builder.example")
    monkeypatch.setenv("CHAT_FRONTEND_URL", "https://chat.example/")
    fake = FakeComposio()
    async with serving(fake) as url:
        monkeypatch.setitem(composio._ADDRESSES, "us", url)
        monkeypatch.setattr(added, "_kept", None)
        yield fake


@pytest.fixture
async def gmail(server, client, as_role):
    """Gmail is on, and an admin has connected the first account, so everybody can."""
    as_role("Admin", ADMIN)
    assert (await client.put("/connected-apps/logs", json={"logs": "kept"})).status_code == 204
    actions = [action.slug for action in APPS["gmail"].actions]
    response = await client.put("/connected-apps/gmail", json={"actions": actions})
    assert response.status_code == 204, response.text
    await connect(client, as_role, server, ADMIN, "admin@example.com", role="Admin")
    return server


@pytest.fixture
async def notion(server, client, as_role):
    """An admin has added Notion with three actions, and connected the first account."""
    as_role("Admin", ADMIN)
    assert (await client.put("/connected-apps/logs", json={"logs": "kept"})).status_code == 204
    response = await client.put("/connected-apps/notion", json={"actions": [READ_PAGE, SEARCH_PAGES, CREATE_PAGE]})
    assert response.status_code == 204, response.text
    await connect(client, as_role, server, ADMIN, "admin@example.com", role="Admin", app="notion")
    return server


async def begin(client, as_role, who: str, role: str = "Viewer", app: str = "gmail") -> str:
    as_role(role, who)
    response = await client.post(f"/connected-apps/{app}/connect")
    assert response.status_code == 200, response.text
    return response.json()["authorization_url"]


async def connect(client, as_role, server, who: str, mail: str, role: str = "Viewer", app: str = "gmail") -> None:
    uri = server.sign_in(await begin(client, as_role, who, role, app), mail)
    response = await client.post("/connected-apps/finish", json={"session_uri": uri})
    assert response.json() == {  # nobody knows which action of an added app says whose account it is
        "toolkit": app, "name": app.capitalize(), "label": mail if app == "gmail" else "",
    }
