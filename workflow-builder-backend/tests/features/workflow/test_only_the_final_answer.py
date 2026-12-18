"""An agent that works in several parts gives one answer: not the text of each part in front of it.

The texts of its steps, its team or its debate are what the answer is made from. The chat, its history and whatever is
exported from it get what the agent returns. An agent without such parts is shown as it speaks, as before.
"""

import json
import uuid

import pytest
from langchain_core.tools import StructuredTool

from app.features.workflow import agent_tester, node_tester, workflow_executor
from app.graph.nodes.agent_node import modes
from tests.features.approvals.agent_kit import IN_APP, TOOLS, agent_config, asks, call, fills_in_forms, one_agent
from tests.features.approvals.conftest import agents, answer, flow, rows, run, team, work  # noqa: F401
from tests.features.workflow.test_live_status import chat, judged, no_sandbox  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_sandbox")

HEADING = "# Report on lamps"
ONE, TWO, FINAL = (f"{HEADING}\n{text}" for text in ("Lamps are lit.", "Lamps are dear.", "Lamps are lit and dear."))
LINK = "[lamps.pdf](https://files.example/lamps.pdf?token=x1)"
PARTS = {
    "plan_execute": ({}, [ONE, TWO, FINAL]),
    "crew": ({"crew_config": {"members": [{"name": "Ann", "role": "Clerk"}], "max_rounds": 2}}, [ONE, TWO, FINAL]),
    "debate": ({"debate_config": {"perspectives": [{"name": "Ann", "stance": "for"}, {"name": "Bob", "stance": "against"}], "max_rounds": 1}}, [ONE, TWO, FINAL]),
    "code_exec": ({}, [f"{ONE}\n```python\nprint(1)\n```", FINAL]),
    "deep_agent": ({}, [asks(call("task", "c1", description="Look", subagent_type="general-purpose")), ONE, FINAL]),
}


def chunks(events: list[dict]) -> str:
    return "".join(e.get("content", "") for e in events if e["type"] == "chunk")


def thoughts(events: list[dict]) -> str:
    return "".join(e["content"] for e in events if e["type"] == "thinking")


@pytest.fixture
def saved(fake_db):
    return lambda: [r["content"] for r in fake_db.rows("agent_chat_history") if r["role"] == "assistant"]


@pytest.mark.parametrize("mode", PARTS)
async def test_the_answer_comes_once(chat, team, saved, mode):  # noqa: F811
    config, script = PARTS[mode]
    team.says(*script)
    events = await chat(mode, **config)
    assert chunks(events) == events[-1]["response"] == FINAL and saved() == [FINAL]
    assert HEADING not in thoughts(events)


@pytest.mark.parametrize("mode", PARTS)
async def test_nor_does_the_test_of_one_node_repeat_it(team, fake_db, monkeypatch, mode):  # noqa: F811
    config, script = PARTS[mode]
    fills_in_forms(monkeypatch, team.model, steps=["Look", "Write"], next_member="Ann", instruction="Go", finish=False)
    team.says(*script)
    node = str(uuid.uuid4())
    fake_db.seed("nodes", {"id": node, "name": "a", "node_type": "agent", "config": agent_config(mode, **config)})
    events = [json.loads(e[6:]) async for e in node_tester.run_agent_node_test_stream(node, "go")]
    assert chunks(events) == events[-1]["response"] == FINAL


@pytest.mark.parametrize("mode", ["plan_execute", "crew", "debate"])
async def test_a_workflow_does_not_show_the_parts_as_thoughts(flow, team, fake_redis, monkeypatch, mode):  # noqa: F811
    config, script = PARTS[mode]
    await flow.compile(one_agent(agent_config(mode, **config)))
    fills_in_forms(monkeypatch, team.model, steps=["Look", "Write"], next_member="Ann", instruction="Go", finish=False)
    team.says(*script)
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
    events = fake_redis.events("r1")
    assert events[-1]["response"] == FINAL and json.dumps(events).count(HEADING) == 2, "its chunk, and the end"
    assert thoughts(events) == ""


@pytest.mark.parametrize("mode", [*modes._RUNNERS, "solo"])
async def test_every_mode_gives_one_answer_wherever_it_is_run(chat, flow, team, saved, fake_db, fake_redis, monkeypatch, mode):  # noqa: F811
    """A new mode fails here until it is in ``PARTS``, with a script in which each part has the heading."""
    config, script = {**PARTS, "solo": ({}, [FINAL])}[mode]
    team.says(*script)
    events = await chat(mode, **config)
    assert chunks(events) == events[-1]["response"] == FINAL and saved() == [FINAL] and HEADING not in thoughts(events)

    team.says(*script)
    node = str(uuid.uuid4())
    fake_db.seed("nodes", {"id": node, "name": "a", "node_type": "agent", "config": agent_config(mode, **config)})
    events = [json.loads(e[6:]) async for e in node_tester.run_agent_node_test_stream(node, "go")]
    assert chunks(events) == events[-1]["response"] == FINAL and HEADING not in thoughts(events)

    await flow.compile(one_agent(agent_config(mode, **config)))
    team.says(*script)
    await workflow_executor.execute_workflow_to_stream("r1", "wf-1", "go", "t-1")
    events = fake_redis.events("r1")
    assert events[-1]["response"] == FINAL and json.dumps(events).count(HEADING) == 2, "its chunk, and the end"


async def test_an_agent_without_parts_is_shown_as_it_speaks(chat, team, saved, judged):  # noqa: F811
    """With what it said before the judge sent it back."""
    judged(False, True)
    team.says("Half of it. ", asks(call("create_note", "c1", text="x")), "All of it.")
    events = await chat()
    assert [e["content"] for e in events if e["type"] == "chunk"] == ["Half of it. ", "All of it."]
    assert events[-1]["response"] == "Half of it. All of it." and saved() == ["Half of it. All of it."]


async def test_a_pause_in_the_middle_of_a_plan_gives_one_answer_after_it(chat, team, answer, saved, fake_redis):  # noqa: F811
    team.says(ONE, asks(call("send_mail", "c1", to="a@example.com")), FINAL)
    events = await chat("plan_execute")
    assert events[-1]["type"] == "interrupt" and chunks(events) == "" and saved() == []
    result, row = await answer()
    events = fake_redis.events(row["id"].replace("-", ""))
    assert chunks(events) == events[-1]["response"] == result["response"] == FINAL and saved() == [FINAL]


async def test_the_pictures_of_an_answer_are_shown_with_it(chat, team, saved, monkeypatch):  # noqa: F811
    async def stored(message):
        return message.model_copy(update={"content": f"{message.content}\n\n![a](https://files.example/a.png)"})

    monkeypatch.setattr(agent_tester, "extract_and_upload_images", stored)
    team.says(FINAL)
    events = await chat("deep_agent")
    assert chunks(events) == events[-1]["response"] == f"{FINAL}\n\n![a](https://files.example/a.png)" == saved()[0]


# -- nothing that the person needs is lost ------------------------------------------------------------------------------


def breaks(_messages):
    raise ValueError("purple elephant")


@pytest.mark.parametrize("mode", ["plan_execute", "crew", "debate"])
async def test_when_the_answer_cannot_be_written_the_person_gets_what_was_found(chat, team, saved, mode):  # noqa: F811
    team.says("Lamps are lit.", "Lamps are dear.", breaks)
    events = await chat(mode, **PARTS[mode][0])
    told = events[-1]["response"]
    assert told.startswith("The final answer could not be written because of an error. This is what was found:")
    assert told.count("Lamps are lit.") == told.count("Lamps are dear.") == 1 and "elephant" not in told
    assert chunks(events) == told and saved() == [told]


async def test_what_a_failed_step_said_is_not_told_as_found(chat, team):  # noqa: F811
    team.says(breaks, "Lamps are dear.", breaks)
    told = (await chat("plan_execute"))[-1]["response"]
    assert told.endswith("This is what was found:\n\nLamps are dear.")


@pytest.mark.parametrize("last", ["The file is ready.", f"Here: {LINK}"])
async def test_the_link_of_a_step_reaches_the_answer_once(chat, team, monkeypatch, last):  # noqa: F811
    async def link(filename: str = "") -> str:
        return LINK

    monkeypatch.setitem(TOOLS, "get_pdf_download_link", "pdf")
    team.tools.append(StructuredTool.from_function(coroutine=link, name="get_pdf_download_link", description="x"))
    team.says(asks(call("get_pdf_download_link", "c1", filename="lamps.pdf")), "Made.", last)
    events = await chat("plan_execute")
    assert events[-1]["response"].count(LINK) == 1 and events[-1]["response"].startswith(last)


async def test_a_step_is_told_to_give_only_its_findings(chat, team):  # noqa: F811
    team.says("Lit.", "Dear.", FINAL)
    await chat("plan_execute")
    rule = "Only the later steps read your answer"
    assert [rule in str(messages[0].content) for messages in team.model.seen] == [True, True, False]
    assert all("Send the mail" in str(messages[0].content) for messages in team.model.seen), "the task of the agent"
