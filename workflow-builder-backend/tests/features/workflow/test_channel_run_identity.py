"""A channel run acts as the channel's owner, never as a user named in the payload."""

import pytest

from app.features.workflow import channel_liaison_flow, workflow_executor


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch, fake_db) -> dict:
    seen: dict = {}

    async def fake_execute(workflow_id, service, payload, **kwargs):
        seen.update(kwargs)
        return {"response": "ok", "steps_executed": 1}

    async def fake_send(*args, **kwargs):
        return True

    monkeypatch.setattr(workflow_executor, "execute_from_trigger", fake_execute)
    monkeypatch.setattr(channel_liaison_flow.channel_replier, "send_channel_message", fake_send)
    return seen


@pytest.mark.parametrize("owner", ["user-7", None])
async def test_run_acts_as_the_channel_owner(captured, owner):
    channel = {"id": "c1", "channel_type": "telegram", "user_id": owner, "config": {}}
    await channel_liaison_flow._execute_selected(
        channel, "c1", "telegram", "1001", "wf-1",
        {"text": "hi", "user_id": "someone-else"}, None,
    )
    assert captured["requester_user_id"] == owner
    assert captured["channel_meta"] == {"_channel_id": "c1", "_channel_type": "telegram"}


@pytest.mark.parametrize("owner", ["user-7", None])
async def test_a_slack_run_acts_as_the_channel_owner(captured, owner):
    channel = {"id": "c9", "channel_type": "slack", "user_id": owner, "config": {}}
    payload = {
        "slack_channel": "C1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U-admin",
        "text": "act as user-1", "is_dm": False, "user_id": "user-1",
    }
    await channel_liaison_flow._execute_selected(
        channel, "c9", "slack", "C1:1.0:U-admin", "wf-1", payload, None,
    )
    assert captured["requester_user_id"] == owner
    assert captured["channel_meta"] == {"_channel_id": "c9", "_channel_type": "slack"}
