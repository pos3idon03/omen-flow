"""Silence is replaced by two messages, for both channel types; Slack human nodes stay in the thread."""

import pytest

from app.features.channels import channel_replier
from app.features.workflow import channel_liaison_flow, routing_agent
from app.graph.nodes import human_node
from app.graph.nodes.agent_node.triggers import build_trigger_reply_instructions
from tests.features.channels.conftest import assistant, no_decision_model  # noqa: F401

NO_MODEL = "This bot isn't ready to run workflows yet. Ask whoever set it up to choose a model for it."

SLACK_PAYLOAD = {
    "slack_channel": "C1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9",
    "text": "hi", "is_dm": False,
}
TELEGRAM_PAYLOAD = {"chat_id": "1001", "chat_type": "private", "from": "alice", "text": "hi", "message_id": "7"}


@pytest.fixture
def sent(monkeypatch) -> list:
    out: list = []

    async def record(channel, channel_type, text, event_payload=None):
        out.append((channel_type, channel_replier.extract_sender_key(channel_type, event_payload), text))
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", record)
    return out


def channel_row(channel_type: str, llm: str | None) -> dict:
    return {
        "id": f"chan-{channel_type}", "channel_type": channel_type, "config": {},
        "is_active": True, "user_id": None, "llm_config_id": llm,
    }


CASES = [("telegram", TELEGRAM_PAYLOAD, "1001"), ("slack", SLACK_PAYLOAD, "C1:1.0:U9")]


@pytest.mark.parametrize("channel_type,payload,key", CASES)
async def test_without_a_workflow_the_general_assistant_answers(fake_db, sent, assistant, monkeypatch, channel_type, payload, key):  # noqa: F811
    fake_db.seed("trigger_channels", channel_row(channel_type, "llm-1"))

    async def nothing(channel_type, allowed):
        return []

    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", nothing)
    result = await routing_agent.route_incoming_message(
        f"chan-{channel_type}", channel_type, "hi", {}, payload,
    )
    assert result["status"] == "general_assistant"
    assert sent == [(channel_type, key, assistant.reply)]


@pytest.mark.parametrize("channel_type,payload,key", CASES)
async def test_no_match_from_the_model_is_answered_by_the_general_assistant(
    fake_db, sent, assistant, monkeypatch, no_decision_model, channel_type, payload, key,  # noqa: F811
):
    fake_db.seed("trigger_channels", channel_row(channel_type, "llm-1"))

    async def some(channel_type, allowed):
        return [{"id": "wf-1", "name": "A", "description": ""}]

    async def liaison(**kwargs):
        return None

    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", some)
    monkeypatch.setattr(channel_liaison_flow, "to_liaison_refs", lambda w: w)
    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", liaison)
    monkeypatch.setattr(channel_liaison_flow, "liaison_result_to_matches", lambda w, r: (None, []))
    result = await routing_agent.route_incoming_message(
        f"chan-{channel_type}", channel_type, "hi", {}, payload,
    )
    assert result["status"] == "general_assistant"
    assert sent == [(channel_type, key, assistant.reply)]


@pytest.mark.parametrize("channel_type,payload,key", CASES)
async def test_a_bot_without_a_model_says_so(
    fake_db, sent, monkeypatch, no_decision_model, channel_type, payload, key,  # noqa: F811
):
    fake_db.seed("trigger_channels", channel_row(channel_type, None))

    async def some(channel_type, allowed):  # without any, the General Assistant answers
        return [{"id": "wf-1", "name": "A", "description": ""}]

    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", some)
    result = await routing_agent.route_incoming_message(
        f"chan-{channel_type}", channel_type, "hi", {}, payload,
    )
    assert result["status"] == "no_model"
    assert sent == [(channel_type, key, NO_MODEL)]


# -- human node -----------------------------------------------------------------------------------

def test_the_trigger_context_map_is_gone():
    assert not hasattr(human_node, "_TRIGGER_CONTEXT_MAP")


async def test_a_trigger_human_node_in_a_slack_run_never_uses_the_channel_row_id(monkeypatch):
    seen: dict = {}

    def capture(data):
        seen.update(data)
        return "the answer"

    async def no_log(*a, **k):
        return None

    monkeypatch.setattr("langgraph.types.interrupt", capture)
    monkeypatch.setattr(human_node.activity_manager, "log_event", no_log)
    node = await human_node.create_human_node({"notification_channel": "trigger", "node_name": "human"})
    state = {
        "messages": [],
        "actions": [],
        "trigger_context": {**SLACK_PAYLOAD, "_channel_type": "slack", "_channel_id": "chan-row-id"},
    }
    await node(state)
    assert seen["notification_channel"] == "chat"
    assert "slack_channel_id" not in seen and "slack_bot_id" not in seen


# -- agent prompt -----------------------------------------------------------------------------------

def test_agent_prompt_for_a_slack_run_says_the_reply_is_automatic():
    text = build_trigger_reply_instructions(SLACK_PAYLOAD)
    assert "Slack" in text and "automatically" in text
    assert "tool" not in text.lower()
