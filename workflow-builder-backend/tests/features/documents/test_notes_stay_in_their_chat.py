"""What an agent notes while it reads a file is for that chat only."""

import pytest

from app.features.evaluation.task_judge import TaskValidationResult
from app.features.tools import scratchpad_tool
from app.features.workflow import node_tester
from app.features.workflow.agent_tester import run_standalone_agent_stream
from tests.features.approvals.agent_kit import agent_config, asks, call, in_agent_node
from tests.features.approvals.conftest import agents, answer, rows, run, team, work  # noqa: F401
from tests.features.documents.test_files_stay_until_the_end import SEND, file

SECRET = "Page 1: Ann earns 900."
NOTE = call("write_scratchpad", "w1", content=SECRET)
LOOK = call("read_scratchpad", "w2")


@pytest.fixture(autouse=True)
def pads(reader, monkeypatch):
    reader.documents.update({"doc-1": "one", "doc-2": "two"})
    monkeypatch.setattr(scratchpad_tool, "_scratchpads", {})
    return scratchpad_tool._scratchpads


async def say(thread_id: str, *files: dict) -> None:
    _ = [e async for e in run_standalone_agent_stream("a-1", "go", thread_id, list(files))]


async def test_another_chat_does_not_read_them(agents, team, answer, pads):  # noqa: F811
    team.says(asks(NOTE), asks(SEND))
    await say("t-1", file())  # it waits for a reviewer, so its notes are still needed
    team.says(asks(LOOK), "Theirs.")
    await say("t-2", file("doc-2"))
    assert SECRET not in str(team.model.seen[-1]) and "Scratchpad is empty" in team.told()[-1]
    team.says(asks(LOOK), "Mine.")
    await answer()
    assert team.told()[-1] == SECRET and pads == {}


async def test_the_test_of_a_node_has_notes_of_its_own(team, pads, monkeypatch):  # noqa: F811
    async def node(node_id):
        return {"id": node_id, "name": "Mailer", "node_type": "agent", "config": agent_config(guard={})}

    async def look():
        owners.extend(pads)

    owners: list[str] = []
    monkeypatch.setattr(node_tester.node_dal, "get_node", node)
    team.during["create_note"] = look
    for _ in range(2):
        team.says(asks(NOTE), asks(call("create_note", "c1", text="hi")), "Done.")
        _ = [e async for e in node_tester.run_agent_node_test_stream("n-1", "go", [file()])]
    assert len(set(owners)) == 2 and "" not in owners and pads == {}


async def test_the_tokens_of_a_chat_are_counted_once(agents, team, fake_db):  # noqa: F811
    """The chat writes its own line in the activity log, so the step of the agent writes none."""
    team.says("Hello.")
    await say("t-1")
    assert [(r["source"], r["event_type"]) for r in fake_db.rows("logger_activity")] == [
        ("agent_testing", "llm_response"),
    ]


async def test_a_call_that_waited_for_another_one_deletes_neither_notes_nor_files(agents, team, answer, pads, fake_db, reader):  # noqa: F811
    """The agent goes on after it."""
    for row in fake_db.rows("standalone_agents"):
        row["config"]["parallel_tool_calls"] = False
    team.says(asks(SEND, NOTE))
    await say("t-1", file())
    team.says(asks(LOOK), "Mine.")
    await answer()
    assert team.told()[-1] == SECRET and pads == {} and reader.deleted == ["doc-1"]


@pytest.mark.parametrize("mode,first", [("solo", []), ("deep_agent", []), ("solo", ["Bad."])])
async def test_files_stay_while_an_agent_waits_also_in_its_second_attempt(agents, team, answer, fake_db, reader, monkeypatch, mode, first):  # noqa: F811
    async def judge(**kwargs):
        good = team.ran != []
        return TaskValidationResult(satisfied=good, reason="ok", retry_instruction="Send it", confidence=1.0)

    monkeypatch.setenv("TASK_VALIDATION_ENABLED", "true" if first else "false")
    in_agent_node(monkeypatch, validate_agent_task=judge)
    for row in fake_db.rows("standalone_agents"):
        row["config"]["execution_mode"] = mode
    team.says(*first, asks(SEND))
    await say("t-1", file())
    assert team.model.script == [] and team.ran == [] and reader.deleted == []
    team.says("Sent.")
    await answer()
    assert len(team.ran) == 1 and reader.deleted == ["doc-1"]
