"""Nothing happens twice, no answer is lost, and no client writes what only the server knows: for agents and workflows."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import chat_dal
from app.features.queue import worker
from app.features.workflow import agent_history, agent_tester, chat_turns, pause_gate, run_event_stream, run_requests
from app.features.workflow.run_event_stream import request_cancellation
from app.features.workflow.run_publisher import publish_event
from app.utils.errors import ThreadBusyError
from tests.features.approvals.test_stop_and_shutdown import ended, reached
from tests.features.approvals.test_the_question_that_was_shown import USER, is_user
from tests.features.approvals.test_the_server_keeps_the_chat import (  # noqa: F401
    AGENT, CONV, asks_first, asks_reviewer, busy_in_its_step, long_ago, says_hello, talk,
)

PRESS = str(uuid.uuid4())
NOTHING = {"run_id": None, "thread_id": None, "message_id": None, "conversation_id": None}
DONE = {"type": "done", "response": "It is sent.", "attachments": []}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(run_requests, "WAIT_SECONDS", 0.01)


async def withdraw(talk) -> dict:  # noqa: F811
    return (await talk.client.post(f"/runs/requests/{PRESS}/withdraw")).json()


def forgets_its_answer(monkeypatch) -> None:
    """The API dies between queueing the run and keeping what it answered."""
    async def died(*args):
        return None

    monkeypatch.setattr(run_requests, "started", died)


# -- one press, one run ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("when", ["works", "has ended"])
async def test_a_run_that_had_begun_is_named_when_its_request_is_withdrawn(talk, request, monkeypatch, when):  # noqa: F811
    forgets_its_answer(monkeypatch)
    gate = busy_in_its_step(talk, request)
    await talk.send(request_id=PRESS)
    begun = {**{key: talk.reply[key] for key in NOTHING if key in talk.reply}, "conversation_id": CONV}
    task = asyncio.create_task(talk.work())
    await reached(gate)
    if when == "has ended":
        gate.go.set()
        await ended(task)
    assert await withdraw(talk) == begun == await withdraw(talk)
    gate.go.set()
    await ended(task)


async def test_a_run_that_still_waits_never_begins_after_it_was_withdrawn(talk, says_hello, monkeypatch):  # noqa: F811
    forgets_its_answer(monkeypatch)
    await talk.send(request_id=PRESS)
    assert await withdraw(talk) == NOTHING
    assert (await talk.work())["status"] == "terminated" and await withdraw(talk) == NOTHING


@pytest.mark.parametrize("taken", [False, True])
async def test_a_lost_reply_of_the_queue_is_no_refusal_when_the_job_is_there(talk, says_hello, monkeypatch, taken):  # noqa: F811
    real = talk.redis.arq_pool.enqueue_job

    async def lost(*args, **kwargs):
        await real(*args, **kwargs)
        if taken:
            await talk.work()
        raise ConnectionError("gone")

    monkeypatch.setattr(talk.redis.arq_pool, "enqueue_job", lost)
    assert await talk.send(request_id=PRESS) == 200 and talk.reply["status"] == "queued"
    if not taken:
        assert (await talk.work())["status"] == "completed"
    assert (await talk.row())["message_type"] == "exchange"
    first = talk.reply
    assert await talk.send(request_id=PRESS) == 200 and talk.reply == first


async def test_when_nobody_can_say_whether_it_is_queued_nothing_is_taken_back(talk, says_hello, monkeypatch):  # noqa: F811
    real = talk.redis.arq_pool.enqueue_job

    async def down(*args):
        raise ConnectionError("down")

    with monkeypatch.context() as patch:
        async def lost(*args, **kwargs):
            await real(*args, **kwargs)
            patch.setattr(talk.redis.arq_pool, "exists", down)
            raise ConnectionError("gone")

        patch.setattr(talk.redis.arq_pool, "enqueue_job", lost)
        assert await talk.send(request_id=PRESS) == 503
        assert talk.reply["code"] == "request_being_started" and "refused" not in talk.reply, "it may still come"
    assert await talk.send(request_id=PRESS) == 503 and len(talk.redis.jobs) == 1, "it may be there, so no second one"
    assert (await talk.work())["status"] == "completed"
    assert (await talk.row())["message_type"] == "exchange"


@pytest.mark.parametrize("lost", ["nothing", "claim"])
async def test_the_text_may_be_sent_again_only_when_it_is_certain_that_nothing_was_queued(talk, monkeypatch, lost):  # noqa: F811
    async def down(*args, **kwargs):
        raise ConnectionError("down")

    monkeypatch.setattr(talk.redis.arq_pool, "enqueue_job", down)
    if lost == "claim":
        monkeypatch.setattr(run_requests, "release", down)
    assert await talk.send(request_id=PRESS) == 503 and talk.reply.get("refused") == (True if lost == "nothing" else None)
    assert talk.db.rows("chat_messages") == []


async def test_a_request_whose_first_one_got_no_answer_yet_is_not_refused(talk):  # noqa: F811
    await run_requests.claim(USER, PRESS, "r1")
    assert await talk.send(request_id=PRESS) == 503
    assert talk.reply["code"] == "request_being_started" and "refused" not in talk.reply


async def test_a_withdrawn_request_says_in_which_conversation_its_run_is(talk, says_hello):  # noqa: F811
    await talk.send(request_id=PRESS)
    assert await withdraw(talk) == {
        "run_id": talk.run_id, "thread_id": "t-1", "message_id": talk.reply["message_id"], "conversation_id": CONV,
    }


async def test_a_refusal_does_not_undo_a_withdrawal(fake_redis):
    await run_requests.claim(USER, PRESS, "r1")
    assert await run_requests.withdraw(USER, PRESS) == {}
    await run_requests.release(USER, PRESS)
    await run_requests.started(USER, PRESS, {"run_id": "r1"})
    with pytest.raises(run_requests.RequestWithdrawnError):
        await run_requests.claim(USER, PRESS, "r2")
    other = str(uuid.uuid4())
    await run_requests.claim(USER, other, "r3")
    await run_requests.release(USER, other)
    assert await run_requests.claim(USER, other, "r4") is None


# -- an answer is never lost -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("later", [{"type": "terminated"}, {"type": "error", "message": "No."}])
async def test_an_answer_that_is_there_stays(talk, later):  # noqa: F811
    await talk.send()
    await publish_event(talk.run_id, DONE)
    before = await talk.row()
    await publish_event(talk.run_id, later)
    assert await talk.row() == before and before["response"] == DONE["response"]
    assert talk.events()[-1]["type"] == "done", "the screen does not read an error next to the answer"


async def test_an_answer_that_arrives_between_the_look_and_the_stop_stays(talk, monkeypatch):  # noqa: F811
    await talk.send()
    real, sent = chat_dal.update_message, []

    async def update(*args, **kwargs):
        if not sent:
            sent.append(1)
            await publish_event(talk.run_id, DONE)
        return await real(*args, **kwargs)

    monkeypatch.setattr(chat_dal, "update_message", update)
    await publish_event(talk.run_id, {"type": "terminated"})
    assert (await talk.row())["message_type"] == "exchange"


def fails_to_write(talk, monkeypatch, kind: str, times: int) -> list:  # noqa: F811
    real, failed = talk.redis.redis.xadd, []

    async def add(key, fields):
        if json.loads(fields["data"])["type"] == kind and len(failed) < times:
            failed.append(kind)
            raise ConnectionError("down")
        return await real(key, fields)

    monkeypatch.setattr(talk.redis.redis, "xadd", add)
    return failed


@pytest.mark.parametrize("kind,times", [("thread_id", 1), ("thread_id", 99), ("done", 1), ("done", 99)])
async def test_a_write_to_redis_that_fails_ends_no_run(talk, says_hello, monkeypatch, kind, times):  # noqa: F811
    failed = fails_to_write(talk, monkeypatch, kind, times)
    await talk.send()
    assert (await talk.work())["status"] == "completed" and failed
    row = await talk.row()
    assert row["message_type"] == "exchange" and "error" not in [e["type"] for e in talk.events()]
    assert (kind in [e["type"] for e in talk.events()]) == (times == 1)


async def test_the_answer_of_a_reviewer_finds_its_row_when_the_first_note_failed(  # noqa: F811
    talk, asks_reviewer, answer, monkeypatch,
):
    async def lost(*args):
        return None

    monkeypatch.setattr(chat_turns, "expect", lost)
    await talk.send()
    await talk.work()
    await answer()
    row = await talk.row()
    assert row["message_type"] == "exchange" and row["response"]


# -- a worker that was killed ----------------------------------------------------------------------------------------------------


async def killed(talk, request) -> asyncio.Task:  # noqa: F811
    """The run is at work, and then its worker is gone: arq still has its key, and the thread's has expired."""
    gate = busy_in_its_step(talk, request)
    await talk.send()
    job = talk.redis.jobs[-1]
    task = asyncio.create_task(talk.work())
    await reached(gate)
    task.gate = gate
    long_ago(talk)
    talk.redis.arq_pool.running.add(job.job_id)
    return task


async def test_a_run_whose_worker_was_killed_has_ended(talk, request, monkeypatch):  # noqa: F811
    task = await killed(talk, request)
    assert (await talk.row())["message_type"] == "pending", "it is at work"
    talk.redis.redis.store.pop("thread_run:t-1")
    assert (await talk.row())["message_type"] == "pending", "it may be about to write its end"
    monkeypatch.setattr(chat_turns, "WRITES_ITS_END", timedelta(0))
    row = await talk.row()
    assert row["message_type"] == "error" and row["metadata"]["error"] == chat_turns.UNKNOWN_END
    await publish_event(talk.run_id, DONE)
    assert (await talk.row())["response"] == DONE["response"], "a real result replaces that"
    task.gate.go.set()
    await ended(task)


async def test_a_run_that_had_not_begun_is_tried_again(talk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(chat_turns, "WRITES_ITS_END", timedelta(0))
    await talk.send()
    long_ago(talk)
    talk.redis.arq_pool.running.add(talk.redis.jobs.pop().job_id)
    assert [(await talk.row())["message_type"] for _ in range(2)] == ["pending", "pending"]


# -- what a client may write -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [
    {"message_type": "pending"}, {"message_type": "odd"}, {"metadata": {"run_id": "r"}}, {"metadata": {"resume_run_id": "r"}},
    {"metadata": {"request_id": "r"}},
])
async def test_a_client_cannot_write_what_only_the_server_knows(talk, says_hello, body):  # noqa: F811
    await talk.send()
    await talk.work()
    before = await talk.row()
    path = f"/chat/conversations/{CONV}/messages"
    assert (await talk.client.patch(f"{path}/{before['id']}", json=body)).status_code == 422
    assert (await talk.client.post(path, json={"query": "q", "response": "r", **body})).status_code == 422
    assert await talk.shown() == [before]


async def test_new_metadata_of_a_client_keeps_what_the_server_wrote(talk, says_hello):  # noqa: F811
    await talk.send(request_id=PRESS)
    await talk.work()
    row = await talk.row()
    path = f"/chat/conversations/{CONV}/messages/{row['id']}"
    saved = (await talk.client.patch(path, json={"metadata": {"liked": True}})).json()["metadata"]
    assert saved == {"liked": True, "run_id": talk.run_id, "request_id": PRESS}


@pytest.mark.parametrize("kind", ["question", "answer"])
async def test_a_run_does_not_begin_in_the_row_of_a(talk, asks_first, kind):  # noqa: F811
    await talk.send()
    await talk.work()
    if kind == "answer":
        await talk.answer()
        await talk.work()
    before, jobs = await talk.shown(), len(talk.redis.jobs)
    assert await talk.send(message_id=before[-1]["id"]) == 409
    assert (talk.reply["code"], talk.reply["refused"]) == ("message_has_answer", True)
    assert await talk.shown() == before and len(talk.redis.jobs) == jobs


# -- questions ---------------------------------------------------------------------------------------------------------------------


async def test_an_answer_has_a_row_of_its_own(talk, asks_first):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    assert await talk.answer() == 200 and talk.reply["message_id"] != asked["id"]
    await talk.work()
    first, second = await talk.shown()
    assert first == asked and (second["query"], second["message_type"]) == ("approved", "exchange")


async def test_an_answer_that_comes_too_late_closes_the_row_that_asked(talk, asks_first):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    await talk.answer()
    await talk.work()
    assert await talk.answer(interrupt_id=asked["metadata"]["interrupt_id"], row=asked) == 409
    assert talk.reply["code"] == "no_question_waiting"
    first = (await talk.shown())[0]
    assert first["metadata"] == {**asked["metadata"], "closed_reason": talk.reply["detail"]}
    assert (first["message_type"], first["response"]) == (asked["message_type"], asked["response"])


async def test_the_worker_closes_the_row_that_asked_too(talk, asks_first):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    await talk.answer()
    await publish_event(talk.run_id, {"type": "error", "message": "Too late.", "code": "no_question_waiting", "refused": True})
    first, second = await talk.shown()
    assert first["metadata"] == {**asked["metadata"], "closed_reason": "Too late."}
    assert (second["message_type"], second["metadata"]["error"]) == ("withdrawn", "Too late.")


@pytest.mark.parametrize("code", ["thread_busy", "question_not_shown", "waiting_for_reviewer"])
async def test_another_refusal_leaves_the_question_open(talk, asks_first, code):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    await talk.answer()
    await publish_event(talk.run_id, {"type": "error", "message": "No.", "code": code, "refused": True})
    assert (await talk.shown())[0] == asked


async def test_a_question_can_be_left(talk, asks_first, monkeypatch):  # noqa: F811
    await talk.send()
    await talk.work()
    asked = await talk.row()
    path = f"/chat/conversations/{CONV}/messages/{asked['id']}/close"
    for reason in ("You left it.", "Again."):
        response = await talk.client.post(path, json={"reason": reason})
        assert response.status_code == 200
        assert response.json() == {**asked, "metadata": {**asked["metadata"], "closed_reason": "You left it."}}
    is_user(monkeypatch, "somebody")
    assert (await talk.client.post(path, json={"reason": "x"})).status_code == 404


async def test_only_a_question_can_be_left(talk, says_hello):  # noqa: F811
    await talk.send()
    await talk.work()
    row = await talk.row()
    path = f"/chat/conversations/{CONV}/messages"
    response = await talk.client.post(f"{path}/{row['id']}/close", json={"reason": "x"})
    assert response.status_code == 409 and response.json()["code"] == "not_a_question"
    assert (await talk.client.post(f"{path}/{uuid.uuid4()}/close", json={"reason": "x"})).status_code == 404
    assert await talk.row() == row


# -- a hung tool -------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("talk", ["agent"], indirect=True)
@pytest.mark.parametrize("own,is_cut", [(None, True), (30, False)])
async def test_an_agent_that_does_nothing_is_ended_but_no_tool_before_its_own_limit(  # noqa: F811
    talk, request, monkeypatch, own, is_cut,
):
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    monkeypatch.setattr(agent_tester, "_idle_seconds", lambda: 0.1)
    talk.db.rows("standalone_agents")[0]["config"]["tool_timeout"] = own
    gate = busy_in_its_step(talk, request)
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    done, _ = await asyncio.wait({task}, timeout=2 if is_cut else 0.3)
    assert bool(done) == is_cut
    gate.go.set()
    await ended(task)
    assert (await talk.row())["message_type"] == ("terminated" if is_cut else "exchange")


def test_the_idle_limit_is_longer_than_any_tool_may_take(monkeypatch):
    monkeypatch.setenv("DEEP_AGENT_STEP_IDLE_SECONDS", "10")
    monkeypatch.setenv("TOOL_TIMEOUT", "400")
    assert agent_tester._idle_seconds() > 400


# -- the chat without a conversation ---------------------------------------------------------------------------------------------


@pytest.fixture
async def history(talk):  # noqa: F811
    async def read() -> list[tuple[str, str]]:
        rows = (await talk.client.get(f"/agents/{AGENT}/chat/t-1/history")).json()["messages"]
        return [(row["role"], row["content"]) for row in rows]

    return read


only_agents = pytest.mark.parametrize("talk", ["agent"], indirect=True)


@only_agents
async def test_the_test_chat_keeps_the_message_from_the_queue_on(talk, says_hello, history):  # noqa: F811
    await talk.send("hi", conversation_id=None, request_id=PRESS)
    assert await history() == [("user", "hi")]
    await talk.send("hi", conversation_id=None, request_id=PRESS)
    await talk.work()
    assert await history() == [("user", "hi"), ("assistant", "Hello.")]


@only_agents
async def test_the_test_chat_keeps_the_answer_when_nobody_can_tell_whether_it_was_deleted(
    talk, says_hello, history, monkeypatch,  # noqa: F811
):
    async def fails(_):
        raise ConnectionError("away")

    await talk.send("hi", conversation_id=None)
    monkeypatch.setattr(agent_history, "is_deleted", fails)
    await talk.work()
    assert await history() == [("user", "hi"), ("assistant", "Hello.")]


@only_agents
@pytest.mark.parametrize("how", ["stopped", "failed", "cut off"])
async def test_the_test_chat_keeps_how_a_run_ended(talk, request, history, how):  # noqa: F811
    gate = busy_in_its_step(talk, request)
    await talk.send("hi", conversation_id=None)
    if how == "stopped":
        await request_cancellation(talk.run_id)
        await talk.work()
    else:
        task = asyncio.create_task(talk.work())
        await reached(gate)
        if how == "failed":
            request.getfixturevalue("team").model.script[:] = [ValueError("purple")]
            gate.go.set()
            await ended(task)
        else:
            task.cancel()
            gate.go.set()
            with pytest.raises(asyncio.CancelledError):
                await ended(task)
            await talk.work(job_try=2)
    last = talk.events()[-1]
    said = await history()
    assert said[0] == ("user", "hi") and len(said) == 2
    assert said[1] == ("assistant", last.get("message") or last.get("response") or chat_turns.STOPPED)


@only_agents
async def test_a_note_about_an_action_is_there_once(talk, history, fake_db):  # noqa: F811
    note = "The approved action may be partly done."
    await talk.send("hi", conversation_id=None)
    await agent_tester.save_reply(AGENT, "t-1", note, [])
    await publish_event(talk.run_id, {"type": "terminated", "message": note})
    assert await history() == [("user", "hi"), ("assistant", note)]
    await publish_event(talk.run_id, {"type": "error", "message": f"It failed.\n\n{note}"})
    assert await history() == [("user", "hi"), ("assistant", note), ("assistant", "It failed.")]


@only_agents
@pytest.mark.parametrize("when", ["at once", "by the worker"])
async def test_the_test_chat_keeps_nothing_of_a_refused_message(talk, history, monkeypatch, when):  # noqa: F811
    if when == "at once":
        async def busy(*args, **kwargs):
            raise ThreadBusyError()

        monkeypatch.setattr("app.features.queue.queue_manager.enqueue_user_workflow", busy)
        assert await talk.send("hi", conversation_id=None) == 409 and talk.reply["refused"]
    else:
        await talk.send("hi", conversation_id=None)
        assert await history() == [("user", "hi")]
        await publish_event(talk.run_id, {"type": "error", "message": "No.", "code": "agent_not_allowed", "refused": True})
    assert await history() == []


# -- rights ------------------------------------------------------------------------------------------------------------------------


@only_agents
@pytest.mark.parametrize("role,runs", [("Builder", True), ("Executor", False)])
async def test_the_worker_checks_again_who_may_use_the_agent(talk, says_hello, monkeypatch, role, runs):  # noqa: F811
    is_user(monkeypatch, USER, role)
    talk.db.seed("agent_access", {"user_id": USER, "agent_id": AGENT})
    assert await talk.send() == 200
    talk.db.tables["agent_access"] = []
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    await talk.work()
    last, row = talk.events()[-1], talk.db.rows("chat_messages")[-1]
    assert row["message_type"] == ("exchange" if runs else "withdrawn")
    if not runs:
        assert (last["code"], last["refused"]) == ("agent_not_allowed", True) and talk.db.rows("agent_chat_history") == []


@pytest.mark.parametrize("access,runs", [("Executor", True), (None, False)])
async def test_the_worker_asks_the_gateway_when_it_can(talk, says_hello, monkeypatch, access, runs):  # noqa: F811
    from app.features.auth import owner_rights
    from app.features.auth.context import AuthContext

    async def rights(user_id):
        grants = [{"workflow_id": "wf-1", "access_level": access}] if access else []
        return AuthContext(unrestricted=False, user_id=user_id, workflow_access=grants)

    await talk.send()
    if access:
        talk.db.seed("agent_access", {"user_id": USER, "agent_id": AGENT})
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("AUTH_SERVICE_KEY", "k")
    monkeypatch.setattr(owner_rights, "_ask_gateway", rights)
    await talk.work()
    last = talk.events()[-1]
    assert last["type"] == ("done" if runs else "error")
    if not runs:
        assert last["code"] == ("agent_not_allowed" if talk.kind == "agent" else "workflow_not_allowed")


@pytest.mark.parametrize("role", ["Admin", "Executor"])
async def test_the_worker_asks_again_who_is_an_administrator(talk, asks_first, monkeypatch, role):  # noqa: F811
    """Only they may read the question of somebody else that a typed answer has missed."""
    from app.features.auth import owner_rights
    from app.features.auth.context import AuthContext

    seen = []

    def app_answer(interrupt_id=None, is_admin=False):
        seen.append(is_admin)
        return real(interrupt_id, is_admin)

    async def rights(user_id):
        return AuthContext(unrestricted=False, user_id=user_id, platform_role=role,
                           workflow_access=[{"workflow_id": "wf-1", "access_level": "Executor"}])

    await talk.send()
    await talk.work()
    await talk.answer()
    talk.redis.jobs[-1].kwargs["is_admin"] = True
    talk.db.seed("agent_access", {"user_id": USER, "agent_id": AGENT})
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    monkeypatch.setenv("AUTH_SERVICE_KEY", "k")
    monkeypatch.setattr(owner_rights, "_ask_gateway", rights)
    real = pause_gate.AppAnswer
    monkeypatch.setattr(pause_gate, "AppAnswer", app_answer)
    await talk.work()
    assert seen and set(seen) == {role == "Admin"}


# -- lists ------------------------------------------------------------------------------------------------------------------------


async def test_a_run_at_work_is_listed_beyond_the_newest(talk, says_hello):  # noqa: F811
    for row in talk.db.rows("chat_conversations"):
        row["created_at"] = "2020-01-01"
    talk.db.seed("chat_conversations", *(
        {"user_id": USER, "title": "n", "mode": "manual", "created_at": f"2026-01-{day:02d}"} for day in range(1, 4)))

    async def listed():
        found = (await talk.client.get("/chat/conversations", params={"limit": 2})).json()
        return {c["id"]: c["running_run_id"] for c in found}

    assert CONV not in await listed()
    await talk.send()
    assert (await listed())[CONV] == talk.run_id and len(await listed()) == 3
    await talk.work()
    assert CONV not in await listed()


async def test_a_time_to_come_does_not_keep_a_message_waiting(talk):  # noqa: F811
    await talk.send()
    talk.redis.jobs.clear()
    later = (datetime.now(UTC) + timedelta(days=400)).isoformat()
    talk.db.rows("chat_messages")[0]["metadata"]["started_at"] = later
    assert (await talk.row())["message_type"] == "error"


async def test_the_events_of_a_run_at_work_are_not_loaded(talk, monkeypatch):  # noqa: F811
    await talk.send()
    long_ago(talk)
    await publish_event(talk.run_id, {"type": "chunk", "content": "x"})
    asked = []

    async def events_of(run_id):
        asked.append(run_id)
        return []

    monkeypatch.setattr(chat_turns, "events_of", events_of)
    assert (await talk.row())["message_type"] == "pending" and asked == []


async def test_the_last_event_says_what_is_saved_about_the_run(talk, request):  # noqa: F811
    await talk.send()
    await run_event_stream.mark_begun(talk.run_id, "t-1")
    await publish_event(talk.run_id, {"type": "tool_call", "name": "x"})
    await publish_event(talk.run_id, DONE)
    assert talk.events()[-1]["run_summary"] == (await talk.row())["metadata"]["run_summary"] == "1 tool · 0:00"


async def test_a_limit_says_itself_that_the_results_are_above(talk, request, monkeypatch):  # noqa: F811
    from app.features.workflow import workflow_executor

    if talk.kind == "agent":
        pytest.skip("only a graph of agents has partial results")
    outputs = [{"node": "A", "response": "One"}, workflow_executor._CUT_OFF]
    assert workflow_executor._results_above(outputs) == {"partial_results": True}
    assert workflow_executor._results_above(outputs[:1]) == {}


def test_every_job_of_a_person_hides_its_words():
    names = {getattr(f, "name", getattr(f, "__name__", "")) for f in worker.WorkerSettings.functions}
    told = {"run_rag_extraction", "run_memory_consolidation", "run_tool_memory_consolidation"}
    assert {f":{name}" for name in names - told} <= set(worker._HideTriggerArguments._JOBS)
