"""What the server answers about runs, as ``tests/fixtures/run_answers.json`` has it: the fakes of both browsers read that file.

Each id stands there under a name of its own, as they are new each time.
"""

import json
import re
import uuid
from pathlib import Path

from app.features.workflow.run_event_stream import TERMINAL_EVENT_TYPES
from app.features.workflow.run_publisher import publish_event
from tests.features.agents.test_the_agent_planner_goes_on_without_a_browser import panel  # noqa: F401
from tests.features.approvals.test_stopped_runs import SEND
from tests.features.approvals.test_the_latest_run_of_a_dialog import START, dialog  # noqa: F401

ANSWERS = json.loads((Path(__file__).parents[2] / "fixtures" / "run_answers.json").read_text())


def named(told, **ids: str):
    text = json.dumps(told)
    for name, value in ids.items():
        text = text.replace(value, name.replace("_", "-"))
    return json.loads(re.sub(r'("started_at": )"[^"]+"', r'\1"2026-01-01T12:00:00+00:00"', text))


def of(begun: dict) -> dict[str, str]:
    return {"run_1": begun["run_id"], "thread_1": begun["thread_id"]}


async def test_the_latest_run_of_a_workflow(run, dialog, fake_redis):  # noqa: F811
    begun = await dialog.start()
    assert named(await dialog.latest(), **of(begun)) == ANSWERS["my_latest_run"]["running"]
    await dialog.work()
    assert named(await dialog.latest(), **of(begun)) == ANSWERS["my_latest_run"]["over"]


async def test_the_latest_run_that_waits_for_a_reviewer(run, dialog):  # noqa: F811
    run.plan = [SEND]
    begun = await dialog.start()
    await dialog.work()
    waiting = await dialog.latest()
    asked = waiting["open_question"]
    ids = {"interrupt_1": asked["interrupt_id"], "run_2": asked["resume_run_id"]}
    assert named(waiting, **of(begun), **ids) == ANSWERS["my_latest_run"]["waiting"]


async def test_the_reply_to_a_start(run, dialog, fake_db):  # noqa: F811
    begun = await dialog.start()
    assert named(begun, **of(begun)) == ANSWERS["start"]["without_a_conversation"]
    conversation = str(uuid.uuid4())
    fake_db.seed("chat_conversations", {"id": conversation, "user_id": "ann", "title": "New Chat", "thread_id": None})
    begun = await dialog.start(conversation_id=conversation)
    assert named(begun, **of(begun), message_1=begun["message_id"]) == ANSWERS["start"]["in_a_conversation"]


async def test_the_status_of_a_run(run, dialog, client):  # noqa: F811
    begun = await dialog.start()

    async def status() -> dict:
        told = (await client.get(f"/runs/{begun['run_id']}/status")).json()
        return named(told, **of(begun), **({"event_1": told["last_event_id"]} if told["last_event_id"] else {}))

    assert await status() == ANSWERS["run_status"]["queued"]
    await publish_event(begun["run_id"], {"type": "thread_id", "thread_id": begun["thread_id"]})
    assert await status() == ANSWERS["run_status"]["running"]
    await publish_event(begun["run_id"], {"type": "done", "response": "It is done.", "attachments": []})
    assert await status() == ANSWERS["run_status"]["over"]


async def test_a_withdrawn_request(run, dialog, client):  # noqa: F811
    async def withdraw(request_id: str) -> dict:
        return (await client.post(f"/runs/requests/{request_id}/withdraw")).json()

    assert await withdraw(str(uuid.uuid4())) == ANSWERS["withdraw"]["nothing_began"]
    request_id = str(uuid.uuid4())
    begun = await dialog.start(request_id=request_id)
    assert named(await withdraw(request_id), **of(begun)) == ANSWERS["withdraw"]["had_begun"]


async def test_the_agent_planner(panel):  # noqa: F811
    begun = await panel.start()
    ids = {"run_1": begun["run_id"], "conversation_1": begun["conversation_id"]}
    assert named(begun, **ids) == ANSWERS["agent_planner"]["start"]
    await panel.work()
    assert panel.redis.events(begun["run_id"]) == ANSWERS["agent_planner"]["analysis"]
    shown = await panel.open(begun["conversation_id"])
    assert shown["tool_selection"] == ANSWERS["agent_planner"]["tool_selection"]
    begun = await panel.start(conversation_id=begun["conversation_id"], selected_tool_names=["Gmail"])
    await panel.work()
    assert panel.redis.events(begun["run_id"]) == ANSWERS["agent_planner"]["synthesis"]


def test_the_events_that_end_a_run():
    assert ANSWERS["last_events"] == sorted(TERMINAL_EVENT_TYPES)
