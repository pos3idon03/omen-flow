"""What holds for a run of a chat holds for a plan: rights, deletion, withdrawal, its row in the chat and its end."""

import asyncio
import uuid

import httpx
import pytest

from app.dal import chat_dal
from app.dal import deep_agent_conversation_dal as dal
from app.features.agents import planning_runs, waiting_steps
from app.features.queue import worker
from app.features.workflow import agent_tester, run_event_stream, run_requests
from app.features.workflow.chat_turns import UNKNOWN_END
from tests.features.agents.test_plans_go_on_without_a_browser import (  # noqa: F401
    CONV, STEP, at_work, page, planned, queue_loses,
)

CHAT = "00000000-0000-0000-0000-0000000000d1"
URL = f"/deep-agent/conversations/{CONV}"


@pytest.fixture
def agents(page, monkeypatch):  # noqa: F811
    """The messages that the agents of the steps were given."""
    given = []

    async def agent(**what):
        given.append(what["agent_id"])
        page.thinks.set()
        yield {"type": "chunk", "content": "Done."}
        if page.answers == ["hangs"]:
            await asyncio.Event().wait()
        yield {"type": "done", "response": "Done."}

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    return given


def ends_of(page) -> list[dict]:  # noqa: F811
    return [m for m in page.db.rows("deep_agent_messages") if m["message_type"] == "execution_done"]


# -- The rights are looked at again ---------------------------------------------------------------------------------------


@pytest.fixture
def viewer(page, as_role, monkeypatch):  # noqa: F811
    """Ann has no role that may use every agent, only a grant for this one."""
    page.db.seed("agent_access", {"id": "g-1", "user_id": "ann", "agent_id": "a-1"})
    as_role("Viewer", "ann")
    monkeypatch.delenv("AUTH_SERVICE_KEY", raising=False)
    return page


async def test_a_right_that_was_lost_in_the_queue_stops_the_plan(viewer, agents, monkeypatch):
    await planned(viewer)
    run_id = await viewer.approve()
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    viewer.db.tables["agent_access"] = []
    assert (await viewer.work())["status"] == "error" and agents == []
    told = viewer.redis.events(run_id)[-1]
    assert (told["type"], told["code"], told["refused"]) == ("error", "agent_not_allowed", True)
    [end] = ends_of(viewer)
    assert end["metadata"] == {"error": True, "run_id": run_id} and told["content"] in end["content"]
    assert viewer.db.rows("deep_agent_conversations")[0]["status"] == "failed"


async def test_a_right_that_is_still_there_changes_nothing(viewer, agents, monkeypatch):
    await planned(viewer)
    await viewer.approve()
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    assert (await viewer.work())["status"] == "completed" and agents == ["a-1"]


async def test_nothing_runs_while_the_rights_cannot_be_read(page, agents, gateway, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ENFORCE_AUTH", "false")
    await planned(page)
    run_id = await page.approve()
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    gateway.trouble = httpx.ConnectError("down")
    assert (await page.work())["status"] == "error" and agents == [] and len(ends_of(page)) == 1
    assert page.redis.events(run_id)[-1]["code"] == "rights_not_checked"


@pytest.mark.parametrize("lost,ran", [("a-1", ["a-2"]), ("a-2", [])])
async def test_after_a_reviewer_only_the_steps_that_are_left_count(viewer, agents, monkeypatch, lost, ran):
    """Days can pass until the answer. The run has done something before, so nothing is called refused."""
    monkeypatch.setenv("ENFORCE_AUTH", "true")
    viewer.db.seed("agent_access", {"id": "g-2", "user_id": "ann", "agent_id": "a-2"})
    viewer.db.tables["agent_access"] = [g for g in viewer.db.rows("agent_access") if g["agent_id"] != lost]
    plan = {"steps": [STEP, {**STEP, "step_number": 2, "agent_id": "a-2"}]}
    await worker.run_deep_agent_resume(
        {}, "r1", plan, CONV, "ann", "go", 1, "", step_response="Sent.", completed_before=0,
        rights={"user_id": "ann", "may_use_all": False},
    )
    assert agents == ran
    if not ran:
        assert "refused" not in viewer.redis.events("r1")[-1] and len(ends_of(viewer)) == 1


async def test_a_step_that_waits_for_a_reviewer_remembers_whose_rights_count(page, monkeypatch):  # noqa: F811
    kept = []

    async def agent(**what):
        kept.append(what["waits_for"])
        yield {"type": "done", "response": "Done."}

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    await planned(page)
    await page.approve()
    await page.work()
    assert kept[0]["rights"] == {"user_id": "ann", "may_use_all": True}


# -- A deleted conversation ---------------------------------------------------------------------------------------------------


async def test_a_deleted_plan_that_is_queued_does_not_run(page, agents):  # noqa: F811
    await planned(page)
    await page.approve()
    assert (await page.client.delete(URL)).status_code == 204
    assert (await page.work())["status"] == "terminated" and agents == []


async def test_a_deleted_plan_that_is_at_work_stops(page, agents):  # noqa: F811
    await planned(page)
    run_id = await page.approve()
    page.thinks.clear()
    page.answers = ["hangs"]
    task = await at_work(page)
    assert (await page.client.delete(URL)).status_code == 204
    assert (await asyncio.wait_for(task, 5))["status"] == "terminated" and page.events(run_id)[-1] == "terminated"


@pytest.mark.parametrize("begun", [True, False])
async def test_a_deleted_planning_stops(page, begun):  # noqa: F811
    page.answers = [None]
    run_id = await page.ask()
    task = await at_work(page) if begun else None
    assert (await page.client.delete(URL)).status_code == 204
    await asyncio.wait_for(task or page.work(), 5)
    assert page.events(run_id)[-1] == "terminated" and len(page.asked) == begun
    assert page.db.rows("deep_agent_conversations") == []


async def test_one_that_is_deleted_before_its_job_is_queued_does_not_run(page, agents):  # noqa: F811
    """Nobody could find the run to stop it, so it looks itself as it begins."""
    await planned(page)
    await page.approve()
    await run_event_stream.mark_deleted(waiting_steps.plan_thread(CONV))
    assert (await page.work())["status"] == "terminated" and agents == []


async def test_a_stranger_stops_nothing_by_deleting(page, agents, as_role):  # noqa: F811
    await planned(page)
    await page.approve()
    as_role("Builder", "eve")
    assert (await page.client.delete(URL)).status_code == 404
    assert (await page.work())["status"] == "completed"


# -- Withdrawing --------------------------------------------------------------------------------------------------------------


async def test_a_plan_that_is_withdrawn_as_it_begins_does_nothing(page, agents, monkeypatch):  # noqa: F811
    """The flag comes between the last look at it and the first step."""
    await planned(page)
    run_id = await page.approve()
    real = run_event_stream.mark_begun

    async def begin(*args):
        await real(*args)
        await run_event_stream.request_cancellation(run_id)

    monkeypatch.setattr(run_event_stream, "mark_begun", begin)
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 5)
    assert (await page.work())["status"] == "terminated" and agents == []


async def test_a_start_that_crashed_is_known_to_have_begun_for_as_long_as_it_is_claimed(page):  # noqa: F811
    press = str(uuid.uuid4())
    await run_requests.claim("ann", press, "r-1")
    await run_event_stream.mark_begun("r-1", waiting_steps.plan_thread(CONV))
    page.redis.redis.pass_time(24 * 20)
    assert (await run_requests.withdraw("ann", press))["run_id"] == "r-1"


# -- The reply of the queue is lost ----------------------------------------------------------------------------------------------


async def test_a_plan_has_the_job_of_its_run(page):  # noqa: F811
    await planned(page)
    run_id = await page.approve()
    assert [job.job_id for job in page.redis.jobs] == [run_id]


async def test_a_run_that_has_begun_is_not_stopped_for_a_lost_reply(page, monkeypatch):  # noqa: F811
    """Its worker was faster than the reply, and the job is gone by now."""
    await planned(page)

    async def enqueue(name, run_id, *args, **kwargs):
        await run_event_stream.mark_begun(run_id, waiting_steps.plan_thread(CONV))
        raise ConnectionError("lost")

    monkeypatch.setattr(page.redis.arq_pool, "enqueue_job", enqueue)
    run_id = await page.approve()
    assert not await run_event_stream.is_cancellation_requested(run_id)


# -- The end of a lost plan --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("failures", [1, 2])
async def test_the_end_of_a_lost_plan_is_saved_although_the_database_fails(page, monkeypatch, failures):  # noqa: F811
    await planned(page)
    await page.approve()
    page.redis.jobs.clear()
    page.age()
    real, left = dal.save_message, [1] * failures

    async def save(row):
        if row["message_type"] == "execution_done" and left:
            left.pop()
            raise ConnectionError("idle")
        return await real(row)

    monkeypatch.setattr(dal, "save_message", save)
    await page.open()
    assert len(ends_of(page)) == 2 - failures
    await page.open()
    [end] = ends_of(page)
    assert UNKNOWN_END in end["content"]


async def test_a_time_far_ahead_does_not_keep_a_plan_at_work(page):  # noqa: F811
    """A client may write it."""
    await planned(page)
    plan = (await dal.list_messages(CONV))[1]
    plan["metadata"] |= {"taken_by": "r-x", "taken_at": "2999-01-01T00:00:00+00:00"}
    page.db.rows("deep_agent_messages")[1]["metadata"] = plan["metadata"]
    await page.open()
    await page.approve()


# -- The chat that a plan was asked in ---------------------------------------------------------------------------------------------


@pytest.fixture
def chat(page):  # noqa: F811
    page.db.seed("chat_conversations", {"id": CHAT, "user_id": "ann", "title": "t"})
    return page


async def ask(page, status=200, **more) -> dict:  # noqa: F811
    body = {"intent": "Find flights", "conversation_id": CONV, "chat_conversation_id": CHAT, **more}
    response = await page.client.post("/deep-agent/plan/start", json=body)
    assert response.status_code == status, response.text
    return response.json()


async def test_the_server_writes_the_message_of_the_chat(chat):
    file = {
        "file_url": "/api/files/a", "file_type": "pdf", "mime_type": "application/pdf", "original_name": "a.pdf",
        "storage_path": "people/ann/pdf/a.pdf",
    }
    started = await ask(chat, attachments=[file])
    [row] = await chat_dal.list_messages(CHAT)
    assert row["id"] == started["message_id"] and (row["query"], row["response"], row["message_type"]) == ("Find flights", "", "message")
    assert row["metadata"] == {"query_attachments": [{**file, "image_url": None}], "plan_id": CONV}


async def test_without_a_chat_there_is_no_message(chat):
    assert (await ask(chat, chat_conversation_id=None))["message_id"] is None and await chat_dal.list_messages(CHAT) == []


async def test_one_press_writes_one_message(chat):
    press = str(uuid.uuid4())
    first, second = await asyncio.gather(ask(chat, request_id=press), ask(chat, request_id=press))
    assert first == second and len(await chat_dal.list_messages(CHAT)) == 1


async def test_the_chat_of_somebody_else_is_not_found(chat):
    chat.db.rows("chat_conversations")[0]["user_id"] = "bob"
    assert (await ask(chat, 404))["refused"]
    assert await chat_dal.list_messages(CHAT) == [] and chat.db.rows("deep_agent_messages") == [] and chat.redis.jobs == []


async def test_a_start_that_is_refused_leaves_no_message(chat, monkeypatch):
    with monkeypatch.context() as patch:
        queue_loses(patch, chat.redis, stores=False)
        assert (await ask(chat, 503))["refused"] and await chat_dal.list_messages(CHAT) == []
    await ask(chat)
    assert (await ask(chat, 409))["code"] == "thread_busy" and len(await chat_dal.list_messages(CHAT)) == 1


async def test_a_start_that_nobody_knows_of_keeps_its_message(chat, monkeypatch):
    async def down(*args):
        raise ConnectionError("down")

    queue_loses(monkeypatch, chat.redis, stores=True)
    monkeypatch.setattr("app.routes.queue_once.is_job_waiting", down)
    assert "refused" not in await ask(chat, 503) and len(await chat_dal.list_messages(CHAT)) == 1
