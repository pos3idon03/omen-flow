"""A request whose reply was lost is withdrawn. When nothing had begun, all is as before it, so it can be sent again."""

import asyncio
import json
import time
import uuid

import pytest

from app.dal import chat_dal
from app.features.agents import deep_agent_orchestrator, waiting_steps
from app.features.queue import worker
from app.features.workflow import run_event_stream, run_requests, thread_lock
from tests.features.agents.plan_story import ends
from tests.features.agents.test_one_answer_to_a_paused_plan import FIRST, plans, refused  # noqa: F401
from tests.features.agents.test_plans_are_as_safe_as_chats import CHAT
from tests.features.agents.test_plans_go_on_without_a_browser import CONV, at_work, page, planned  # noqa: F401
from tests.features.agents.test_the_agent_planner_goes_on_without_a_browser import panel  # noqa: F401

PRESS = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def the_server_dies(monkeypatch):
    """Between queueing a run and keeping what it answered."""
    async def died(*args):
        return None

    monkeypatch.setattr(run_requests, "started", died)
    monkeypatch.setattr(run_requests, "WAIT_SECONDS", 0.01)


async def withdraw(client) -> str | None:
    response = await client.post(f"/runs/requests/{PRESS}/withdraw")
    assert response.status_code == 200
    return response.json()["run_id"]


def rows(page) -> list[dict]:  # noqa: F811
    return [dict(row) for row in page.db.rows("deep_agent_messages")]


def opens_slowly(monkeypatch):
    """A job that is past its look at the flag and has not begun its first step."""
    reached, go, real = asyncio.Event(), asyncio.Event(), deep_agent_orchestrator._get_llm_with_fallback

    async def model():
        reached.set()
        await go.wait()
        return await real()

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", model)
    return reached, go


# -- The answer to a paused plan ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("question", ["saved", "not saved", "from before", "the oldest"])
async def test_a_withdrawn_answer_can_be_given_again(plans, question):  # noqa: F811
    asker = await plans.ask_at_step_2(FIRST)
    if question == "not saved":
        plans.forget_question()
    if question in ("from before", "the oldest"):
        for row in plans.page.db.rows("deep_agent_messages"):
            if (row["metadata"] or {}).get("step") == 2:
                del row["metadata"]["run_id"]
    if question == "the oldest":
        plans.kept.clear()
    before, kept = rows(plans.page), dict(plans.kept)
    lost = await plans.answer(FIRST, request_id=PRESS)
    await waiting_steps.take_pause(lost, FIRST, CONV, 2)  # the worker came that far
    assert await withdraw(plans.page.client) is None
    assert rows(plans.page) == before and plans.kept == kept
    assert (await plans.page.open())["running_run_id"] is None

    plans.script[:] = [ends("Sent.")]
    again = await plans.answer(FIRST, asked_by=asker)
    assert (await plans.page.work())["status"] == "terminated"  # the first one's job, which says nothing
    assert (await plans.page.work())["status"] == "completed" and len(plans.sent) == 1
    shown = await plans.page.open()
    assert shown["status"] == "completed"
    assert [m["metadata"]["run_id"] for m in shown["messages"] if m["message_type"] == "execution_done"] == [again]


async def test_an_answer_whose_job_prepares_itself_can_be_given_again(plans, monkeypatch):  # noqa: F811
    await plans.ask_at_step_2(FIRST)
    before = rows(plans.page)
    with monkeypatch.context() as patch:
        reached, go = opens_slowly(patch)
        await plans.answer(FIRST, request_id=PRESS)
        task = asyncio.create_task(plans.page.work())
        await asyncio.wait_for(reached.wait(), 5)
        assert await withdraw(plans.page.client) is None
        go.set()
        assert (await asyncio.wait_for(task, 5))["status"] == "terminated"
    assert rows(plans.page) == before and plans.sent == []
    assert (await plans.page.open())["status"] != "failed"
    plans.script[:] = [ends("Sent.")]
    await plans.answer(FIRST)
    assert (await plans.page.work())["status"] == "completed"


async def test_an_answer_that_has_begun_is_not_open_again(plans):  # noqa: F811
    await plans.ask_at_step_2(FIRST)
    plans.script[:] = [ends("Sent.")]
    run_id = await plans.answer(FIRST, request_id=PRESS)
    await run_event_stream.mark_begun(run_id, waiting_steps.plan_thread(CONV))
    before = rows(plans.page)
    assert await withdraw(plans.page.client) == run_id and rows(plans.page) == before
    assert refused(await plans.answer(FIRST, 409))


async def test_one_that_is_stopped_is_not_open_again(plans):  # noqa: F811
    """A person who stops a plan wants the whole plan to end."""
    await plans.ask_at_step_2(FIRST)
    run_id = await plans.answer(FIRST)
    await plans.page.stop(run_id)
    assert (await plans.answer(FIRST, 409))["refused"]


async def test_a_withdrawn_approval_can_be_given_again(page):  # noqa: F811
    await planned(page)
    before = rows(page)
    await page.approve(request_id=PRESS)
    assert await withdraw(page.client) is None and rows(page) == before
    run_id = await page.approve()
    assert [(await page.work())["status"] for _ in range(2)] == ["terminated", "completed"]
    assert page.events(run_id)[-1] == "done"


async def test_what_could_not_be_undone_at_once_is_tried_again(page, monkeypatch):  # noqa: F811
    await planned(page)
    before = rows(page)
    await page.approve(request_id=PRESS)
    from app.dal import deep_agent_conversation_dal as dal

    real, left = dal.delete_message, [1]

    async def delete(*args):
        if left:
            left.pop()
            raise ConnectionError("idle")
        return await real(*args)

    monkeypatch.setattr(dal, "delete_message", delete)
    assert await withdraw(page.client) is None and rows(page) == before


# -- A planning -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("works", [True, False])
async def test_a_withdrawn_planning_leaves_no_message(page, works):  # noqa: F811
    page.db.seed("chat_conversations", {"id": CHAT, "user_id": "ann", "title": "t"})
    page.answers = [None]
    await page.ask("Earlier", request_id=str(uuid.uuid4()))
    page.redis.jobs.clear()
    page.age()
    await page.open()
    before = rows(page)
    run_id = await page.ask(chat_conversation_id=CHAT, request_id=PRESS)
    assert len(await chat_dal.list_messages(CHAT)) == 1
    task = await at_work(page) if works else None
    assert await withdraw(page.client) is None
    await asyncio.wait_for(task or page.work(), 5)
    assert rows(page) == before and await chat_dal.list_messages(CHAT) == [] and len(page.asked) == works
    assert page.events(run_id)[-1] == "terminated" and page.events(run_id).count("terminated") == 1


async def test_a_planning_that_has_made_its_plan_keeps_it(page):  # noqa: F811
    run_id = await page.ask(request_id=PRESS)
    await page.work()
    before = rows(page)
    assert await withdraw(page.client) == run_id and rows(page) == before


async def test_a_withdrawn_request_to_the_agent_planner_leaves_no_message(panel):  # noqa: F811
    conversation_id = (await panel.start())["conversation_id"]
    await panel.work()
    before = [dict(row) for row in panel.db.rows("agent_planner_messages")]
    for more in ({"selected_tool_names": ["Gmail"]}, {}):
        press = str(uuid.uuid4())
        await panel.start(conversation_id=conversation_id, request_id=press, **more)
        assert (await panel.client.post(f"/runs/requests/{press}/withdraw")).json()["run_id"] is None
        assert panel.db.rows("agent_planner_messages") == before
        await panel.work()
        assert panel.db.rows("agent_planner_messages") == before
    assert (await panel.open(conversation_id))["tool_selection"]


@pytest.mark.parametrize("approved", [False, True])
async def test_a_plan_is_kept_when_its_events_are_long_gone(plans, monkeypatch, approved):  # noqa: F811
    """A browser that slept for hours withdraws the request that it got no answer to."""
    page = plans.page
    page.answers = [json.dumps({"type": "plan", **FIRST})]
    run_id = await page.ask(request_id=PRESS)
    await page.work()
    if approved:
        plans.script[:] = [ends("Looked."), ends("Sent.")]
        await page.approve(FIRST)
        await page.work()
    before = rows(page)
    del page.redis.redis.streams[f"run:{run_id}"]
    response = (await page.client.post(f"/runs/requests/{PRESS}/withdraw")).json()
    assert (response["run_id"], response["conversation_id"]) == (run_id, CONV) and rows(page) == before


async def test_what_the_agent_planner_made_is_kept_when_its_events_are_long_gone(panel):  # noqa: F811
    started = await panel.start(request_id=PRESS)
    await panel.work()
    before = [dict(row) for row in panel.db.rows("agent_planner_messages")]
    del panel.redis.redis.streams[f"run:{started['run_id']}"]
    assert await withdraw(panel.client) == started["run_id"]
    assert panel.db.rows("agent_planner_messages") == before


async def test_a_request_is_not_withdrawn_before_all_is_undone(page, monkeypatch):  # noqa: F811
    """The browser asks again until it is. Told too early, it would send an approval that is refused for ever."""
    from app.dal import deep_agent_conversation_dal as dal

    await planned(page)
    before = rows(page)
    await page.approve(request_id=PRESS)

    async def away(*args):
        raise ConnectionError("away")

    with monkeypatch.context() as patch:
        patch.setattr(dal, "delete_message", away)
        with pytest.raises(ConnectionError):
            await run_requests.withdraw("ann", PRESS)
    assert await withdraw(page.client) is None and rows(page) == before
    await page.approve()
    assert [(await page.work())["status"] for _ in range(2)] == ["terminated", "completed"]


# -- How long it is remembered ----------------------------------------------------------------------------------------------------


async def test_a_withdrawn_id_is_kept_for_a_day_and_a_started_one_for_its_run(page):  # noqa: F811
    expiry = page.redis.redis.expiry

    def days(key: str) -> float:
        return (expiry[key] - time.time()) / 86400

    await withdraw(page.client)
    assert 0.9 < days(f"run_request:ann:{PRESS}") <= 1
    other = str(uuid.uuid4())
    await run_requests.claim("ann", other, "r-1")
    assert days(f"run_request:ann:{other}") > 29
    await run_requests.withdraw("ann", other)
    assert days(f"run_request:ann:{other}") <= 1


# -- One plan, two workers ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["plan", "answer"])
async def test_two_tries_at_the_same_time_run_each_step_once(plans, what):  # noqa: F811
    if what == "answer":
        await plans.ask_at_step_2(FIRST)
        run_id = await plans.answer(FIRST)
        plans.script[:] = [ends("Sent."), ends("Twice.")]
    else:
        plans.page.answers = [json.dumps({"type": "plan", **FIRST})]
        await planned(plans.page)
        run_id = await plans.page.approve(FIRST)
        plans.script[:] = [ends("Looked."), ends("Sent."), ends("Twice."), ends("Twice.")]
    [job] = plans.page.redis.jobs
    work = getattr(worker, job.name)
    done = await asyncio.gather(*(work({"job_try": number}, *job.args, **job.kwargs) for number in (1, 2)))
    assert sorted(result["status"] for result in done) == ["already_running", "completed"]
    assert len(plans.sent) == (1 if what == "answer" else 2)
    assert plans.page.events(run_id).count("done") == 1 and "error" not in plans.page.events(run_id)
    ended = [row for row in rows(plans.page) if row["message_type"] == "execution_done"]
    assert len(ended) == 1 and not ended[0]["metadata"].get("error")


async def test_a_try_in_another_process_is_at_work(plans):  # noqa: F811
    """Its lock is all that says so, as the job of the second try is over."""
    plans.page.answers = [json.dumps({"type": "plan", **FIRST})]
    await planned(plans.page)
    run_id = await plans.page.approve(FIRST)
    lock = f"thread_run:plan-run-{run_id}"
    await plans.page.redis.redis.set(lock, f"{run_id}:token", ex=60)
    [job] = plans.page.redis.jobs
    assert (await plans.page.work(job_try=2))["status"] == "already_running" and plans.sent == []
    plans.page.age()
    shown = await plans.page.open()
    assert shown["running_run_id"] == run_id and shown["messages"][-1]["message_type"] != "execution_done"
    await thread_lock.free_those_of_runs()  # as a worker does that starts after a kill
    plans.script[:] = [ends("Looked."), ends("Sent.")]
    assert (await worker.run_deep_agent_execute({"job_try": 3}, *job.args, **job.kwargs))["status"] == "completed"


async def test_a_try_that_comes_just_after_the_other_has_ended_does_nothing(plans):  # noqa: F811
    """It had looked for the mark before there was one."""
    plans.page.answers = [json.dumps({"type": "plan", **FIRST})]
    await planned(plans.page)
    run_id = await plans.page.approve(FIRST)
    plans.script[:] = [ends("Looked."), ends("Sent.")]
    assert (await plans.page.work())["status"] == "completed"
    late = await deep_agent_orchestrator.execute_plan_to_stream(run_id, FIRST, CONV, "ann")
    assert late["status"] == "already_running" and len(plans.sent) == 2


# -- What a client may write --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("more", [
    {"metadata": {"step": 2}}, {"metadata": {"run_id": "r"}}, {"metadata": {"taken_by": None}}, {"metadata": {"taken_at": "x"}},
    {"metadata": {"saves_approval": True}}, {"metadata": {"for_run": "r"}}, {"metadata": {"type": "plan_approved"}},
    {"metadata": {"type": "run_id"}}, {"message_type": "plan"},
])
async def test_a_client_cannot_write_what_an_answer_or_an_approval_trusts(page, more):  # noqa: F811
    body = {"role": "assistant", "content": "{}", "message_type": "message", **more}
    assert (await page.client.post(f"/deep-agent/conversations/{CONV}/messages", json=body)).status_code == 422
    assert rows(page) == []
