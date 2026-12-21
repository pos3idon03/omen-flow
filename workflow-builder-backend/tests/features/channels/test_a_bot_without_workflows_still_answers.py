"""A bot that has no workflow to run answers with the General Assistant, on every kind of channel.

A personal bot answers for its owner, a shared one for nobody: then the run reads only the files sent to that bot.
"""

import hashlib
from contextlib import aclosing

import pytest
from cryptography.fernet import Fernet
from langchain_core.messages import HumanMessage

from app.features.agents.general_agent import GENERAL_AGENT_ID
from app.features.channels import channel_replier
from app.features.shared_files.whose import NotYourAttachmentError
from app.features.workflow import agent_tester, channel_liaison_flow, routing_agent
from app.features.tools.attached_document_tool import READ
from app.graph.nodes.agent_node.documents import attached_documents
from app.features.workflow.agent_tester import run_standalone_agent_stream as real_stream
from app.features.workflow.agent_text import CUT_OFF, NO_ANSWER, NO_RESPONSE

NO_WORKFLOW = "I couldn't find a workflow for that. Try describing it another way."
NO_MODEL = "This bot isn't ready to run workflows yet. Ask whoever set it up to choose a model for it."
FAILED = "Sorry, I couldn't answer that just now. Please try again in a moment."
BUSY = "I'm still answering your previous message. Please wait for that answer, then write again."
APPROVAL = "That needs an approval, which can't be given here. Please ask for it in the app."
QUESTION = "I can't finish that here: it needs an answer in the app."
TOOL_FAILED = "A tool failed while answering. Please try again later or ask in the app."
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
    assert call["channel_id"] is None, "the files of a personal bot are its owner's"
    assert call["message"] == "what is 2+2?"
    assert fake_db.rows("routing_logs"), "the message is logged as before"


@KINDS
@pytest.mark.parametrize("llm", ["llm-1", None], ids=["with a model", "without"])
async def test_a_shared_bot_without_workflows_answers_too(fake_db, sent, assistant, workflows, channel_type, llm):
    seed(fake_db, channel_type, llm=llm, owner=None)
    assert (await hears(channel_type))["status"] == "general_assistant"
    [call] = assistant.calls
    assert sent == ["Hello there"] and call["requester_user_id"] is None
    assert call["channel_id"] == f"chan-{channel_type}", "it reads the files sent to this bot"


@pytest.mark.parametrize("owner", [OWNER, None], ids=["personal", "shared"])
async def test_when_no_workflow_fits_the_general_assistant_answers(
    fake_db, sent, assistant, workflows, monkeypatch, no_decision_model, owner,
):
    seed(fake_db, "slack", owner=owner)
    workflows.append({"id": "wf-1", "name": "A", "description": ""})
    no_workflow_fits(monkeypatch)
    assert (await hears("slack"))["status"] == "general_assistant"
    assert sent == ["Hello there"] and len(assistant.calls) == 1
    assert fake_db.rows("routing_logs"), "the message is logged as before"


def no_workflow_fits(monkeypatch) -> None:
    """The liaison model finds none. Only with ``no_decision_model``: else the decision model chooses."""
    async def liaison(**_):
        return {}

    monkeypatch.setattr(channel_liaison_flow, "to_liaison_refs", lambda w: w)
    monkeypatch.setattr(channel_liaison_flow, "route_with_liaison_llm", liaison)
    monkeypatch.setattr(channel_liaison_flow, "liaison_result_to_matches", lambda w, r: (None, []))


def waits(fake_db, state: str, **payload) -> None:
    """A proposal of the liaison that waits for the sender on the Telegram bot."""
    fake_db.seed("pending_route_selections", {
        "id": "pending-1", "channel_id": "chan-telegram", "channel_type": "telegram",
        "sender_key": channel_replier.extract_sender_key("telegram", PAYLOADS["telegram"]),
        "state": state, "resolved": False, "expires_at": "2999-01-01T00:00:00+00:00",
        "payload": {"event_payload": PAYLOADS["telegram"], "attachments": [{"original_name": "a.pdf"}], **payload},
    })


@pytest.mark.parametrize("state,payload,reply,routed", [
    ("awaiting_attachment_summary", {"draft_message": "file it"}, "an invoice",
     "file it\n\nAttachment summary:\nan invoice"),
    ("awaiting_confirm", {"primary": {"id": "wf-1", "name": "A"}, "original_message": "file it"},
     "clarify: it is an invoice", "file it\n\nClarification: it is an invoice"),
], ids=["a description of the files", "a clarification"])
async def test_when_no_workflow_fits_after_a_reply_the_general_assistant_answers(
    fake_db, sent, assistant, workflows, monkeypatch, no_decision_model, state, payload, reply, routed,
):
    seed(fake_db, "telegram")
    workflows.append({"id": "wf-1", "name": "A", "description": ""})
    no_workflow_fits(monkeypatch)
    waits(fake_db, state, **payload)
    assert (await hears("telegram", reply))["status"] == "general_assistant"
    assert sent == ["Hello there"]
    [call] = assistant.calls
    assert call["message"] == routed and call["attachments"] == [{"original_name": "a.pdf"}]
    assert [row["incoming_message"] for row in fake_db.rows("routing_logs")] == [reply], "logged as a first message is"


async def test_a_bot_without_a_model_and_without_workflows_answers(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram", llm=None)
    assert (await hears("telegram"))["status"] == "general_assistant"
    assert sent == ["Hello there"]


async def test_a_bot_without_a_model_but_with_workflows_says_it_needs_one(
    fake_db, sent, assistant, workflows, no_decision_model,
):
    seed(fake_db, "telegram", llm=None)
    workflows.append({"id": "wf-1", "name": "A", "description": ""})
    assert (await hears("telegram"))["status"] == "no_model"
    assert sent == [NO_MODEL] and assistant.calls == []


@pytest.mark.parametrize("change", [
    {"skills": ["tool-0", "tool-mail"]},
    {"skill_approval_configs": {"tool-0": {"enabled": True}}},
    {"execution_mode": "crew"},
    {"library_skills": ["00000000-0000-0000-0000-0000000000a1"]},
], ids=["another tool", "a reviewer", "other agents", "a skill"])
@pytest.mark.parametrize("owner,status,answer", [
    (None, "no_workflows", NO_WORKFLOW), (OWNER, "general_assistant", "Hello there"),
], ids=["shared", "personal"])
async def test_a_general_assistant_with_more_reach_answers_only_on_a_personal_bot(
    fake_db, sent, assistant, workflows, change, owner, status, answer,
):
    """Nobody signed in to a shared bot: it gets only the tools that the General Assistant was seeded with.

    A personal bot answers only its owner, so there it has all its tools.
    """
    fake_db.seed("tools", {"id": "tool-mail", "name": "mail", "source_tool": "gmail_send"})
    [row] = fake_db.rows("standalone_agents")
    row["config"] = {**row["config"], **change}
    seed(fake_db, "telegram", owner=owner)
    assert (await hears("telegram"))["status"] == status
    assert sent == [answer] and len(assistant.calls) == (1 if owner else 0)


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


@pytest.mark.parametrize("asked,told", [
    ({"interrupt_prompt": "Which one?", "interrupt_type": "clarification"}, QUESTION),
    ({"interrupt_prompt": "Which one?"}, QUESTION),
    ({"interrupt_prompt": "Send the mail?", "interrupt_type": "guard", "tool_name": "gmail_send"}, APPROVAL),
    ({"interrupt_prompt": "gmail_send failed", "interrupt_type": "tool_failure", "tool_name": "gmail_send"}, TOOL_FAILED),
], ids=["a question", "a question of no type", "an approval", "a failed tool"])
async def test_after_a_question_of_the_assistant_the_next_message_is_answered(
    fake_db, sent, assistant, workflows, asked, told,
):
    """Nobody on the channel can answer it, so it is closed. The sender is not told to try again: that asks again."""
    seed(fake_db, "telegram")
    assistant.ends = [{"type": "guard_pending", **asked}, {"type": "interrupt", **asked}]
    assert (await hears("telegram"))["status"] == "general_assistant_interrupted"
    assistant.ends = [{"type": "done", "response": "Hello there"}]
    assert (await hears("telegram"))["status"] == "general_assistant"
    assert sent == [told, "Hello there"]


async def test_a_message_while_the_last_one_is_answered_is_told_to_wait(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram")
    # As ``_refusals_as_events`` sends the ThreadBusyError of the lock of the thread.
    assistant.ends = [{"type": "error", "message": "This conversation is still working on your last message.",
                       "code": "thread_busy", "refused": True}]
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


# -- the files sent to a shared bot --------------------------------------------------------------------------------------

def sent_to(channel_id: str) -> dict:
    """A file as a shared bot stores it, still to be read."""
    return {
        "original_name": "a.pdf", "file_type": "pdf", "mime_type": "application/pdf", "file_url": "x",
        "storage_path": f"channels/{channel_id}/pdf/{'a' * 32}_a.pdf",
    }


async def first_event(attachment: dict) -> str:
    stream = real_stream(
        GENERAL_AGENT_ID, "read it", "t-files", [attachment], requester_user_id=None, channel_id="chan-shared",
    )
    async with aclosing(stream) as events:
        return await anext(events)


async def test_a_shared_bot_passes_on_what_it_was_sent(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram", owner=None)
    await routing_agent.route_incoming_message(
        "chan-telegram", "telegram", "read it", {}, {**PAYLOADS["telegram"], "text": "read it"},
        attachments=[sent_to("chan-telegram")],
    )
    [call] = assistant.calls
    assert call["attachments"] == [sent_to("chan-telegram")] and call["channel_id"] == "chan-telegram"


async def test_the_run_of_a_shared_bot_reads_the_files_sent_to_that_bot(assistant, fake_redis):
    assert (await first_event(sent_to("chan-shared")))["type"] == "thread_id"


async def test_a_file_of_another_bot_is_still_refused(assistant, fake_redis):
    with pytest.raises(NotYourAttachmentError):
        await first_event(sent_to("chan-other"))


# -- whose conversation --------------------------------------------------------------------------------------------------

async def test_a_conversation_that_somebody_else_took_is_not_continued(fake_db, sent, assistant, workflows):
    seed(fake_db, "telegram", owner=None)
    thread = routing_agent.channel_thread_id("chan-telegram", "1001")
    fake_db.seed("conversation_owners", {"thread_id": thread, "user_id": "mallory"})
    assert (await hears("telegram"))["status"] == "general_assistant_failed"
    assert sent == [FAILED] and assistant.calls == []


async def test_the_id_of_a_conversation_cannot_be_worked_out(fake_db, sent, assistant, workflows, monkeypatch):
    """Channel ids and chat ids are no secrets: the id needs the key of the server too."""
    seed(fake_db, "telegram")
    await hears("telegram")
    thread = assistant.calls[0]["thread_id"]
    plain = hashlib.sha256(b"chan-telegram:1001").hexdigest()
    assert plain[:24] not in thread
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert routing_agent.channel_thread_id("chan-telegram", "1001") != thread


def test_a_run_without_a_bot_does_not_read_the_files_of_the_bot_of_the_last_one():
    """What the conversation has saved holds the bot of the run before. Each run says its own."""
    path = sent_to("chan-shared")["storage_path"]
    said = [HumanMessage(content=f"{READ}(document='{path}')")]
    before = {"messages": said, "channel_id": "chan-shared", "requester_user_id": ""}
    now = {**before, **agent_tester._build_initial_state([], "go", agent_id=GENERAL_AGENT_ID)}
    assert attached_documents({**before, "messages": said}) == [path], "the bot's own run reads it"
    assert attached_documents({**now, "messages": said}) == []
