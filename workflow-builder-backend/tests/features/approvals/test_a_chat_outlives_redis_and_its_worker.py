"""What a chat keeps when Redis is away as a run ends, when its worker is killed, and when two write at the same time."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.dal import chat_dal
from app.features.queue import worker
from app.features.queue.redis_pool import redis_manager
from app.features.workflow import chat_turns
from app.features.workflow.run_event_stream import (
    PLANS_TTL_SECONDS,
    RUN_TTL_SECONDS,
    begun_thread,
    events_of,
    mark_begun,
    mark_deleted,
)
from app.features.workflow.run_publisher import publish_event
from tests.features.agents.test_plans_go_on_without_a_browser import PLAN, at_work, page  # noqa: F401
from tests.features.approvals.test_routing_on_the_server import MATCH, OTHER, START, WF, liaison  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import ended, reached, shut_down
from tests.features.approvals.test_the_question_that_was_shown import USER
from tests.features.approvals.test_the_server_keeps_the_chat import (  # noqa: F401
    CONV, asks_first, asks_reviewer, busy_in_its_step, long_ago, says_hello, talk,
)

only_workflows = pytest.mark.parametrize("talk", ["workflow"], indirect=True)
DONE = {"type": "done", "response": "It is sent.", "attachments": []}


class Away:
    """A Redis that does not answer."""

    def __getattr__(self, name):
        def call(*args, **kwargs):
            raise ConnectionError("away")

        return call


# -- Redis is away ---------------------------------------------------------------------------------------------------------------


async def test_the_answer_is_kept_when_redis_is_away_as_the_run_ends(talk, request, monkeypatch):  # noqa: F811
    gate = busy_in_its_step(talk, request)
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    with monkeypatch.context() as patch:
        patch.setattr(redis_manager, "_redis", Away())
        gate.go.set()
        await ended(task)
        row = talk.db.rows("chat_messages")[0]
        assert row["message_type"] == "exchange" and row["response"]
    assert (await talk.row())["response"] == row["response"] and chat_turns._at_work == {}


async def test_the_question_for_a_reviewer_is_kept_too(talk, asks_reviewer, monkeypatch, answer):  # noqa: F811
    real = chat_turns.save_result

    async def away(run_id, last):
        with monkeypatch.context() as patch:
            patch.setattr(redis_manager, "_redis", Away())
            return await real(run_id, last)

    with monkeypatch.context() as patch:
        patch.setattr(chat_turns, "save_result", away)
        await talk.send()
        await talk.work()
    assert talk.db.rows("chat_messages")[0]["message_type"] == "clarifier"
    await answer()
    assert (await talk.row())["message_type"] == "exchange"


async def test_a_run_is_forgotten_when_it_fails_or_is_cut_off_too(talk, request):  # noqa: F811
    gate = busy_in_its_step(talk, request)
    await talk.send()
    task = asyncio.create_task(talk.work())
    await reached(gate)
    assert list(chat_turns._at_work) == [talk.run_id]
    await shut_down(task)
    assert chat_turns._at_work == {}


async def test_the_records_of_a_run_do_not_stay_for_ever(talk):  # noqa: F811
    redis = talk.redis.redis
    await talk.send()
    await publish_event(talk.run_id, {"type": "chunk", "content": "x"})
    key = f"run:{talk.run_id}"
    assert await redis.ttl(key) == pytest.approx(PLANS_TTL_SECONDS, abs=5)
    assert await redis.ttl(f"user_chats:{USER}") == pytest.approx(PLANS_TTL_SECONDS, abs=5)
    await publish_event(talk.run_id, DONE)
    assert await redis.ttl(key) == pytest.approx(RUN_TTL_SECONDS, abs=5)
    await publish_event(talk.run_id, {"type": "chunk", "content": "late"})
    assert await redis.ttl(key) == pytest.approx(RUN_TTL_SECONDS, abs=5), "what has ended is not kept for longer"


# -- the worker was killed -------------------------------------------------------------------------------------------------------


async def killed_and_started_again(redis) -> None:
    await worker._free_jobs_of_a_killed_worker(redis.arq_pool)
    assert redis.arq_pool.running == set()


@only_workflows
@pytest.mark.parametrize("ends", [False, True])
async def test_a_search_goes_on_or_ends(talk, liaison, ends):  # noqa: F811
    await talk.post(START, message="pay it")
    talk.redis.arq_pool.running.add(talk.run_id)
    long_ago(talk)
    await killed_and_started_again(talk.redis)
    await talk.work(job_try=worker.RUN_TRIES + 1 if ends else 2)
    row = await talk.row()
    assert row["message_type"] == ("error" if ends else "route_proposal") and len(liaison.asked) == (0 if ends else 1)


async def test_a_run_that_held_its_thread_but_had_not_begun_runs_again(talk, says_hello):  # noqa: F811
    await talk.send()
    await talk.redis.redis.set("thread_run:t-1", f"{talk.run_id}:token", ex=60)
    await talk.redis.redis.set("thread_run:t-2", ":token", ex=60)  # the server only looks at it
    await killed_and_started_again(talk.redis)
    assert (await talk.work(job_try=2))["status"] == "completed"
    assert (await talk.row())["message_type"] == "exchange" and "thread_run:t-2" in talk.redis.redis.store


async def test_a_planning_that_had_begun_says_so_and_is_not_repeated(page):  # noqa: F811
    page.answers = [None]
    run_id = await page.ask()
    job = page.redis.jobs[0]
    await publish_event(run_id, {"type": "status", "message": "thinks"})
    page.redis.arq_pool.running.add(job.job_id)
    page.age()
    assert (await page.open())["running_run_id"] == run_id
    await killed_and_started_again(page.redis)
    await page.work(job_try=2)
    assert (await page.open())["running_run_id"] is None and page.asked == [] and page.events(run_id)[-1] == "error"


@pytest.mark.parametrize("had_begun", [True, False])
async def test_a_plan_that_had_begun_is_not_carried_out_again(page, had_begun):  # noqa: F811
    await page.ask()
    await page.work()
    run_id = await page.approve()
    page.redis.arq_pool.running.add(page.redis.jobs[0].job_id)
    if had_begun:
        await mark_begun(run_id, f"deep-agent:{page.redis.jobs[0].args[2]}")
    await killed_and_started_again(page.redis)
    result = await page.work(job_try=2)
    assert result["status"] == ("restarted" if had_begun else "completed")
    assert page.events(run_id)[-1] == ("error" if had_begun else "done") and (await page.open())["running_run_id"] is None


# -- a retry of a search ----------------------------------------------------------------------------------------------------------


@only_workflows
@pytest.mark.parametrize("position", [None, "pos-1"])
async def test_a_retry_runs_only_what_the_person_may_run_at_once(talk, liaison, position):  # noqa: F811
    """The id in the row may be one that the server did not choose."""
    await talk.post(START, message="pay it", job_position_id=position)
    talk.redis.jobs[-1].kwargs["route"]["runnable_ids"] = [WF]
    talk.db.rows("chat_messages")[0]["metadata"]["workflow_id"] = "wf-2" if position else WF
    await talk.work(job_try=2)
    assert len(liaison.asked) == 1 and (await talk.row())["message_type"] == ("exchange" if position else "route_proposal")


@only_workflows
async def test_a_retry_of_a_run_that_had_begun_looks_for_nothing(talk, liaison):  # noqa: F811
    await talk.post(START, message="pay it", job_position_id="pos-1")
    talk.redis.jobs[-1].kwargs["route"]["runnable_ids"] = [WF]
    talk.db.rows("chat_messages")[0]["metadata"]["workflow_id"] = "wf-2"
    await mark_begun(talk.run_id, "t-1")
    assert (await talk.work(job_try=2))["status"] == "restarted" and liaison.asked == []
    assert (await talk.row())["metadata"]["error"] == worker.RESTARTED_MESSAGE


# -- two at the same time ----------------------------------------------------------------------------------------------------------


def message(talk) -> str:  # noqa: F811
    return f"/chat/conversations/{CONV}/messages/{talk.db.rows('chat_messages')[0]['id']}"


@pytest.mark.parametrize("body", [{"message_type": "dismissed"}, {"metadata": {"workflow_id": "x"}}, {"response": "r"}])
async def test_a_client_changes_nothing_while_a_run_is_at_work(talk, body):  # noqa: F811
    await talk.send()
    before = await talk.row()
    response = await talk.client.patch(message(talk), json=body)
    assert response.status_code == 409 and response.json()["code"] == "thread_busy"
    assert await talk.row() == before


def in_between(monkeypatch, write) -> None:
    """Another process writes to the row just before this one does."""
    real, done = chat_dal.update_message, []

    async def update(*args, **kwargs):
        if not done:
            done.append(1)
            write()
        return await real(*args, **kwargs)

    monkeypatch.setattr(chat_dal, "update_message", update)


@only_workflows
async def test_a_change_of_a_client_loses_against_a_run_that_begins(talk, liaison, monkeypatch):  # noqa: F811
    await talk.post(START, message="pay it")
    await talk.work()
    [row] = talk.db.rows("chat_messages")
    in_between(monkeypatch, lambda: row.update(message_type="pending", metadata={**row["metadata"], "run_id": "other"}))
    assert (await talk.client.patch(message(talk), json={"message_type": "dismissed"})).status_code == 409
    assert (row["message_type"], row["metadata"]["run_id"]) == ("pending", "other")


@only_workflows
@pytest.mark.parametrize("so_far", ["at work", "over", "failed"])
async def test_two_pages_that_confirm_one_proposal_start_one_run(talk, liaison, monkeypatch, so_far):  # noqa: F811
    await talk.post(START, message="pay it")
    await talk.work()
    [row] = talk.db.rows("chat_messages")
    kind = {"at work": "pending", "over": "exchange", "failed": "route_proposal"}[so_far]
    in_between(monkeypatch, lambda: row.update(message_type=kind, metadata={**row["metadata"], "run_id": "other"}))
    assert await talk.send("pay it", message_id=row["id"]) == 409
    assert (talk.reply["code"], talk.reply["refused"]) == ("thread_busy", True) and talk.redis.jobs == []
    assert (row["message_type"], row["metadata"]["run_id"]) == (kind, "other")


@only_workflows
@pytest.mark.parametrize("kind", ["error", "terminated", "dismissed", "withdrawn", "exchange", "clarifier", "no_match", "pending"])
async def test_only_an_open_proposal_can_be_confirmed(talk, liaison, kind):  # noqa: F811
    """Another page has started it, and its run is over. This one still shows the proposal."""
    await talk.post(START, message="pay it")
    await talk.work()
    [row] = talk.db.rows("chat_messages")
    row.update(message_type=kind, metadata={key: value for key, value in row["metadata"].items() if key != "run_id"})
    before = dict(row)
    for path, more in (("/runs/start", {"workflow_id": WF}), (START, {})):
        assert await talk.post(path, message="pay it", message_id=row["id"], **more) == 409
        assert (talk.reply["code"], talk.reply["refused"]) == ("message_has_answer", True)
    assert talk.redis.jobs == [] and row == before


# -- rows of an older app ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("minutes,metadata,kind", [
    (60, {"query_attachments": []}, "error"), (60, None, "error"), (1, None, "pending"), (60, {"plan_id": "p"}, "pending"),
])
async def test_a_turn_that_no_run_is_known_for_ends(talk, minutes, metadata, kind):  # noqa: F811
    then = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    talk.db.seed("chat_messages", {
        "id": str(uuid.uuid4()), "chat_id": CONV, "query": "q", "response": "", "order_number": 1, "message_type": "pending",
        "metadata": metadata, "created_at": then,
    })
    assert (await talk.client.get("/chat/conversations")).json()[0]["running_run_id"] is None
    row = await talk.row()
    assert row["message_type"] == kind and row["query"] == "q"
    if kind == "error":
        assert row["metadata"] == {**(metadata or {}), "error": chat_turns.UNKNOWN_END}
        assert row["response"] == f"Error: {chat_turns.UNKNOWN_END}"


# -- the conversation was deleted as its job was queued -------------------------------------------------------------------------------


async def begins_nothing(talk) -> None:  # noqa: F811
    """The deletion came too early to find the run, and so did not stop it."""
    await mark_deleted(talk.reply["thread_id"])
    assert (await talk.work())["status"] == "terminated"
    assert await begun_thread(talk.run_id) is None
    assert (await events_of(talk.run_id))[-1]["type"] == "terminated"


async def test_a_message_of_a_deleted_conversation_begins_nothing(talk, says_hello):  # noqa: F811
    await talk.send()
    await begins_nothing(talk)


async def test_an_answer_in_a_deleted_conversation_begins_nothing(talk, asks_first):  # noqa: F811
    await talk.send()
    await talk.work()
    await talk.answer()
    await begins_nothing(talk)


@only_workflows
async def test_nothing_is_looked_for_in_a_deleted_conversation(talk, liaison):  # noqa: F811
    await talk.post(START, message="pay it")
    await begins_nothing(talk)
    assert liaison.asked == []


@only_workflows
@pytest.mark.parametrize("writes", ["just before", "just after"])
async def test_a_conversation_that_is_deleted_as_it_gets_its_thread(talk, liaison, monkeypatch, writes):  # noqa: F811
    """The deletion has read a conversation without a thread."""
    real = chat_dal.update_conversation

    async def update(*args):
        monkeypatch.setattr(chat_dal, "update_conversation", real)
        saved = await real(*args) if writes == "just before" else None
        with monkeypatch.context() as patch:
            patch.setattr(chat_dal, "get_conversation", as_it_was)
            assert (await talk.client.delete(f"/chat/conversations/{CONV}")).status_code == 204
        return saved or await real(*args)

    was = await chat_dal.get_conversation(CONV, USER)

    async def as_it_was(*_):
        return {**was, "thread_id": None}

    monkeypatch.setattr(chat_dal, "update_conversation", update)
    status = await talk.post(START, message="pay it")
    if writes == "just after":
        assert status == 404 and talk.redis.jobs == []
    else:
        assert (await talk.work())["status"] == "terminated" and liaison.asked == []


async def test_an_approved_action_goes_on_in_a_deleted_conversation(talk, asks_reviewer, answer):  # noqa: F811
    """What a reviewer may still answer stays: see ``deleted_conversations``."""
    await talk.send()
    await talk.work()
    await mark_deleted("t-1")
    assert (await answer())[0]["status"] == "completed"
