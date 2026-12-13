"""What people write to a bot is for the builders."""

import pytest


@pytest.mark.parametrize("role,status", [(None, 403), ("Viewer", 403), ("Builder", 200), ("Admin", 200)])
async def test_only_builders_read_the_messages_of_bots(client, fake_db, as_role, role, status):
    fake_db.seed("routing_logs", {"incoming_message": "my salary", "channel_type": "telegram"})
    as_role(role)
    response = await client.get("/channels/logs/recent")
    assert response.status_code == status and ("my salary" in response.text) is (status == 200)
