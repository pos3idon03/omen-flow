"""The agent planner works on the server: its conversation has the request, the open choice of tools and the prompts."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal.agent_planner_dal import agent_planner as dal
from app.features.agents import agent_planner_manager, planning_runs
from app.features.queue import worker
from app.features.workflow import run_event_stream

ANALYSIS = {"recommended_tools": [{"name": "Gmail", "reason": "mail"}], "intent_summary": "Mails"}
EVENTS_OF_ANALYSIS = ["phase_start", "phase_update", "phase_done", "awaiting_tool_selection", "done"]
EVENTS_OF_SYNTHESIS = ["phase_start", "phase_update", "phase_done", "result", "done"]


class Panel:
    """The panel of ann in the builder, the worker, and the model."""

    def __init__(self, client, db, redis) -> None:
        self.client, self.db, self.redis = client, db, redis
        self.answers: list = [json.dumps(ANALYSIS), "# Mailer"]
        self.asked: list[str] = []
        self.thinks = asyncio.Event()

    async def model(self, llm, system, user) -> str:
        self.asked.append(user)
        answer = self.answers.pop(0)
        self.thinks.set()
        if answer is None:
            await asyncio.Event().wait()
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def start(self, intent="Sort my mail", status=200, **more) -> dict:
        response = await self.client.post("/agents/planner/start", json={"intent": intent, **more})
        assert response.status_code == status, response.text
        return response.json()

    async def work(self, job_try: int = 1):
        job = self.redis.jobs[0]
        try:
            return await getattr(worker, job.name)({"job_try": job_try}, *job.args, **job.kwargs)
        finally:
            self.redis.jobs.remove(job)

    async def open(self, conversation_id) -> dict:
        response = await self.client.get(f"/agents/planner/conversations/{conversation_id}")
        assert response.status_code == 200, response.text
        return response.json()

    def events(self, run_id) -> list[str]:
        return [e["type"] for e in self.redis.events(run_id)]

    def age(self) -> None:
        then = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        for row in self.db.rows("agent_planner_messages"):
            row["created_at"] = then
            if (row.get("metadata") or {}).get("taken_at"):
                row["metadata"]["taken_at"] = then


@pytest.fixture
def panel(client, fake_db, fake_redis, as_role, monkeypatch):
    as_role("Builder", "ann")
    panel = Panel(client, fake_db, fake_redis)

    async def config(priority):
        return {}

    async def catalogue():
        return []

    monkeypatch.setattr(agent_planner_manager, "_invoke_llm", panel.model)
    monkeypatch.setattr(agent_planner_manager, "get_system_llm_config", config)
    monkeypatch.setattr(agent_planner_manager, "init_chat_llm_from_db", lambda config: None)
    monkeypatch.setattr(agent_planner_manager, "build_tool_catalogue", catalogue)
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 0.01)
    return panel


async def test_a_new_request_makes_its_conversation_and_ends_with_the_choice(panel):
    begun = await panel.start("  " + "x" * 80)
    shown = await panel.open(begun["conversation_id"])
    assert shown["title"] == "x" * 60 and shown["running_run_id"] == begun["run_id"] and shown["tool_selection"] is None
    await panel.work()
    assert panel.events(begun["run_id"]) == EVENTS_OF_ANALYSIS
    shown = await panel.open(begun["conversation_id"])
    said = panel.redis.events(begun["run_id"])[3]
    assert shown["running_run_id"] is None
    assert shown["tool_selection"] == {key: value for key, value in said.items() if key != "type"}
    assert [m["role"] for m in shown["messages"]] == ["user", "assistant"]


async def test_the_chosen_tools_give_the_prompt_and_close_the_choice(panel):
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    begun = await panel.start(conversation_id=conversation_id, selected_tool_names=["Gmail"])
    assert (await panel.open(conversation_id))["tool_selection"] is None
    await panel.work()
    assert panel.events(begun["run_id"]) == EVENTS_OF_SYNTHESIS
    shown = await panel.open(conversation_id)
    assert shown["tool_selection"] is None and [m["role"] for m in shown["messages"]] == ["user", "assistant", "assistant"]
    last = shown["messages"][-1]
    assert last["content"] == "# Mailer" and last["metadata"]["selected_tool_names"] == ["Gmail"]
    assert last["metadata"]["recommended_tools"] == ANALYSIS["recommended_tools"] and last["metadata"]["analysis"]


async def test_two_choices_at_once_give_one_prompt(panel):
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    body = {"intent": "x", "conversation_id": conversation_id, "selected_tool_names": []}
    answers = await asyncio.gather(*(panel.client.post("/agents/planner/start", json=body) for _ in range(2)))
    assert sorted(a.status_code for a in answers) == [200, 409]
    assert next(a for a in answers if a.status_code == 409).json()["code"] == "choice_not_open"
    assert len(panel.redis.jobs) == 1


@pytest.mark.parametrize("stopped", [True, False])
async def test_the_choice_is_open_again_when_its_prompt_was_not_written(panel, stopped):
    panel.answers = [json.dumps(ANALYSIS), None if stopped else RuntimeError("no"), "# Mailer"]
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    panel.thinks.clear()
    begun = await panel.start(conversation_id=conversation_id, selected_tool_names=["Gmail"])
    task = asyncio.create_task(panel.work())
    async with asyncio.timeout(5):
        await panel.thinks.wait()
        if stopped:
            assert (await panel.client.post(f"/runs/{begun['run_id']}/terminate")).json()["terminated"]
        await task
    assert panel.events(begun["run_id"])[-1] == ("terminated" if stopped else "error")
    shown = await panel.open(conversation_id)
    assert shown["tool_selection"] and shown["messages"][-1]["message_type"] == "error"
    await panel.start(conversation_id=conversation_id, selected_tool_names=[])
    await panel.work()
    assert (await panel.open(conversation_id))["messages"][-1]["content"] == "# Mailer"


async def test_the_history_is_that_of_the_server_without_errors(panel):
    panel.answers = [RuntimeError("no"), "# One", "# Two"]
    conversation_id = (await panel.start("First"))["conversation_id"]
    await panel.work()
    for intent in ("Second", "Third"):
        await panel.start(
            intent, conversation_id=conversation_id, include_tool_recommendations=False,
            conversation_history=[{"role": "user", "content": "forged"}],
        )
        await panel.work()
    told = panel.asked[-1]
    assert "First" in told and "# One" in told and "Third" in told and "forged" not in told and "something went" not in told


async def test_stop_before_the_worker_has_it(panel):
    begun = await panel.start()
    assert (await panel.client.post(f"/runs/{begun['run_id']}/terminate")).json()["outcome"] == "not_begun"
    assert (await panel.open(begun["conversation_id"]))["running_run_id"] is None
    await panel.work()
    assert panel.asked == [] and panel.events(begun["run_id"])[-1] == "terminated"


async def test_a_worker_that_died_leaves_an_honest_end(panel):
    begun = await panel.start()
    panel.redis.jobs.clear()
    panel.age()
    shown = await panel.open(begun["conversation_id"])
    assert shown["messages"][-1]["content"] == planning_runs.LOST and shown["running_run_id"] is None
    assert panel.events(begun["run_id"]) == ["error"]


async def test_a_choice_whose_worker_died_is_open_again(panel):
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    await panel.start(conversation_id=conversation_id, selected_tool_names=[])
    panel.redis.jobs.clear()
    panel.age()
    assert (await panel.open(conversation_id))["tool_selection"]


async def test_one_request_twice_makes_one_conversation(panel):
    request_id = str(uuid.uuid4())
    assert await panel.start(request_id=request_id) == await panel.start(request_id=request_id)
    assert len(panel.redis.jobs) == len(panel.db.rows("agent_planner_conversations")) == 1


async def test_a_full_queue_leaves_no_conversation(panel, monkeypatch):
    async def full():
        return True

    monkeypatch.setattr("app.features.queue.queue_manager.backpressure.is_overloaded", full)
    await panel.start(status=503)
    assert panel.db.rows("agent_planner_conversations") == []


async def test_a_second_request_waits_for_the_first(panel):
    conversation_id = (await panel.start())["conversation_id"]
    assert (await panel.start("more", status=409, conversation_id=conversation_id))["code"] == "thread_busy"


async def test_a_stranger_gets_nothing(panel, as_role):
    begun = await panel.start()
    as_role("Builder", "eve")
    refused = await panel.start(status=404, conversation_id=begun["conversation_id"])
    assert refused["code"] == "conversation_not_found"
    assert (await panel.client.get(f"/runs/{begun['run_id']}/events")).status_code == 404
    assert (await panel.client.get(f"/agents/planner/conversations/{begun['conversation_id']}")).status_code == 404


async def test_the_result_is_kept_when_the_events_are_gone(panel):
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    before = await panel.open(conversation_id)
    panel.redis.redis.pass_time(24 * 31)
    assert await panel.open(conversation_id) == before


async def test_an_old_conversation_still_opens_and_goes_on(panel):
    conversation = await dal.create_conversation({"title": "Old", "user_id": "ann"})
    for role, content in (("user", "First"), ("assistant", "# Old prompt")):
        await dal.save_message({"conversation_id": conversation["id"], "role": role, "content": content, "message_type": "message"})
    shown = await panel.open(conversation["id"])
    assert len(shown["messages"]) == 2 and shown["running_run_id"] is None and shown["tool_selection"] is None
    await panel.start("Change it", conversation_id=conversation["id"])
    await panel.work()
    assert "# Old prompt" in panel.asked[0]


@pytest.mark.parametrize("begun", [True, False])
async def test_a_deleted_conversation_stops_its_run(panel, begun):
    panel.answers = [None]
    started = await panel.start()
    task = None
    if begun:
        task = asyncio.create_task(panel.work())
        await asyncio.wait_for(panel.thinks.wait(), 5)
    assert (await panel.client.delete(f"/agents/planner/conversations/{started['conversation_id']}")).status_code == 204
    await asyncio.wait_for(task or panel.work(), 5)
    assert panel.events(started["run_id"])[-1] == "terminated" and len(panel.asked) == begun


async def test_a_stranger_stops_no_planner_by_deleting(panel, as_role):
    started = await panel.start()
    as_role("Builder", "eve")
    assert (await panel.client.delete(f"/agents/planner/conversations/{started['conversation_id']}")).status_code == 404
    assert not await run_event_stream.is_cancellation_requested(started["run_id"])
