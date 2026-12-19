"""The chat of an agent without a conversation, as in the builder: its thread says what is at work and what it asks."""

import asyncio

import pytest

from app.features.workflow import pause_gate
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender
from tests.features.approvals.test_stop_and_shutdown import ended, reached
from tests.features.approvals.test_the_question_that_was_shown import is_user
from tests.features.approvals.test_the_server_keeps_the_chat import AGENT, busy_in_its_step, talk  # noqa: F401

pytestmark = pytest.mark.parametrize("talk", ["agent"], indirect=True)


@pytest.fixture
def seen(talk, client, fake_db):  # noqa: F811
    """What the thread says of itself: its run and its question. The list of threads says the same of the run."""
    for thread in ("t-1", "t-2"):
        fake_db.seed("agent_chat_history", {"agent_id": AGENT, "thread_id": thread, "role": "user", "content": "before"})
        fake_db.seed("conversation_owners", {"thread_id": thread, "user_id": fake_db.rows("chat_conversations")[0]["user_id"]})

    async def read() -> tuple[str | None, dict | None]:
        response = await client.get(f"/agents/{AGENT}/chat/t-1/history")
        assert response.status_code == 200, response.text
        history = response.json()
        threads = (await client.get(f"/agents/{AGENT}/chat/threads")).json()["threads"]
        assert {t["thread_id"]: t["running_run_id"] for t in threads} == {"t-1": history["running_run_id"], "t-2": None}
        return history["running_run_id"], history["open_question"]

    return read


async def test_a_run_is_named_while_it_is_queued_and_at_work(talk, seen, request):  # noqa: F811
    gate = busy_in_its_step(talk, request)
    assert await seen() == (None, None)
    await talk.send(conversation_id=None)
    assert await seen() == (talk.run_id, None)
    task = asyncio.create_task(talk.work())
    await reached(gate)
    assert await seen() == (talk.run_id, None)
    assert (await talk.client.post(f"/runs/{talk.run_id}/terminate")).json()["terminated"]
    await ended(task)
    assert await seen() == (None, None)


async def test_a_queued_run_whose_job_is_lost_is_not_named(talk, seen):  # noqa: F811
    await talk.send(conversation_id=None)
    talk.redis.jobs.clear()
    assert await seen() == (None, None)


@pytest.mark.parametrize("who", ["sender", "reviewer"])
async def test_an_open_question_is_shown_as_its_event_had_it(talk, seen, team, rows, answer, monkeypatch, who):  # noqa: F811
    if who == "sender":
        for_the_sender(monkeypatch)
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    await talk.send(conversation_id=None)
    await talk.work()
    asked = talk.events()[-1]
    assert asked["type"] == "interrupt" and await seen() == (None, asked)
    if who == "sender":
        shown = {"decision": "approved", "interrupt_id": asked["interrupt_id"], "conversation_id": None}
        await talk.post(f"/agents/{AGENT}/chat/t-1/resume", **shown)
        assert await seen() == (talk.run_id, None)
        await talk.work()
    else:
        assert asked["resume_run_id"] == rows()[0]["id"].replace("-", "")
        await answer()
    assert await seen() == (None, None)


async def test_until_the_worker_takes_the_answer_of_a_reviewer_the_question_names_the_run(  # noqa: F811
    talk, seen, team, rows, client, work,
):
    team.says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    await talk.send(conversation_id=None)
    await talk.work()
    asked = talk.events()[-1]
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert (await seen())[1]["resume_run_id"] == asked["resume_run_id"]
    await work()
    assert await seen() == (None, None)


async def test_the_history_is_shown_when_nobody_can_tell_the_rest(talk, seen, monkeypatch):  # noqa: F811
    await talk.send(conversation_id=None)

    async def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr(talk.redis.redis, "get", down)
    monkeypatch.setattr(pause_gate, "open_pauses", down)
    assert await seen() == (None, None)


async def test_nobody_else_reads_it(talk, seen, client, monkeypatch):  # noqa: F811
    await talk.send(conversation_id=None)
    is_user(monkeypatch, "somebody")
    assert (await client.get(f"/agents/{AGENT}/chat/t-1/history")).status_code == 404
    assert (await client.get(f"/agents/{AGENT}/chat/threads")).json()["threads"] == []


async def test_a_list_of_threads_takes_one_call_to_redis(talk, seen, client, monkeypatch):  # noqa: F811
    real, calls = talk.redis.redis.pipeline, []

    def pipeline(**kwargs):
        calls.append(1)
        return real(**kwargs)

    monkeypatch.setattr(talk.redis.redis, "pipeline", pipeline)
    assert len((await client.get(f"/agents/{AGENT}/chat/threads")).json()["threads"]) == 2 and len(calls) == 1
