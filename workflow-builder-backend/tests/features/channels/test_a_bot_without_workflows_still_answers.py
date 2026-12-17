"""A personal bot whose owner can run no workflow on it answers with the General Assistant, on every kind of channel.

A shared bot says that it has no workflow, as before.
"""

import pytest

from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.channels import channel_replier
from app.features.workflow import channel_liaison_flow, routing_agent
from app.features.workflow.agent_text import CUT_OFF, NO_ANSWER, NO_RESPONSE

NO_WORKFLOW = "I couldn't find a workflow for that. Try describing it another way."
NO_MODEL = "This bot isn't ready to run workflows yet. Ask whoever set it up to choose a model for it."
FAILED = "Sorry, I couldn't answer that just now. Please try again in a moment."
BUSY = "I'm still answering your previous message. Please wait for that answer, then write again."
OWNER = "00000000-0000-0000-0000-00000000000a"
PAYLOADS = {
    "telegram": {"chat_id": "1001", "chat_type": "private", "from_id": "42", "from": "alice", "message_id": "7"},
    "slack": {"slack_channel": "C1", "thread_ts": "1.0", "ts": "1.0", "slack_user_id": "U9", "is_dm": False},
}
OWNER_SENDER = {"telegram": "42", "slack": "U9"}  # a personal bot answers only its owner
OTHER_CONVERSATION = {  # the owner again, elsewhere
    "telegram": {"chat_id": "-500", "chat_type": "group"},
    "slack": {"thread_ts": "2.0"},
}
KINDS = pytest.mark.parametrize("channel_type", ["telegram", "slack"])


@pytest.fixture
def sent(monkeypatch) -> list:
    out: list = []

    async def record(channel, channel_type, text, event_payload=None, **_):
        out.append(text)
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", record)
    return out


@pytest.fixture
def workflows(monkeypatch) -> list:
    """What the owner could run on this channel. Empty by default."""
    rows: list = []

    async def fetch(channel_type, allowed):
        return rows

    monkeypatch.setattr(channel_liaison_flow, "fetch_candidate_workflows", fetch)
    return rows


def seed(fake_db, channel_type: str, llm: str | None = "llm-1", owner: str | None = OWNER) -> None:
    config = {"owner_sender_id": OWNER_SENDER[channel_type]} if owner else {}
    fake_db.seed("trigger_channels", {
        "id": f"chan-{channel_type}", "channel_type": channel_type, "config": config,
        "is_active": True, "user_id": owner, "llm_config_id": llm,
    })


async def hears(channel_type: str, text: str = "hi", **payload) -> dict:
    return await routing_agent.route_incoming_message(
        f"chan-{channel_type}", channel_type, text, {}, {**PAYLOADS[channel_type], "text": text, **payload},
    )


# -- who answers ---------------------------------------------------------------------------------------------------------

@KINDS
async def test_without_workflows_the_general_assistant_answers(fake_db, sent, assistant, workflows, channel_type):
    seed(fake_db, channel_type)
    result = await hears(channel_type, "what is 2+2?")
    assert result["status"] == "general_assistant"
    assert sent == ["Hello there"]
    [call] = assistant.calls
    assert call["agent_id"] == GENERAL_AGENT_ID and call["requester_user_id"] == OWNER
    assert call["message"] == "what is 2+2?"
    assert fake_db.rows("routing_logs"), "the message is logged as before"


@KINDS
@pytest.mark.parametrize("llm,said", [("llm-1", NO_WORKFLOW), (None, NO_MODEL)])
async def test_a_shared_bot_without_workflows_says_so_as_before(fake_db, sent, assistant, workflows, channel_type, llm, said):
    seed(fake_db, channel_type, llm=llm, owner=None)
    await hears(channel_type)
    assert sent == [said] and assistant.calls == []


async def test_when_no_workflow_fits_the_bot_says_so(fake_db, sent, assistant, workflows, monkeypatch):
    seed(fake_db, "slack")
    workflows.append({"id": "wf-1", "name": "A", "description": ""})

    async def liaison(**kwargs):
        return None

    monkeypatch.setattr(channel_liaison_flow, "to_liaison_refs", lambda w: w)
    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", liaison)
    monkeypatch.setattr(channel_liaison_flow, "liaison_result_to_matches", lambda w, r: (None, []))
    assert (await hears("slack"))["status"] == "no_match"
    assert sent == [NO_WORKFLOW] and assistant.calls == []


async def test_a_bot_without_a_model_and_without_workflows_answers(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram", llm=None)
    assert (await hears("telegram"))["status"] == "general_assistant"
    assert sent == ["Hello there"]


async def test_a_bot_without_a_model_but_with_workflows_says_it_needs_one(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram", llm=None)
    workflows.append({"id": "wf-1", "name": "A", "description": ""})
    assert (await hears("telegram"))["detail"] == "channel_llm_not_configured"
    assert sent == [NO_MODEL] and assistant.calls == []


@pytest.mark.parametrize("change", [
    {"skills": ["tool-0", "tool-mail"]},
    {"skill_approval_configs": {"tool-0": {"enabled": True}}},
    {"execution_mode": "crew"},
], ids=["another tool", "a reviewer", "other agents"])
async def test_a_general_assistant_with_more_reach_is_not_used(fake_db, sent, assistant, workflows, change):
    """Nobody signed in to a bot: it gets only the tools that the General Assistant was seeded with."""
    fake_db.seed("tools", {"id": "tool-mail", "name": "mail", "source_tool": "gmail_send"})
    [row] = fake_db.rows("standalone_agents")
    row["config"] = {**row["config"], **change}
    seed(fake_db, "telegram")
    assert (await hears("telegram"))["status"] == "no_workflows"
    assert sent == [NO_WORKFLOW] and assistant.calls == []


# -- what the sender reads -----------------------------------------------------------------------------------------------

async def test_a_cut_off_answer_says_so(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram")
    assistant.ends = [{"type": "done", "response": "The first half", "unfinished": CUT_OFF}]
    assert (await hears("telegram"))["status"] == "general_assistant"
    assert sent == ["The first half\n\n(This answer was cut off before its end.)"]


@pytest.mark.parametrize("ends,raises", [
    ([{"type": "error", "message": "secret provider detail"}], None),
    ([{"type": "chunk", "content": "half"}], RuntimeError("secret provider detail")),
    ([{"type": "chunk", "content": "half"}, {"type": "terminated", "reason": "idle", "message": "Stopped"}], None),
    ([{"type": "done", "response": NO_RESPONSE, "unfinished": NO_ANSWER}], None),
    ([], None),
], ids=["error", "raises", "idle", "no answer", "nothing"])
async def test_when_the_assistant_fails_the_sender_gets_a_plain_sentence(
    fake_db, sent, assistant, workflows, caplog, ends, raises,
):
    seed(fake_db, "slack")
    assistant.ends, assistant.raises = ends, raises
    assert (await hears("slack"))["status"] == "general_assistant_failed"
    assert sent == [FAILED]
    assert "secret" not in caplog.text


async def test_after_a_question_of_the_assistant_the_next_message_is_answered(fake_db, sent, assistant, workflows):
    """Nobody on the channel can answer it, so it is closed."""
    seed(fake_db, "telegram")
    assistant.ends = [
        {"type": "guard_pending", "question": "Which one?"}, {"type": "interrupt", "question": "Which one?"},
    ]
    assert (await hears("telegram"))["status"] == "general_assistant_failed"
    assistant.ends = [{"type": "done", "response": "Hello there"}]
    assert (await hears("telegram"))["status"] == "general_assistant"
    assert sent == [FAILED, "Hello there"]


async def test_a_message_while_the_last_one_is_answered_is_told_to_wait(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram")
    # As ``_refusals_as_events`` sends the ThreadBusyError of the lock of the thread.
    assistant.ends = [{"type": "error", "message": "This conversation is still working on your last message.",
                       "code": "thread_busy"}]
    assert (await hears("telegram"))["status"] == "general_assistant_busy"
    assert sent == [BUSY]


# -- one conversation ----------------------------------------------------------------------------------------------------

@KINDS
async def test_one_conversation_on_the_channel_is_one_conversation_with_the_assistant(
    fake_db, sent, assistant, workflows, channel_type,
):
    seed(fake_db, channel_type)
    await hears(channel_type)
    await hears(channel_type)
    await hears(channel_type, **OTHER_CONVERSATION[channel_type])
    first, again, other = (call["thread_id"] for call in assistant.calls)
    assert first == again and first != other
    assert "U9" not in first and "1001" not in first, "no sender id in the thread id"
