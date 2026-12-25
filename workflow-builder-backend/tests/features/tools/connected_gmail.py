"""Gmail as a connected app, turned on at a Composio on this computer. The fixtures are for the tests that import them."""

import pytest

from app.features.tools.connected_apps import composio
from app.features.tools.connected_apps.catalogue import APPS
from tests.features.tools.composio_server import KEY, FakeComposio
from tests.features.tools.mcp_servers import serving

ADMIN = "00000000-0000-0000-0000-00000000ad01"
ANN = "00000000-0000-0000-0000-00000000a001"
BOB = "00000000-0000-0000-0000-00000000b001"
GMAIL = APPS["gmail"].tool_id


@pytest.fixture
async def server(monkeypatch, fake_db, fake_redis):
    monkeypatch.setenv("COMPOSIO_API_KEY", KEY)
    monkeypatch.setenv("FRONTEND_URL", "https://builder.example")
    monkeypatch.setenv("CHAT_FRONTEND_URL", "https://chat.example/")
    fake = FakeComposio()
    async with serving(fake) as url:
        monkeypatch.setitem(composio._ADDRESSES, "us", url)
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


async def begin(client, as_role, who: str, role: str = "Viewer") -> str:
    as_role(role, who)
    response = await client.post("/connected-apps/gmail/connect")
    assert response.status_code == 200, response.text
    return response.json()["authorization_url"]


async def connect(client, as_role, server, who: str, mail: str, role: str = "Viewer") -> None:
    uri = server.sign_in(await begin(client, as_role, who, role), mail)
    response = await client.post("/connected-apps/finish", json={"session_uri": uri})
    assert response.json() == {"toolkit": "gmail", "name": "Gmail", "label": mail}
