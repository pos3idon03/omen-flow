"""A run goes on and its result is in the conversation, whoever is connected: for agents and for workflows."""

import asyncio
import functools
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import chat_dal
from app.features.queue import backpressure, worker
from app.features.workflow import agent_tester, chat_turns, run_event_stream, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation, subscribe_events
from app.features.workflow.run_publisher import publish_event
from app.features.workflow.turn_results import PARTIAL_RESULTS
from tests.features.approvals.agent_kit import asks, call, chat_with_agent
from tests.features.approvals.test_a_stopped_run_never_acts import for_the_sender
from tests.features.approvals.test_stop_and_shutdown import Gate, ended, reached, shut_down, slow
from tests.features.approvals.test_the_question_that_was_shown import USER, is_user

CONV, OTHERS = str(uuid.uuid4()), str(uuid.uuid4())
WF, AGENT = "wf-1", "a-1"
SEND = ("send_mail", {"to": "a@example.com"})
FILE = {"file_url": "https://x", "file_type": "text", "mime_type": "text/plain", "original_name": "a.txt",
        "storage_path": f"people/{USER}/text/{'a' * 32}_a.txt"}


class Talk:
    """One conversation as a browser has it that may leave at any time. ``kind`` answers in it."""

    def __init__(self, kind, client, fake_db, fake_redis) -> None:
        self.kind, self.client, self.db, self.redis = kind, client, fake_db, fake_redis
        self.thread = "t-1"

    async def post(self, path, **body):
        response = await self.client.post(path, json={"conversation_id": CONV, **body})
        self.reply = response.json()
        return response.status_code

    async def send(self, text="go", **more) -> int:
        if self.kind == "agent":
            return await self.post(f"/agents/{AGENT}/chat/start", message=text, thread_id=self.thread, **more)
        return await self.post("/runs/start", workflow_id=WF, message=text, thread_id=self.thread, **more)

    async def answer(self, text="approved", row=None, **more) -> int:
        row = row or next(r for r in reversed(await self.shown()) if r["message_type"] == "clarifier")
        more = {"interrupt_id": row["metadata"]["interrupt_id"], **more}
        if self.kind == "agent":
            return await self.post(f"/agents/{AGENT}/chat/{self.thread}/resume", decision=text, **more)
        return await self.post("/runs/resume", workflow_id=WF, thread_id=self.thread, input=text, **more)

    async def work(self, job_try=1) -> dict:
        """The worker takes the job that was queued last. Afterwards arq has forgotten it, unless it is to be tried again."""
        job = self.redis.jobs[-1]
        result = await getattr(worker, job.name)({"job_try": job_try}, *job.args, **job.kwargs)
        self.redis.jobs.remove(job)
        return result

    async def shown(self) -> list[dict]:
        response = await self.client.get(f"/chat/conversations/{CONV}/messages")
        assert response.status_code == 200, response.text
        return response.json()["messages"]

    async def row(self) -> dict:
        """The newest one."""
        return (await self.shown())[-1]

    @property
    def run_id(self) -> str:
        return self.reply["run_id"]

    def events(self, run_id=None) -> list[dict]:
        return self.redis.events(run_id or self.run_id)


@pytest.fixture(params=["agent", "workflow"])
def talk(request, client, fake_db, fake_redis, monkeypatch):
    request.getfixturevalue("agents" if request.param == "agent" else "run")
    if request.param == "agent":
        request.getfixturevalue("slack")
    is_user(monkeypatch)
    fake_db.seed("chat_conversations", {"id": CONV, "user_id": USER, "title": "x", "mode": "manual"},
                 {"id": OTHERS, "user_id": "somebody", "title": "y", "mode": "manual"})
    return Talk(request.param, client, fake_db, fake_redis)


@pytest.fixture
def says_hello(talk, request):
    if talk.kind == "agent":
        request.getfixturevalue("team").says("Hello.")


@pytest.fixture
def asks_first(talk, request, monkeypatch):
    """A question for the person in the chat, and after a yes the end."""
    for_the_sender(monkeypatch)
    if talk.kind == "agent":
        request.getfixturevalue("team").says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    else:
        request.getfixturevalue("run").plan = [SEND]


@pytest.fixture
def asks_reviewer(talk, request):
    if talk.kind == "agent":
        request.getfixturevalue("team").says(asks(call("send_mail", "c1", to="a@example.com")), "All sent.")
    else:
        request.getfixturevalue("run").plan = [SEND]


def prepares(talk, monkeypatch) -> Gate:
    """Where the job waits just before its graph can begin."""
    if talk.kind == "agent":
        return slow(monkeypatch, agent_tester, "_retrieve_soul_context_safe")
    return slow(monkeypatch, workflow_executor, "retrieve_soul_context")


def busy_in_its_step(talk, request) -> Gate:
    gate = Gate()
    if talk.kind == "agent":
        team = request.getfixturevalue("team")
        team.says(asks(call("create_note", "c1", text="hi")), "Done.")
        team.during["create_note"] = gate
    else:
        request.getfixturevalue("run").before["agent"] = gate
    return gate


# -- the turn and its result ---------------------------------------------------------------------------------------------------


async def test_the_question_is_there_before_the_run(talk, says_hello):
    assert await talk.send("hi", attachments=[FILE]) == 200
    assert talk.reply["status"] == "queued" and talk.reply["thread_id"] == "t-1"
    row = await talk.row()
    assert (row["id"], row["query"], row["response"], row["message_type"]) == (talk.reply["message_id"], "hi", "", "pending")
    saved = row["metadata"]
    assert saved["run_id"] == talk.run_id and datetime.fromisoformat(saved["started_at"])
    assert saved["query_attachments"][0]["original_name"] == "a.txt"
    assert saved[f"{talk.kind}_id"] == (AGENT if talk.kind == "agent" else WF)
    assert talk.db.rows("chat_conversations")[0]["thread_id"] == "t-1"


async def test_the_result_is_saved_with_nobody_connected(talk, says_hello):
    await talk.send("hi")
    assert (await talk.work())["status"] == "completed"
    row, last = await talk.row(), talk.events()[-1]
    assert last["type"] == "done" and row["message_type"] == "exchange" and row["query"] == "hi"
    assert row["response"] == last["response"] and row["workflow_name"] == "Mailer"
    assert row["metadata"]["response_attachments"] == [] and "run_summary" not in row["metadata"] and "run_summary" not in last


async def test_the_result_is_in_the_database_before_the_last_event(talk, says_hello, monkeypatch):
    real, at_the_end = talk.redis.redis.xadd, []

    async def add(key, fields):
        if json.loads(fields["data"])["type"] == "done":
            at_the_end.append(talk.db.rows("chat_messages")[0]["message_type"])
        return await real(key, fields)

    monkeypatch.setattr(talk.redis.redis, "xadd", add)
    await talk.send()
    await talk.work()
    assert at_the_end == ["exchange"]


async def test_a_reader_that_drops_and_comes_back_misses_nothing_and_gets_nothing_twice(talk, request):
    gate = busy_in_its_step(talk, request)
    await talk.send()
    task = asyncio.create_task(talk.work())
    first = []
    async for entry_id, event in subscribe_events(talk.run_id, block_ms=1000):
        first.append((entry_id, event))
        break
    await reached(gate)
    gate.go.set()
    await ended(task)
    response = await talk.client.get(f"/runs/{talk.run_id}/events", headers={"Last-Event-ID": first[-1][0]})
    rest = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert [e for _, e in first] + rest == talk.events() and rest[-1]["type"] == "done"


async def test_the_connection_is_kept_open_while_the_run_says_nothing(talk, monkeypatch):
    quick = functools.partial(subscribe_events, block_ms=1, max_idle_cycles=3)
    monkeypatch.setattr(run_event_stream, "subscribe_events", quick)
    await talk.send()
    response = await talk.client.get(f"/runs/{talk.run_id}/events")
    assert response.text == ": keepalive\n\n" * 3


async def test_the_result_outlives_the_records_in_redis(talk, says_hello):
    await talk.send()
    await talk.work()
    row = await talk.row()
    talk.redis.redis.pass_time(24 * 40)
    assert await talk.row() == row and await talk.redis.redis.xrevrange(f"run:{talk.run_id}") == []


async def test_the_chat_of_the_builder_has_no_conversation(talk, says_hello):
    assert await talk.send(conversation_id=None) == 200
    assert talk.reply["message_id"] is None
    await talk.work()
    assert talk.events()[-1]["type"] == "done" and talk.db.rows("chat_messages") == []


async def test_the_events_of_an_agent_are_those_of_its_stream(agents, team, client, fake_redis, slack, monkeypatch):
    """Of the same run: a tool and the model report side by side, so two runs may differ in their order."""
    is_user(monkeypatch)
    team.says(asks(call("create_note", "c1", text="hi")), "Done.")
    real, streamed = agent_tester.run_standalone_agent_stream, []

    async def stream(*args, **kwargs):
        async for event in real(*args, **kwargs):
            streamed.append(event)
            yield event

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", stream)
    _, events = await chat_with_agent(client, fake_redis, "/agents/a-1/chat/start", {"message": "go", "thread_id": "t-9"})
    assert events == [*streamed[:-1], {**streamed[-1], "run_summary": "1 tool · 0:00"}]
    kinds = [e["type"] for e in events]
    assert (kinds[0], kinds[-1]) == ("thread_id", "done") and {"status", "tool_call", "tool_result", "chunk"} <= set(kinds)


def test_the_line_about_a_run():
    plan = {"type": "plan_progress", "node": "A", "steps": [
        {"title": "a", "status": "done"}, {"title": "b", "status": "active"}, {"title": "c", "status": "failed"},
        {"title": "", "status": "done"}]}
    other = {**plan, "node": "B", "steps": [{"title": "d", "status": "odd"}]}
    tool = {"type": "tool_call", "name": "x"}
    assert chat_turns.run_summary([plan, other, tool], 65.9) == "2 of 4 steps · 1 failed · 1 tool · 1:05"
    assert chat_turns.run_summary([plan, {**plan, "steps": []}, tool, tool], 5) == "2 tools · 0:05"
    assert chat_turns.run_summary([{**plan, "steps": "odd"}], 5) is None
    assert chat_turns.run_summary([{**plan, "steps": plan["steps"][:1]}], 600) == "1 step · 10:00"


async def test_partial_results_are_kept_with_the_answer_that_speaks_of_them(talk):
    await talk.send()
    above = f"The limit. {PARTIAL_RESULTS}"
    for event in ({"type": "chunk", "node": "A", "content": "One"}, {"type": "chunk", "node": "__system__", "content": above}):
        await publish_event(talk.run_id, event)
    await publish_event(talk.run_id, {"type": "done", "response": above, "attachments": [{"file": "x"}], "partial_results": True})
    row = await talk.row()
    assert row["response"] == f"One\n\n{above}" and row["metadata"]["response_attachments"] == [{"file": "x"}]


# -- whose conversation it is ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("named", ["conversation", "message", "message of another conversation"])
async def test_nothing_starts_in_the_conversation_of_somebody_else(talk, named):
    theirs = {"id": str(uuid.uuid4()), "chat_id": OTHERS, "query": "q", "response": "r", "order_number": 1, "message_type": "exchange"}
    talk.db.seed("chat_messages", theirs)
    sent = {"conversation": {"conversation_id": OTHERS}, "message": {"conversation_id": OTHERS, "message_id": theirs["id"]},
            "message of another conversation": {"message_id": theirs["id"]}}[named]
    assert await talk.send(**sent) == 404
    assert talk.reply == {"detail": "Conversation not found", "code": "conversation_not_found", "refused": True}
    [row] = talk.db.rows("chat_messages")
    assert {k: row[k] for k in theirs} == theirs and talk.redis.jobs == []


async def test_a_row_that_only_names_a_run_of_somebody_else_shows_nothing_of_it(talk, says_hello):
    """A client may write any metadata in its own conversation."""
    await talk.send()
    await talk.work()
    secret = talk.run_id
    body = {"query": "q", "response": "", "message_type": "pending", "metadata": {"run_id": secret}}
    talk.db.seed("chat_conversations", {"id": (mine := str(uuid.uuid4())), "user_id": USER, "title": "z", "mode": "manual"})
    talk.db.seed("chat_messages", {"chat_id": mine, "order_number": 1, **body})
    [row] = (await talk.client.get(f"/chat/conversations/{mine}/messages")).json()["messages"]
    assert row["message_type"] == "error" and row["metadata"]["error"] == chat_turns.UNKNOWN_END


# -- refusals ----------------------------------------------------------------------------------------------------------------------


async def test_a_full_queue_leaves_nothing_behind(talk, monkeypatch):
    async def full():
        return True

    monkeypatch.setattr(backpressure, "is_overloaded", full)
    assert await talk.send() == 503
    assert await talk.shown() == [] and talk.db.rows("chat_conversations")[0].get("thread_id") is None


async def test_a_job_that_the_queue_took_after_it_was_given_up_does_nothing(talk, says_hello, monkeypatch):
    real, sent = talk.redis.arq_pool.enqueue_job, []

    async def late(*args, **kwargs):
        sent.append((args, kwargs))
        raise ConnectionError("gone")

    monkeypatch.setattr(talk.redis.arq_pool, "enqueue_job", late)
    assert await talk.send() == 503 and talk.reply["refused"] and await talk.shown() == []
    [(args, kwargs)] = sent
    await real(*args, **kwargs)
    assert (await talk.work())["status"] == "terminated" and await talk.shown() == []


async def test_an_answer_that_is_refused_leaves_the_question_as_it_was(talk, asks_first, monkeypatch):
    await talk.send()
    await talk.work()
    before = await talk.row()
    assert await talk.answer(interrupt_id="another") == 409 and talk.reply["code"] == "question_not_shown"
    assert await talk.row() == before


async def test_a_second_message_for_the_same_row_waits_for_the_first(talk, says_hello):
    await talk.send()
    first = await talk.row()
    talk.thread = "t-2"
    assert await talk.send(message_id=first["id"]) == 409 and talk.reply["code"] == "thread_busy"
    assert await talk.row() == first and len(talk.redis.jobs) == 1


@pytest.mark.parametrize("code,outcome", [
    ("thread_busy", "withdrawn"), ("no_question_waiting", "withdrawn"), ("agent_not_allowed", "withdrawn"), (None, "error"),
])
async def test_what_the_worker_refuses_took_nothing(talk, code, outcome):
    await talk.send()
    await publish_event(talk.run_id, {"type": "error", "message": "No.", **({"code": code, "refused": True} if code else {})})
    row = await talk.row()
    assert row["message_type"] == outcome and row["metadata"]["error"] == "No." and row["query"] == "go"
    assert row["response"] == ("" if outcome == "withdrawn" else "Error: No.")


async def test_an_answer_that_the_worker_refuses_leaves_the_question(talk, asks_first):
    await talk.send()
    await talk.work()
    asked = await talk.row()
    for code, message in (("thread_busy", "Busy."), ("no_question_waiting", "Too late.")):
        await talk.answer()
        await publish_event(talk.run_id, {"type": "error", "message": message, "code": code, "refused": True})
        first, *answers = await talk.shown()
        assert answers[-1]["message_type"] == "withdrawn" and first["response"] == asked["response"]
        assert first["message_type"] == "clarifier"
        assert first["metadata"].get("closed_reason") == (message if code == "no_question_waiting" else None)


async def test_an_answer_to_an_older_question_closes_none(talk, asks_first):
    """The question that is open now is in the row of the run that asked it, and in the event."""
    await talk.send()
    await talk.work()
    asked = await talk.row()
    await talk.answer()
    newer = {"type": "interrupt", "interrupt_id": "new", "interrupt_prompt": "And this?", "thread_id": "t-1"}
    last = {"type": "error", "message": "Read it.", "code": "question_not_shown", "refused": True, "question": newer}
    await publish_event(talk.run_id, last)
    first, answer = await talk.shown()
    assert first == asked and answer["message_type"] == "withdrawn" and talk.events()[-1] == last


# -- questions ---------------------------------------------------------------------------------------------------------------------


async def test_an_answer_is_a_message_of_its_own(talk, asks_first):
    await talk.send()
    await talk.work()
    asked, event = await talk.row(), talk.events()[-1]
    assert asked["message_type"] == "clarifier" and asked["response"] == event["interrupt_prompt"]
    for key in ("interrupt_id", "interrupt_type", "notification_channel", "thread_id"):
        assert asked["metadata"][key] == event[key]
    assert asked["metadata"][f"{talk.kind}_id"] and "tool_args" not in asked["metadata"]
    assert await talk.answer() == 200 and talk.reply["message_id"] != asked["id"]
    assert (await talk.row())["message_type"] == "pending"
    assert (await talk.work())["status"] == "completed"
    first, second = await talk.shown()
    assert first == asked and (second["message_type"], second["query"]) == ("exchange", "approved")
    assert second["response"] == talk.events()[-1]["response"]


async def test_what_follows_the_answer_of_a_reviewer_is_the_same_row(talk, asks_reviewer, rows, answer):
    await talk.send()
    await talk.work()
    asked = await talk.row()
    run_id = rows()[0]["id"].replace("-", "")
    assert asked["message_type"] == "clarifier" and asked["metadata"]["resume_run_id"] == run_id
    result, _ = await answer()
    row = await talk.row()
    assert result["status"] == "completed" and (row["id"], row["message_type"]) == (asked["id"], "exchange")
    assert row["response"] == talk.events(run_id)[-1]["response"]


async def test_a_reviewer_who_is_asked_again_still_reaches_the_row(talk, asks_reviewer, rows, answer, monkeypatch):
    await talk.send()
    await talk.work()
    owner, name = (agent_tester, "create_agent_node") if talk.kind == "agent" else (workflow_executor, "_get_or_compile")
    with monkeypatch.context() as patch:
        async def broken(*_):
            raise ValueError("unreadable")

        patch.setattr(owner, name, broken)
        await answer()
    row, [again] = await talk.row(), rows("pending")
    assert (row["message_type"], row["metadata"]["resume_run_id"]) == ("clarifier", again["id"].replace("-", ""))
    await answer()
    assert (await talk.row())["message_type"] == "exchange"


# -- stop ----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("by", ["run", "thread"])
async def test_stop_while_it_is_queued(talk, by):
    await talk.send()
    path = f"/runs/{talk.run_id}/terminate" if by == "run" else "/threads/t-1/terminate"
    assert (await talk.client.post(path)).json()["terminated"]
    assert (await talk.work())["status"] == "terminated"
    row = await talk.row()
    assert (row["message_type"], row["response"]) == ("terminated", chat_turns.STOPPED)
    assert [e["type"] for e in talk.events()] == ["terminated"]


@pytest.mark.parametrize("by", ["run", "thread"])
@pytest.mark.parametrize("when", ["reads", "prepares", "works"])
async def test_stop_while_it(talk, request, monkeypatch, when, by):
    from app.features.channels import file_processor

    more = {}
    if when == "reads":
        gate = Gate()

        async def read(*args, **kwargs):
            yield {"type": "doc_progress", "index": 0, "filename": "a.txt"}
            await gate()

        monkeypatch.setattr(file_processor, "read_files", read)
        monkeypatch.setattr(file_processor, "read_new_files", read)
        more = {"attachments": [FILE]}
    else:
        gate = prepares(talk, monkeypatch) if when == "prepares" else busy_in_its_step(talk, request)
    await talk.send(**more)
    task = asyncio.create_task(talk.work())
    await reached(gate)
    path = f"/runs/{talk.run_id}/terminate" if by == "run" else "/threads/t-1/terminate"
    assert (await talk.client.post(path)).json()["terminated"]
    assert (await ended(task))["status"] == "terminated"
    assert [e["type"] for e in talk.events()].count("terminated") == 1 and talk.events()[-1]["type"] == "terminated"
    assert (await talk.row())["message_type"] == "terminated"


async def test_a_question_that_is_stopped_is_over_in_its_row(talk, asks_reviewer):
    await talk.send()
    await talk.work()
    assert (await talk.client.post(f"/runs/{talk.run_id}/terminate")).json()["terminated"]
    assert (await talk.row())["message_type"] == "terminated"


# -- a worker that shuts down -----------------------------------------------------------------------------------------------------------


async def test_cut_off_before_it_began_it_runs_again(talk, says_hello, monkeypatch):
    gate = prepares(talk, monkeypatch)
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    await shut_down(task)
    assert not {"terminated", "error"} & {e["type"] for e in talk.events()}
    assert (await talk.row())["message_type"] == "pending"
    assert (await talk.work(job_try=2))["status"] == "completed"
    assert (await talk.row())["message_type"] == "exchange"


async def test_cut_off_after_it_began_it_is_never_repeated(talk, request):
    gate = busy_in_its_step(talk, request)
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    await shut_down(task)
    assert not {"terminated", "error"} & {e["type"] for e in talk.events()}
    assert (await talk.work(job_try=2))["status"] == "restarted"
    row = await talk.row()
    assert row["message_type"] == "error" and row["metadata"]["error"] == worker.RESTARTED_MESSAGE
    if talk.kind == "agent":
        assert len(request.getfixturevalue("team").ran) == 1


@pytest.mark.parametrize("talk", ["agent"], indirect=True)  # for workflows: stop_and_shutdown
async def test_cut_off_as_an_agent_asks_the_question_is_told(talk, asks_first, monkeypatch):
    from app.features.workflow import reviewer_questions

    gate = slow(monkeypatch, reviewer_questions, "ask")
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    task.cancel()
    gate.go.set()
    with pytest.raises(asyncio.CancelledError):
        await ended(task)
    assert talk.events()[-1]["type"] == "interrupt" and (await talk.row())["message_type"] == "clarifier"
    assert (await talk.work(job_try=2))["status"] == "already_finished"


async def test_a_run_at_its_time_limit(talk, request, monkeypatch):
    gate = busy_in_its_step(talk, request)
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.2)
    await talk.send()
    assert (await talk.work())["status"] == "error" and gate.reached.is_set()
    row = await talk.row()
    assert row["message_type"] == "error" and worker.TOO_LONG_MESSAGE in row["response"]
    assert "terminated" not in [e["type"] for e in talk.events()]


# -- repaired when it is read -----------------------------------------------------------------------------------------------------------


def long_ago(talk) -> None:
    saved = talk.db.rows("chat_messages")[0]["metadata"]
    saved["started_at"] = (datetime.now(UTC) - timedelta(hours=30)).isoformat()


async def test_a_result_that_could_not_be_saved_is_saved_when_it_is_read(talk, says_hello, monkeypatch):
    await talk.send()
    with monkeypatch.context() as patch:
        async def down(*args, **kwargs):
            raise ConnectionError("down")

        patch.setattr(chat_dal, "get_message", down)
        assert (await talk.work())["status"] == "completed"
    assert talk.events()[-1]["type"] == "done" and talk.db.rows("chat_messages")[0]["message_type"] == "pending"
    talk.redis.redis.pass_time(24)  # its events are kept for longer then
    assert (await talk.row())["response"] == talk.events()[-1]["response"]
    assert talk.db.rows("chat_messages")[0]["message_type"] == "exchange"


async def test_one_failure_of_the_database_is_tried_again_at_once(talk, says_hello, monkeypatch):
    real, failed = chat_dal.get_message, []

    async def once(*args):
        if not failed:
            failed.append(1)
            raise ConnectionError("stale")
        return await real(*args)

    await talk.send()
    monkeypatch.setattr(chat_dal, "get_message", once)
    await talk.work()
    assert failed and talk.db.rows("chat_messages")[0]["message_type"] == "exchange"


@pytest.mark.parametrize("stopped", [False, True])
async def test_a_run_that_nobody_knows_any_more_is_over(talk, stopped):
    await talk.send()
    talk.redis.jobs.clear()
    if stopped:
        await request_cancellation(talk.run_id)
    assert (await talk.row())["message_type"] == "pending", "it may just be on its way to the queue"
    long_ago(talk)
    row = await talk.row()
    assert (row["message_type"], row["response"]) == (
        ("terminated", chat_turns.STOPPED) if stopped else ("error", f"Error: {chat_turns.UNKNOWN_END}"))


async def test_a_run_whose_records_are_gone_is_over(talk):
    await talk.send()
    talk.redis.jobs.clear()
    long_ago(talk)
    talk.redis.redis.pass_time(24 * 40)
    assert (await talk.row())["message_type"] == "error"


async def test_a_run_that_is_queued_or_at_work_is_not_declared_dead(talk):
    await talk.send()
    long_ago(talk)
    assert (await talk.row())["message_type"] == "pending"
    talk.redis.arq_pool.running.add(talk.redis.jobs.pop().job_id)
    assert (await talk.row())["message_type"] == "pending"


async def test_without_redis_the_conversation_is_shown_as_it_is(talk, monkeypatch):
    await talk.send()
    long_ago(talk)

    async def down(*args):
        raise ConnectionError("down")

    monkeypatch.setattr(talk.redis.redis, "get", down)
    assert (await talk.row())["message_type"] == "pending"


async def test_an_old_run_does_not_write_over_a_newer_one(talk, asks_first):
    await talk.send()
    await talk.work()
    old = talk.run_id
    await talk.answer()
    await publish_event(old, {"type": "terminated"})
    assert (await talk.row())["metadata"]["run_id"] == talk.run_id != old


async def test_the_logs_hold_no_words(talk, says_hello, caplog):
    caplog.set_level("DEBUG")
    await talk.send("purple elephant")
    await talk.work()
    await talk.shown()
    assert "purple elephant" not in caplog.text and "Hello." not in caplog.text
