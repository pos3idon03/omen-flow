"""One press of Send starts one run, however often and whenever its request arrives. The lists say which chats are at work."""

import asyncio
import uuid

import pytest

from app.dal import chat_dal
from app.features.queue import backpressure
from app.features.workflow import run_event_stream, run_requests
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, slow
from tests.features.approvals.test_the_question_that_was_shown import USER, is_user
from tests.features.approvals.test_the_server_keeps_the_chat import (  # noqa: F401
    CONV, asks_first, asks_reviewer, busy_in_its_step, long_ago, says_hello, talk,
)

PRESS = str(uuid.uuid4())
NOTHING = {"run_id": None, "thread_id": None, "message_id": None, "conversation_id": None}


async def withdraw(talk, press: str = PRESS) -> dict:  # noqa: F811
    response = await talk.client.post(f"/runs/requests/{press}/withdraw")
    assert response.status_code == 200, response.text
    return response.json()


# -- one press -----------------------------------------------------------------------------------------------------------------


async def test_a_second_request_gets_the_run_of_the_first(talk, says_hello):  # noqa: F811
    talk.thread = None
    assert await talk.send(request_id=PRESS) == 200
    first = talk.reply
    await talk.work()
    assert await talk.send(request_id=PRESS) == 200 and talk.reply == first
    assert talk.redis.jobs == [] and len(await talk.shown()) == 1
    assert (await talk.row())["metadata"]["request_id"] == PRESS


async def test_the_pending_row_names_the_request(talk):  # noqa: F811
    await talk.send(request_id=PRESS)
    row = await talk.row()
    assert row["message_type"] == "pending" and row["metadata"]["request_id"] == PRESS


async def test_two_that_arrive_at_once_start_one_run(talk, monkeypatch):  # noqa: F811
    gate = slow(monkeypatch, chat_dal, "get_conversation")

    async def send():
        assert await talk.send(request_id=PRESS) == 200
        return talk.reply

    first = asyncio.create_task(send())
    await reached(gate)
    second = asyncio.create_task(send())
    gate.go.set()
    assert await ended(first) == await ended(second)
    assert len(talk.redis.jobs) == 1 and len(await talk.shown()) == 1


async def test_an_answer_that_is_sent_twice_counts_once(talk, asks_first):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    sent = {"interrupt_id": asked["metadata"]["interrupt_id"], "request_id": PRESS}
    assert await talk.answer(**sent) == 200
    first = talk.reply
    await talk.work()

    async def shown():
        return [asked]

    talk.shown = shown
    assert await talk.answer(**sent) == 200 and talk.reply == first and talk.redis.jobs == []


@pytest.mark.parametrize("how", ["refused", "failed"])
async def test_after_a_refusal_the_same_request_is_tried_afresh(talk, says_hello, monkeypatch, how):  # noqa: F811
    async def full():
        if how == "failed":
            raise ConnectionError("down")
        return True

    with monkeypatch.context() as patch:
        patch.setattr(backpressure, "is_overloaded", full)
        assert await talk.send(request_id=PRESS) == 503
    assert await talk.send(request_id=PRESS) == 200
    assert (await talk.work())["status"] == "completed" and len(await talk.shown()) == 1


async def test_a_request_whose_server_crashed_never_starts_twice(talk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(run_requests, "WAIT_SECONDS", 0.01)
    await run_requests.claim(USER, PRESS, "r-crashed")
    assert await talk.send(request_id=PRESS) == 503 and talk.redis.jobs == []
    assert await withdraw(talk) == NOTHING
    assert await run_event_stream.is_cancellation_requested("r-crashed")
    assert await talk.send(request_id=PRESS) == 409


async def test_the_same_id_of_somebody_else_is_another_request(talk, monkeypatch):  # noqa: F811
    await talk.send(request_id=PRESS)
    first = talk.reply
    is_user(monkeypatch, "somebody")
    talk.thread = "t-2"
    assert await withdraw(talk, str(uuid.uuid4())) == NOTHING
    assert await talk.send(conversation_id=None, request_id=PRESS) == 200
    assert talk.reply["run_id"] != first["run_id"] and len(talk.redis.jobs) == 2
    assert (await withdraw(talk))["run_id"] == talk.reply["run_id"]


async def test_a_second_request_is_answered_before_anybody_looks_at_the_rights(talk, says_hello, monkeypatch):  # noqa: F811
    """A refusal would say that nothing was started."""
    await talk.send(request_id=PRESS)
    first = talk.reply
    is_user(monkeypatch, USER, "Viewer")
    assert await talk.send(request_id=PRESS) == 200 and talk.reply == first
    assert await talk.send(request_id=str(uuid.uuid4())) == 403 and talk.reply["refused"]


async def test_it_is_known_for_as_long_as_the_records_of_a_run(talk, says_hello):  # noqa: F811
    await talk.send(request_id=PRESS)
    first = talk.reply
    await talk.work()
    talk.redis.redis.pass_time(24 * 29)
    assert await talk.send(request_id=PRESS) == 200 and talk.reply == first


# -- withdrawn -----------------------------------------------------------------------------------------------------------------


async def test_a_request_that_is_withdrawn_before_it_arrives_never_starts(talk):  # noqa: F811
    assert await withdraw(talk) == NOTHING == await withdraw(talk)
    assert await talk.send(request_id=PRESS) == 409 and talk.reply["code"] == "request_withdrawn"
    assert talk.redis.jobs == [] and await talk.shown() == []


async def test_one_that_has_begun_is_named_instead(talk):  # noqa: F811
    await talk.send(request_id=PRESS)
    begun = {**{key: talk.reply[key] for key in NOTHING if key in talk.reply}, "conversation_id": CONV}
    assert await withdraw(talk) == begun and begun["run_id"]
    assert await talk.send(request_id=PRESS) == 200 and talk.reply["run_id"] == begun["run_id"]


async def test_a_withdrawal_waits_for_a_request_that_is_just_being_started(talk, monkeypatch):  # noqa: F811
    gate = slow(monkeypatch, chat_dal, "get_conversation")
    sending = asyncio.create_task(talk.send(request_id=PRESS))
    await reached(gate)
    withdrawing = asyncio.create_task(withdraw(talk))
    gate.go.set()
    assert await ended(sending) == 200
    assert (await ended(withdrawing))["run_id"] == talk.run_id


# -- which chats are at work ------------------------------------------------------------------------------------------------------


@pytest.fixture(params=["/chat/conversations", "/chat/threads"])
def running(request, talk, monkeypatch):  # noqa: F811
    """What the list says about the conversation."""
    async def listed(**kwargs):
        row = {"conversation_type": "agent", "title": "x", "created_at": "2026-01-01"}
        threads = [{"id": CONV, "kind": "chat", **row}, {"id": str(uuid.uuid4()), "kind": "deep_agent", **row}]
        return {"threads": threads, "total": 2, "has_more": False}

    monkeypatch.setattr(chat_dal, "list_unified_threads_paginated", listed)
    for row in talk.db.rows("chat_conversations"):
        row["created_at"] = "2026-01-01"

    async def read():
        response = await talk.client.get(request.param)
        assert response.status_code == 200, response.text
        found = response.json()
        found = found["threads"] if isinstance(found, dict) else found
        assert all(c["running_run_id"] is None for c in found if c["id"] != CONV)
        return next(c["running_run_id"] for c in found if c["id"] == CONV)

    return read


async def test_the_lists_name_the_run_that_is_at_work(talk, request, running):  # noqa: F811
    gate = busy_in_its_step(talk, request)
    assert await running() is None
    await talk.send()
    assert await running() == talk.run_id
    task = asyncio.create_task(talk.work())
    await reached(gate)
    assert await running() == talk.run_id
    gate.go.set()
    await ended(task)
    assert await running() is None


async def test_a_question_that_waits_is_no_run_at_work_until_the_reviewer_answers(  # noqa: F811
    talk, request, asks_reviewer, running, rows, client, work,
):
    await talk.send()
    await talk.work()
    assert await running() is None
    if talk.kind == "agent":
        gate = request.getfixturevalue("team").during["send_mail"] = Gate()
    else:
        gate = request.getfixturevalue("run").before["boss"] = Gate()
    await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    task = asyncio.create_task(work())
    await reached(gate)
    assert await running() == rows()[0]["id"].replace("-", "")
    gate.go.set()
    await ended(task)
    assert await running() is None


async def test_a_dead_run_is_not_listed_as_at_work(talk, running):  # noqa: F811
    await talk.send()
    talk.redis.jobs.clear()
    long_ago(talk)
    assert await running() is None


async def test_without_redis_no_run_is_said_to_be_at_work(talk, running, monkeypatch):  # noqa: F811
    await talk.send()

    async def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr(talk.redis.redis, "get", down)
    long_ago(talk)
    assert await running() is None


async def test_a_page_takes_two_queries_for_its_messages(talk, running, monkeypatch):  # noqa: F811
    await talk.send()
    real, asked = chat_dal.db_manager.table, []

    def table(name):
        asked.append(name)
        return real(name)

    monkeypatch.setattr(chat_dal.db_manager, "table", table)
    await running()
    assert asked.count("chat_messages") == 2, "one for those that wait and one for questions, whatever the number of chats"
