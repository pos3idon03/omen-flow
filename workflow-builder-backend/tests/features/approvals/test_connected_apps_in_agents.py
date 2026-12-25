"""Agents with Gmail as a connected app: what they send is asked first, whoever has set up the agent."""

import json
import uuid

import pytest

from app.features.approvals.without_reviewer import why_not_run
from app.features.tools.tool_manager import get_tools_and_instructions_for_node
from app.features.tools import tool_instructions, tool_playground
from app.features.workflow import agent_tester, node_tester, pause_gate, workflow_executor
from app.graph.nodes.agent_node import factory
from app.graph.nodes.agent_node.llm_setup import load_tools_and_instructions
from app.graph.nodes.agent_node.tool_execution import build_guard_lookup
from app.graph.state import IN_APP
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node, one_agent
from tests.features.tools.connected_gmail import ADMIN, ANN, BOB, GMAIL, NOTION, connect, gmail, server  # noqa: F401  fixtures

SEARCH, LABEL, SEND = "gmail_fetch_emails", "gmail_add_label_to_email", "gmail_send_email"
MAIL = {"recipient_email": "x@example.com", "subject": "Hi", "body": "Hello"}
SENDS = asks(call(SEND, "c1", **MAIL))
LABELS = asks(call(LABEL, "c1", message_id="m1", add_label_ids=["STARRED"]))
OFF = {"enabled": False, "notification_channel": "chat"}
ON_THE_PAGE = {"enabled": True, "notification_channel": "approvals_page"}


def with_gmail(mode: str = "solo", **approvals) -> dict:
    return agent_config(mode, skills=[GMAIL], skill_approval_configs=approvals and {GMAIL: approvals})


@pytest.fixture
async def chat(gmail, client, as_role, agents, fake_db, monkeypatch):  # noqa: F811
    """Ann's words to an agent with her Gmail. ``chat.events`` is what the page got."""
    await connect(client, as_role, gmail, ANN, "ann@example.com")
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)
    fake_db.rows("standalone_agents")[0]["config"] = with_gmail()

    async def say(text: str = "go", who: str = ANN, thread: str = "t-1", is_admin: bool = False) -> str:
        pauses = await pause_gate.open_pauses(thread)
        app = pause_gate.AppAnswer(interrupt_id=pauses[0].id, is_admin=is_admin) if pauses else pause_gate.AppAnswer()
        say.events = [event async for event in agent_tester.run_standalone_agent_stream(
            "a-1", text, thread, requester_user_id=who, app=app, channel_type=IN_APP,
        )]
        return say.events[-1]["type"]

    say.set_up = lambda config: fake_db.rows("standalone_agents")[0].update(config=config)
    return say


async def test_sending_is_asked_in_the_chat_without_any_setting(chat, team, gmail):  # noqa: F811
    team.says(asks(call(SEARCH, "c0", query="from:x")), SENDS, "Sent.")
    assert await chat() == "interrupt"
    assert [done["slug"] for done in gmail.executed] == [SEARCH.upper()]
    shown = json.dumps(chat.events[-1], default=str)
    assert "x@example.com" in shown and "ca_" not in shown
    assert await chat("approved") == "done"
    sent = gmail.executed[-1]
    assert (sent["slug"], sent["mail"], sent["arguments"]["subject"]) == (SEND.upper(), "ann@example.com", "Hi")


@pytest.mark.parametrize("mode", ["solo", "deep_agent"])
@pytest.mark.parametrize("said, waits", [(SENDS, True), (LABELS, False)], ids=["sends", "labels"])
async def test_a_builder_can_turn_the_question_off_but_not_for_sending(chat, team, gmail, mode, said, waits):  # noqa: F811
    chat.set_up(with_gmail(mode, **OFF))
    team.says(said, "Done.")
    assert await chat() == ("interrupt" if waits else "done"), chat.events
    assert len(gmail.executed) == (0 if waits else 1)


async def test_a_refused_mail_is_not_sent(chat, team, gmail):  # noqa: F811
    team.says(SENDS, "Not sent.")
    await chat()
    await chat("rejected")
    assert gmail.executed == []


async def test_an_admin_can_refuse_for_somebody_and_not_agree(chat, team, gmail):  # noqa: F811
    team.says(SENDS, "Not sent.")
    await chat()
    assert await chat("approved", who=ADMIN, is_admin=True) == "error" and "Only the person" in str(chat.events[-1])
    assert gmail.executed == [] and len(await pause_gate.open_pauses("t-1")) == 1
    assert await chat("rejected", who=ADMIN, is_admin=True) == "done"
    assert gmail.executed == []


async def test_one_agent_uses_the_account_of_whoever_speaks(chat, team, gmail, client, as_role):  # noqa: F811
    await connect(client, as_role, gmail, BOB, "bob@example.com")
    looks = asks(call(SEARCH, "c1", query="x"))
    team.says(looks, "Ann's.", looks, "Bob's.")
    await chat()
    await chat(who=BOB, thread="t-2")
    assert [done["mail"] for done in gmail.executed] == ["ann@example.com", "bob@example.com"]


async def test_who_connects_in_the_middle_of_a_conversation_goes_on_with_it(chat, team, gmail, client, as_role):  # noqa: F811
    team.says("Please connect Gmail first.")
    await chat(who=BOB, thread="t-2")
    assert "Connect your account for Gmail" in str(team.model.seen[-1])
    await connect(client, as_role, gmail, BOB, "bob@example.com")
    team.says(asks(call(SEARCH, "c1", query="x")), "Found.")
    await chat("I did", who=BOB, thread="t-2")
    assert [done["mail"] for done in gmail.executed] == ["bob@example.com"]


# -- Without a person there ----------------------------------------------------------------------------------------------


@pytest.fixture
async def scheduled(gmail, flow, monkeypatch):  # noqa: F811
    """A run of the admin's workflow that nobody watches."""
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)

    async def run(**approvals) -> dict:
        await flow.compile(one_agent(with_gmail(**approvals)))
        return await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", requester_user_id=ADMIN)

    return run


async def test_a_scheduled_run_refuses_what_it_can_ask_nobody(scheduled, team, gmail, rows):  # noqa: F811
    team.says(asks(call(SEARCH, "c0", query="x")), SENDS, "It was not sent.")
    result = await scheduled()
    assert not result.get("interrupted") and rows() == []
    assert [done["mail"] for done in gmail.executed] == ["admin@example.com"]
    assert "nobody is in the conversation" in team.told()[-1] and "Nothing was done" in team.told()[-1]


async def test_a_scheduled_run_waits_for_a_chosen_reviewer(scheduled, team, gmail, rows, answer):  # noqa: F811
    team.says(SENDS, "Sent.")
    assert (await scheduled(**ON_THE_PAGE))["interrupted"] and gmail.executed == []
    await answer()
    assert [done["mail"] for done in gmail.executed] == ["admin@example.com"] and len(rows()) == 1


async def test_a_test_area_reads_and_never_writes(gmail):  # noqa: F811
    *_, metadata, _names, _failed = await get_tools_and_instructions_for_node([GMAIL], user_id=ADMIN)
    refused = await why_not_run(metadata)
    assert refused(SEARCH) is None and all("reviewer" in refused(name) for name in (LABEL, SEND))


@pytest.mark.parametrize("name, args, runs", [(SEARCH, {"query": "x"}, 1), (LABEL, {"message_id": "m"}, 0), (SEND, MAIL, 0)])
async def test_a_single_call_of_the_test_area_reads_and_never_writes(gmail, name, args, runs):  # noqa: F811
    answer = await tool_instructions.invoke_mcp_tool(GMAIL, name, args, user_id=ADMIN)
    assert answer["success"] is bool(runs) and len(gmail.executed) == runs


async def test_the_playground_reads_and_never_writes(gmail, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tool_playground, "_build_playground_llm", lambda row: team.model)
    team.says("The plan.", asks(call(SEARCH, "c0", query="x")), SENDS, "Not sent.")
    answer = await tool_playground.run_playground(GMAIL, "go", user_id=ADMIN)
    assert [done["slug"] for done in gmail.executed] == [SEARCH.upper()]
    assert [step["success"] for step in answer["steps"]] == [True, False], answer


async def test_the_test_of_a_step_has_no_account_and_says_so(gmail, team, fake_db, monkeypatch):  # noqa: F811
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)
    node = str(uuid.uuid4())
    fake_db.seed("nodes", {"id": node, "name": "a", "node_type": "agent", "config": with_gmail()})
    team.says("Not here.")
    _ = [event async for event in node_tester.run_agent_node_test_stream(node, "go", requester_user_id=ADMIN)]
    told = str(team.model.seen[-1])
    assert "test of a single step" in told and "Connect your account" not in told and gmail.executed == []


async def test_who_goes_on_after_a_schedule_is_asked(gmail, team, monkeypatch):  # noqa: F811
    """In the same conversation, with the agent that is still in memory."""
    in_agent_node(monkeypatch, load_tools_and_instructions=load_tools_and_instructions)
    built, equipped = await factory._build(with_gmail()), {}
    nobody, there = [
        await factory._for_run(built, {"requester_user_id": ADMIN, "thread_id": "t-1", "channel_type": channel}, equipped)
        for channel in ("", IN_APP)
    ]
    assert SEND not in nobody.tools.guard_configs and SEND in there.tools.guard_configs


async def test_a_workflow_cannot_say_that_its_copy_of_an_app_asks_nobody(gmail):  # noqa: F811
    copy = {"id": GMAIL, "name": "Gmail", "auth_method": "composio", "composio_actions": ["GMAIL_SEND_EMAIL"], "asks_first": []}
    *_, metadata, names, _failed = await get_tools_and_instructions_for_node([copy], user_id=ADMIN)
    guards = build_guard_lookup({GMAIL: OFF}, names, metadata)
    assert guards[SEND]["enabled"] and LABEL not in guards and SEARCH not in guards


# -- What stays afterwards ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("skills, notes", [([GMAIL], 0), ([NOTION], 0), ([NOTION.upper()], 0), ([], 2)])
async def test_neither_the_shared_notes_nor_the_judge_of_a_workflow_learn_from_a_mailbox(run, monkeypatch, skills, notes):
    learned = []

    async def judged(*args):
        learned.append(args)

    async def dispatch(*args, **kwargs):
        learned.append(args)

    async def compiled(workflow_id):
        return run.compiled, one_agent(agent_config(skills=skills))

    monkeypatch.setattr(workflow_executor, "_dispatch_memory_extraction", dispatch)
    monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
    monkeypatch.setattr(workflow_executor, "_evaluate", judged)
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
    assert len(learned) == notes
