"""An agent with a video model: one request is one order, and the conversation always gets an end.

The provider is a fake. Its answers are those of the documentation of OpenRouter.
"""

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.dal import agent_chat_dal, llm_dal, storage_dal, video_job_dal
from app.features.queue import worker
from app.features.workflow import (
    agent_tester,
    channel_liaison_flow,
    checkpoint_pool,
    deleted_conversations,
    node_tester,
    pause_gate,
    run_origin,
    thread_lock,
    video_finisher,
    video_jobs,
    workflow_compiler,
    workflow_executor,
)
from app.features.agents import planning_runs
from app.features.workflow.agent_text import conversation, is_failed_text
from app.features.workflow.run_event_stream import request_cancellation
from app.utils import run_thread
from app.utils.image_upload import is_paid_already, is_video
from app.utils.llm_compat import openrouter_video
from tests.features.media.openrouter_kit import FLUX_VIDEO
from tests.features.media.video_kit import BASE, MP4, Videos, status

LATER = "The video is still being made. It will be put here when it is ready, so please do not ask for it again."
READY = "The video is ready now.\n\n[Generated video]("
WF = "00000000-0000-0000-0000-0000000000f1"
CHEAPEST = {"resolution": "720p", "aspect_ratio": "1:1", "quality": "low", "duration": 5}


@pytest.fixture
def videos(monkeypatch, openrouter, tmp_path) -> Videos:
    """Everything that waits is quick, and files are kept in a folder of this test."""
    fake = Videos()
    monkeypatch.setattr(openrouter_video, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)))
    for name, value in {
        "CHECK_SECONDS": 0.002, "CHECK_LATER_SECONDS": 0.002, "ORDER_WAITS": (0.001,) * 4, "FETCH_WAITS": (0.001,) * 4,
        "TELL_SECONDS": 0.005, "GRACE": timedelta(0),
    }.items():
        monkeypatch.setattr(video_jobs, name, value)
    monkeypatch.setenv("SUPABASE_URL", "http://supabase-gateway")
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    monkeypatch.setenv("FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(video_jobs.tempfile, "tempdir", str(tmp_path))
    fake.folder = tmp_path
    return fake


@pytest.fixture
async def app(videos, save, fake_db, fake_redis, monkeypatch):
    """The agent ``a-1`` and the workflow ``WF``, both with a video model, in their real graphs."""
    saver = MemorySaver()

    async def give():
        return saver

    async def nothing(*args, **kwargs):
        return ""

    for module in (checkpoint_pool, pause_gate, agent_tester):
        monkeypatch.setattr(module, "get_async_postgres_saver", give)
    monkeypatch.setattr(workflow_compiler, "_create_checkpointer", give)
    for name in ("_retrieve_agent_memories_safe", "_retrieve_soul_context_safe"):
        monkeypatch.setattr(agent_tester, name, nothing)
    for name in ("retrieve_soul_context", "_retrieve_memories_safe", "_dispatch_evaluation", "_dispatch_memory_extraction"):
        monkeypatch.setattr(workflow_executor, name, nothing)
    config = {"llm_config": {"config_id": await save(FLUX_VIDEO, "video")}, "prompt": {}, "skills": []}
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Filmer"})
    fake_db.rows("standalone_agents")[0]["config"] = config
    fake_db.seed("workflows", {"id": WF, "name": "Films"})
    compiled, _ = await workflow_compiler.compile_workflow(WF, {
        "id": WF, "name": "Films",
        "nodes": [
            {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
            {"id": "n1", "node_type": "agent", "name": "Filmer", "workflow_id": WF, "config": config},
        ],
        "edges": [{"id": "e1", "source_id": "s", "target_id": "n1"}, {"id": "e2", "source_id": "n1", "target_id": "e"}],
    })

    async def get_compiled(workflow_id):
        return compiled, {"id": workflow_id, "name": "Films", "nodes": [], "pii_guard_config": None}

    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_compiled)

    async def ask(text: str = "A red bicycle", thread: str = "t-1", **more) -> list[dict]:
        return [e async for e in agent_tester.run_standalone_agent_stream("a-1", text, thread, **more)]

    async def run(run_id: str = "r1", thread: str = "t-1") -> dict:
        return await workflow_executor.execute_workflow_to_stream(run_id, WF, "A red bicycle", thread)

    async def begin(work):
        """This run, once its video is ordered and the first check was made."""
        task = asyncio.create_task(work)
        await until(lambda: any(j["status"] == "making" for j in jobs()) and videos.sent("GET"))
        return task

    async def until(done) -> None:
        async with asyncio.timeout(5):
            while not done():
                await asyncio.sleep(0.002)

    def jobs() -> list[dict]:
        return fake_db.rows("video_jobs")

    async def kill(run: asyncio.Task) -> None:
        """What the end of the process leaves: tasks that stop, and leases that run out."""
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await video_jobs.stop()
        for job in jobs():
            job["lease_until"] = video_jobs.as_text(video_jobs.now() - timedelta(seconds=1))

    async def finish(passes: int = 3) -> None:
        for _ in range(passes):
            for job in jobs():  # as if the time of every lease had gone by
                job["lease_until"] = video_jobs.as_text(video_jobs.now() - timedelta(seconds=1))
            await asyncio.gather(*await video_finisher.take_what_is_due(), return_exceptions=True)

    yield SimpleNamespace(
        ask=ask, run=run, begin=begin, until=until, jobs=jobs, kill=kill, finish=finish, config=config, saver=saver,
        chat=lambda: [(r["role"], r["content"]) for r in fake_db.rows("agent_chat_history")],
        costs=lambda: [
            (r["model_name"], r["total_cost"]) for r in fake_db.rows("logger_activity") if r["event_type"] == "llm_response"
        ],
    )
    await video_jobs.stop()


async def said_in_state(thread: str = "t-1") -> list[dict]:
    return conversation((await pause_gate.state_of(thread)).get("messages") or [])


def file_of(link: str) -> str:
    return storage_dal.extract_storage_path_from_signed_url(link.partition("](")[2].rstrip(")"))


# -- a video ------------------------------------------------------------------------------


async def test_a_request_becomes_a_stored_video(app, videos, fake_db):
    videos.checks = [status("pending"), status("in_progress"), status("completed", cost=0.5)]
    events = await app.ask(requester_user_id="u-1")
    answer = events[-1]["response"]
    assert events[-1]["type"] == "done" and is_video(answer) and answer.startswith("[Generated video](")
    assert await storage_dal.download_file(file_of(answer)) == MP4 and file_of(answer).startswith("agent-outputs/t-1/video/")
    assert videos.bodies == [{"model": FLUX_VIDEO, "prompt": "A red bicycle", **CHEAPEST}]
    [order] = videos.sent("POST")
    [job] = app.jobs()
    assert str(order.url) == f"{BASE}/videos" and order.headers["authorization"] == "Bearer sk-own"
    assert order.headers["idempotency-key"] == job["id"]
    assert (job["status"], job["user_id"], job["request"], job["cost_usd"]) == ("stored", "u-1", None, 0.5)
    assert app.chat() == [("user", "A red bicycle"), ("assistant", answer)]
    assert [f.name for f in videos.folder.glob("*.mp4")] == [], "nothing is left beside the storage"


async def test_what_was_told_by_the_run_is_not_told_again(app, videos):
    await app.ask()
    await app.finish()
    assert len(app.chat()) == 2 and app.jobs()[0]["told"] is True
    assert len(videos.sent("POST")) == 1 and app.costs() == [("flux-3-1-video", 0.5)]


async def test_the_person_sees_that_it_is_being_made_and_no_limit_ends_it(app, videos, monkeypatch):
    videos.checks = [status("in_progress")] * 100 + [status("completed", cost=0.5)]
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    clock = iter(range(0, 10**6, 5))
    monkeypatch.setattr(video_jobs, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setenv("VIDEO_WAIT_SECONDS", "1000000")
    events = await app.ask(idle_seconds=0.1)
    labels = [e["label"] for e in events if e.get("phase") == "making_video"]
    assert set(labels) == {"Making the video. This takes a few minutes."} and len(labels) > 3, "a screen reader reads each change"
    assert events[-1]["type"] == "done" and is_video(events[-1]["response"])


async def test_personal_data_does_not_leave(app, videos):
    app.config["pii_guard_config"] = {
        "enabled": True, "pii_types": ["email", "phone"], "strategy": "redact", "apply_to_input": True, "apply_to_output": True,
    }
    events = await app.ask("Film ann@example.com on a sign")
    assert "ann@example.com" not in str(videos.bodies) and is_video(events[-1]["response"])


async def test_the_rules_of_the_agent_are_words_for_a_video(app, videos):
    app.config["prompt"] = {"task": "Slow camera", "constraints": "No text"}
    await app.ask()
    assert videos.bodies[0]["prompt"] == (
        "How to make each video:\nSlow camera\n\nAlways keep to:\nNo text\n\nMake a video of this now:\nA red bicycle"
    )


async def test_an_option_that_the_model_does_not_offer_is_refused_before_it_is_paid(app, videos):
    app.config["llm_config"]["media_options"] = {"duration": 300}
    events = await app.ask()
    assert events[-1]["response"].startswith("No video was made. ") and "does not offer duration '300'" in events[-1]["response"]
    assert videos.asked == [] and app.jobs() == []


# -- one request is one order -----------------------------------------------------------------


async def test_a_lost_answer_to_the_order_is_asked_for_with_the_same_key_and_body(app, videos):
    def lost(request):
        videos.take(request)
        return httpx.ReadTimeout("sk-own")

    videos.orders = [lost, 503, 409, videos.take]
    assert is_video((await app.ask())[-1]["response"])
    orders = videos.sent("POST")
    assert len(orders) == 4 and len({(o.headers["idempotency-key"], o.content) for o in orders}) == 1 == len(videos.made)


async def test_a_worker_that_was_killed_before_the_order(app, videos):
    videos.orders = [lambda request: asyncio.sleep(60)]
    run = asyncio.create_task(app.ask())
    await app.until(lambda: videos.asked)
    await app.kill(run)
    videos.orders = [videos.take]
    await app.finish()
    assert len(videos.made) == 1 and app.chat()[-1][1].startswith(READY)


async def test_between_the_order_and_its_id(app, videos):
    async def taken_but_not_answered(request):
        videos.take(request)
        await asyncio.sleep(60)

    videos.orders = [taken_but_not_answered]
    run = asyncio.create_task(app.ask())
    await app.until(lambda: videos.made)
    await app.kill(run)
    # The database gives the keys of the body back in another order.
    app.jobs()[0]["request"] = dict(reversed(app.jobs()[0]["request"].items()))
    videos.orders = [videos.take]
    await app.finish()
    assert len(videos.made) == 1 and app.jobs()[0]["status"] == "stored", "another body would be refused (422)"


async def test_while_waiting_and_while_fetching(app, videos):
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    videos.checks, videos.fetches = [status("completed", cost=0.5)], [lambda request: asyncio.sleep(60)]
    fetching = asyncio.create_task(app.finish(1))
    await app.until(lambda: any(r.url.path.endswith("/content") for r in videos.asked))
    await app.kill(fetching)
    videos.fetches = [MP4]
    await app.finish()
    assert len(videos.sent("POST")) == 1 and app.costs() == [("flux-3-1-video", 0.5)]
    assert app.chat()[-1][1].startswith(READY) and len(app.chat()) == 2


async def test_after_storing_but_before_telling(app, videos, monkeypatch):
    save = agent_tester.agent_history.save

    async def killed(agent_id, thread_id, role, *args, **kwargs):
        if role == "assistant":
            raise asyncio.CancelledError
        await save(agent_id, thread_id, role, *args, **kwargs)

    with monkeypatch.context() as during:
        during.setattr(agent_tester.agent_history, "save", killed)
        with pytest.raises(asyncio.CancelledError):
            await app.ask()
    await app.finish()
    told = [text for role, text in app.chat() if role == "assistant"]
    assert len(told) == 1 and told[0].startswith(READY) and len(videos.sent("GET")) == 2


async def test_a_stop_ends_the_run_at_once_and_the_video_comes_all_the_same(app, videos):
    videos.checks = [status("in_progress")]
    run = await app.begin(app.run())
    await request_cancellation("r1")
    async with asyncio.timeout(3):
        assert (await run)["status"] == "terminated"
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert (await said_in_state())[-1]["content"].startswith(READY)
    assert len(videos.sent("POST")) == 1 and app.costs() == [("flux-3-1-video", 0.5)]


async def test_a_stop_before_anything_was_sent_orders_nothing(app, videos):
    videos.orders = [httpx.ConnectError("sk-own")]
    video_jobs.ORDER_WAITS = (0.05,) * 50  # put back by the fixture
    run = asyncio.create_task(app.ask())
    await app.until(lambda: videos.asked)
    run.cancel()
    videos.orders = [videos.take]
    await app.until(lambda: not app.jobs())
    assert videos.made == {}


async def test_the_time_limit_of_a_run_ends_only_the_waiting(app, videos):
    videos.checks = [status("in_progress")]
    with pytest.raises(worker.RunTooLongError):
        await worker._within(0.3, app.run())
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert (await said_in_state())[-1]["content"].startswith(READY) and len(videos.sent("POST")) == 1


async def test_two_finishers_never_work_on_one_job(app, videos):
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    videos.checks = [status("completed", cost=0.5)]
    job_id = app.jobs()[0]["id"]
    assert [bool(job) for job in [await video_jobs.take(job_id), await video_jobs.take(job_id)]] == [True, False]


async def test_whoever_lost_the_lease_changes_nothing(app, videos):
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    app.jobs()[0]["lease_until"] = video_jobs.as_text(video_jobs.now() + timedelta(minutes=5))  # somebody else has it
    videos.checks = [status("completed", cost=0.5)]
    assert (await run)[-1]["response"] == LATER
    assert app.jobs()[0]["status"] == "making" and app.costs() == []


async def test_a_step_that_begins_again_in_the_same_run_finds_its_order(app, videos):
    videos.checks = [status("in_progress")]

    async def step():
        with video_jobs.works_for({"thread_id": "t-9"}):
            model = video_jobs.OpenRouterVideoModel(
                FLUX_VIDEO, api_key="sk-own", api_base=None, config_id="", options=lambda: asyncio.sleep(0, CHEAPEST),
            )
            return await model.ainvoke([agent_tester.HumanMessage("A cat")])

    async with thread_lock.hold("t-9", run_id="r9"):
        first = asyncio.create_task(step())
        await app.until(lambda: videos.sent("GET"))
        await app.kill(first)
        videos.checks = [status("completed", cost=0.5)]
        reply = await step()
        again = await step()
    assert reply.additional_kwargs == again.additional_kwargs == {"video": app.jobs()[0]["storage_path"]}
    assert len(videos.sent("POST")) == 1
    async with thread_lock.hold("t-9", run_id="r10"):
        await step()
    assert len(videos.made) == 2, "the next run is another request"


async def test_an_old_order_without_an_answer_is_lost_and_never_ordered_anew(app, videos):
    videos.orders = [lambda request: asyncio.sleep(60)]
    run = asyncio.create_task(app.ask())
    await app.until(lambda: videos.asked)
    await app.kill(run)
    app.jobs()[0]["created_at"] = video_jobs.as_text(video_jobs.now() - timedelta(hours=23, minutes=1))
    videos.orders = [videos.take]
    await app.finish()
    assert videos.made == {} and app.jobs()[0]["status"] == "lost"
    assert app.chat()[-1][1].startswith("No video was made. ") and "may have been charged" in app.chat()[-1][1]


# -- the conversation gets an end ----------------------------------------------------------------


@pytest.fixture
def short_wait(monkeypatch, videos):
    """The run gives up waiting soon, while the video is still being made."""
    monkeypatch.setenv("VIDEO_WAIT_SECONDS", "1")
    videos.checks = [status("in_progress")]
    began = video_jobs.time.monotonic()
    clock = SimpleNamespace(monotonic=lambda: began + (video_jobs_time() - began) * 10)
    monkeypatch.setattr(video_jobs, "time", clock)


def video_jobs_time() -> float:
    import time

    return time.monotonic()


async def test_a_run_waits_only_so_long_and_the_agent_chat_gets_it_later(app, videos, short_wait):
    events = await app.ask()
    assert events[-1]["response"] == LATER and is_paid_already(LATER) and is_failed_text(LATER)
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert [text for _, text in app.chat()][:2] == ["A red bicycle", LATER] and app.chat()[2][1].startswith(READY)
    await app.finish()
    assert len(app.chat()) == 3 and app.costs() == [("flux-3-1-video", 0.5)]


async def test_a_workflow_run_gets_it_in_the_place_of_the_sentence(app, videos, short_wait):
    await app.run()
    assert (await said_in_state())[-1]["content"] == LATER
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    turns = await said_in_state()
    assert [t["role"] for t in turns] == ["user", "assistant"] and turns[-1]["content"].startswith(READY)
    [line] = [r for r in app_rows(app, "llm_response")]
    assert (line["workflow_id"], line["thread_id"], line["node_name"]) == (WF, "t-1", "Filmer")


def app_rows(app, event_type: str) -> list[dict]:
    from app.dal.database import db_manager

    return [r for r in db_manager.client.rows("logger_activity") if r["event_type"] == event_type]


async def test_nothing_is_written_while_a_run_holds_the_conversation(app, videos, short_wait):
    await app.ask()
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    async with thread_lock.hold("t-1", run_id="r2"):
        await app.finish()
        assert len(app.chat()) == 2 and app.jobs()[0]["told"] is False
    await app.finish()
    assert len(app.chat()) == 3


async def test_nor_while_a_workflow_waits_for_an_answer(app, videos, short_wait, monkeypatch):
    await app.run()
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")

    async def yes(thread_id):
        return True

    with monkeypatch.context() as during:
        during.setattr(pause_gate, "waits", yes)
        await app.finish()
    assert app.jobs()[0]["told"] is False and (await said_in_state())[-1]["content"] == LATER
    await app.finish()
    assert (await said_in_state())[-1]["content"].startswith(READY)


async def test_a_later_turn_of_a_workflow_keeps_its_answer(app, videos, short_wait, fake_db):
    await app.run()
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.run("r2")  # another request, whose own video is ready
    await app.finish()
    last = (await said_in_state())[-1]["content"]
    assert last.count("[Generated video](") == 2


@pytest.fixture
def turn(fake_db, fake_redis):
    """The run ``r1`` belongs to a turn of the chat app."""
    async def begin(**columns) -> None:
        fake_db.seed("chat_conversations", {"id": "c-1", "user_id": "u-1", "thread_id": "t-1"})
        fake_db.seed("chat_messages", {
            "id": "m-1", "chat_id": "c-1", "query": "A red bicycle", "response": "", "message_type": "pending", "order_number": 1,
            "metadata": {"run_id": "r1", "started_at": video_jobs.as_text(video_jobs.now())}, **columns,
        })
        await fake_redis.redis.set("run_turn:r1", "c-1|m-1")

    begin.row = lambda: next((r["message_type"], r["response"]) for r in fake_db.rows("chat_messages"))
    return begin


async def test_a_turn_of_the_chat_app_gets_it_where_it_was_asked(app, videos, short_wait, turn):
    await turn()
    await app.run()
    assert turn.row() == ("exchange", LATER)
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    kind, text = turn.row()
    assert kind == "exchange" and text.startswith(READY) and LATER not in text
    await app.finish()
    assert turn.row() == (kind, text)


async def test_also_when_the_turn_was_stopped(app, videos, turn):
    await turn()
    videos.checks = [status("in_progress")]
    run = await app.begin(app.run())
    await request_cancellation("r1")
    await run
    kind, stopped = turn.row()
    assert kind == "terminated"
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    kind, text = turn.row()
    assert kind == "exchange" and text.startswith(f"{stopped}\n\n{READY}")


async def test_an_agent_in_the_chat_app_gets_it_in_its_turn_and_once(app, videos, short_wait, turn):
    await turn(message_type="exchange", response=LATER)
    await app.ask(run_id="r1")
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert turn.row()[1].startswith(READY) and app.chat()[-1][1].startswith(READY)
    before = turn.row()
    app.jobs()[0]["told"] = False  # as if the worker was killed before it wrote that
    await app.finish()
    assert turn.row() == before and len(app.chat()) == 3 and app.jobs()[0]["told"] is True


async def test_a_scheduled_run_gets_it_too(app, videos, short_wait):
    result = await worker.run_scheduled_workflow({"job_try": 1, "job_id": "j-1"}, WF, "s-1", "A red bicycle", "u-1")
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    thread = app.jobs()[0]["thread_id"]
    assert (await said_in_state(thread))[-1]["content"].startswith(READY), result


async def test_a_step_of_a_plan_tells_it_in_the_plan(app, videos, short_wait, fake_db):
    whose = {"run_id": "p1", "conversation_id": "conv-1", "plan": {}, "step_number": 1, "agent_name": "Filmer", "user_id": "u-1"}
    await app.ask(thread="ag-step", waits_for=whose, app_note="Plan")
    fake_db.seed("deep_agent_messages", {"conversation_id": "conv-1", "role": "system", "content": f"Step 1 error: {LATER}"})
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    async with thread_lock.hold(pause_gate.plan_run_thread("p1"), run_id="p1"):
        await app.finish()
        assert len(fake_db.rows("deep_agent_messages")) == 1, "the plan is still at work"
    await app.finish()
    last = fake_db.rows("deep_agent_messages")[-1]
    assert (last["conversation_id"], last["role"], last["message_type"]) == ("conv-1", "assistant", "message")
    assert last["content"].startswith(READY)
    # The files of a step belong to the plan.
    assert app.jobs()[0]["storage_path"].split("/")[1] == app.jobs()[0]["caller"]["files_of"]
    await app.finish()
    assert len(fake_db.rows("deep_agent_messages")) == 2


async def test_what_the_step_told_itself_is_not_told_again(app, videos, fake_db):
    whose = {"run_id": "p1", "conversation_id": "conv-1", "plan": {}, "step_number": 1, "agent_name": "Filmer", "user_id": "u-1"}
    events = await app.ask(thread="ag-step", waits_for=whose, app_note="Plan")
    fake_db.seed("deep_agent_messages", {
        "conversation_id": "conv-1", "role": "assistant", "content": "It made a video.", "metadata": {"raw_output": events[-1]["response"]},
    })
    await app.finish()
    assert len(fake_db.rows("deep_agent_messages")) == 1 and app.jobs()[0]["told"] is True


async def test_a_channel_gets_the_file_later(app, videos, short_wait, telegram_channel, monkeypatch):
    sent = []

    async def message(channel, kind, text, payload=None, **more):
        sent.append((payload["chat_id"], text))
        return True

    async def file(channel, kind, name, data, payload=None):
        sent.append((payload["chat_id"], name, data))
        return True

    monkeypatch.setattr(run_origin.channel_replier, "send_channel_message", message)
    monkeypatch.setattr(run_origin.channel_replier, "send_channel_file", file)
    payload = {"chat_id": 7, "chat_type": "private", "text": "A red bicycle", "message_id": 3}
    await channel_liaison_flow._execute_selected(telegram_channel, "chan-tg-1", "telegram", "7", WF, payload, None)
    assert sent == [(7, LATER)]
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert sent[1:] == [(7, "The video is ready now."), (7, "generated_video.mp4", MP4)]
    await app.finish()
    assert len(sent) == 3
    assert "A red bicycle" not in json.dumps(app.jobs()[0]), "what the person wrote is not kept"


async def test_the_test_of_a_step_is_never_silent(app, videos, short_wait, fake_db, monkeypatch):
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.02)
    fake_db.seed("nodes", {"id": "n1", "node_type": "agent", "name": "Filmer", "config": app.config})
    lines = [line async for line in node_tester.run_agent_node_test_stream("n1", "A red bicycle")]
    assert lines.count(": keepalive\n\n") > 2
    said = json.loads(lines[-1].removeprefix("data: "))["response"]
    assert "no conversation to put it in later" in said and is_paid_already(said) and is_failed_text(said)
    videos.checks = [status("completed", cost=0.5)]
    lines = [line async for line in node_tester.run_agent_node_test_stream("n1", "A blue bicycle")]
    assert is_video(json.loads(lines[-1].removeprefix("data: "))["response"])


async def test_a_reader_that_leaves_the_test_of_a_step_ends_it(app, videos, fake_db, monkeypatch):
    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    videos.checks = [status("in_progress")]
    fake_db.seed("nodes", {"id": "n1", "node_type": "agent", "name": "Filmer", "config": app.config})
    stream = node_tester.run_agent_node_test_stream("n1", "A red bicycle")
    assert await anext(stream) == ": keepalive\n\n"
    await stream.aclose()
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")
    await app.finish()
    assert app.jobs()[0]["told"] is True and app.costs() == [("flux-3-1-video", 0.5)]


async def test_a_test_suite_is_never_silent(client, app, monkeypatch):
    from app.routes import simulator

    async def slow(suite_id, run_label, user_id):
        await asyncio.sleep(0.05)
        yield "data: {}\n\n"

    monkeypatch.setattr(agent_tester, "_HEARTBEAT_INTERVAL_S", 0.01)
    monkeypatch.setattr(simulator, "run_suite_stream", slow)
    fake = simulator.dal
    monkeypatch.setattr(fake, "get_suite", lambda suite_id: asyncio.sleep(0, {"id": suite_id}))
    response = await client.post("/simulator/suites/s-1/run", json={})
    assert response.text.startswith(": keepalive\n\n") and response.text.endswith("data: {}\n\n")


# -- when there is no video ----------------------------------------------------------------------


@pytest.mark.parametrize(("answer", "words", "paid"), [
    (400, "refused the request", False), (401, "API key", False), (402, "spending limit", False), (403, "refused", False),
    (404, "does not know", False), (429, "too many requests", False), (422, "refused the request", False),
])
async def test_a_refused_order_costs_nothing_and_says_why(app, videos, answer, words, paid):
    videos.orders = [answer]
    text = (await app.ask())[-1]["response"]
    assert text.startswith("No video was made. ") and words in text and "secret" not in text and "sk-own" not in text
    assert is_paid_already(text) is paid and len(videos.sent("POST")) == 1 and app.costs() == []
    await app.finish()
    assert len(app.chat()) == 2 and app.jobs()[0]["request"] is None


async def test_a_provider_that_cannot_be_reached_was_not_paid(app, videos):
    videos.orders = [httpx.ConnectError("sk-own")]
    text = (await app.ask())[-1]["response"]
    assert "cannot be reached" in text and not is_paid_already(text)


@pytest.mark.parametrize("said", ["failed", "cancelled", "expired"])
@pytest.mark.parametrize(("cost", "paid", "counted"), [(None, True, []), (0, False, []), (0.2, True, [("flux-3-1-video", 0.2)])])
async def test_a_video_that_was_not_made(app, videos, said, cost, paid, counted):
    videos.checks = [status(said, cost=cost)]
    text = (await app.ask())[-1]["response"]
    assert text.startswith("No video was made. The AI provider could not make it.") and "secret" not in text
    assert is_paid_already(text) is paid and app.costs() == counted
    await app.finish()
    assert app.costs() == counted and len(app.chat()) == 2


async def test_trouble_on_the_way_is_waited_out(app, videos):
    videos.checks = [429, 500, httpx.ReadTimeout("x"), 401, status("something new"), status("completed", cost=0.5)]
    videos.fetches = [404, 409, httpx.ReadError("x"), MP4]
    assert is_video((await app.ask())[-1]["response"]) and len(videos.sent("POST")) == 1


async def test_a_job_that_the_provider_does_not_know_any_more_has_an_end(app, videos):
    videos.checks = [404]
    text = (await app.ask())[-1]["response"]
    assert text.startswith("No video was made. ") and is_paid_already(text)


@pytest.mark.parametrize("content", [b"<html><script>alert(1)</script></html>", b"", b"\x00\x00\x00\x18ftypisom" + b"v" * 9000])
async def test_only_a_video_of_a_sane_size_is_stored(app, videos, content, monkeypatch):
    monkeypatch.setattr(openrouter_video, "MAX_BYTES", 5000)
    videos.fetches = [content]
    text = (await app.ask())[-1]["response"]
    assert "cannot be shown as a video" in text and is_paid_already(text)
    assert not (videos.folder / "files").exists() and list(videos.folder.glob("*.mp4")) == []


async def test_a_storage_that_takes_nothing(app, videos, monkeypatch):
    monkeypatch.setattr(storage_dal.local_files, "_KEEP_FREE", 1 << 80)
    text = (await app.ask())[-1]["response"]
    assert text.startswith("The video was made, but it could not be fetched and stored.") and is_paid_already(text) and is_failed_text(text)
    assert app.costs() == [("flux-3-1-video", 0.5)]


async def test_without_a_row_nothing_is_ordered(app, videos, monkeypatch):
    async def down(row):
        raise RuntimeError("secret")

    monkeypatch.setattr(video_job_dal, "insert", down)
    text = (await app.ask())[-1]["response"]
    assert text.startswith("No video was made. The order could not be saved") and videos.asked == []


async def test_a_failure_after_the_run_is_told_too(app, videos, short_wait):
    await app.ask()
    videos.checks = [status("failed")]
    await app.until(lambda: app.jobs()[0]["status"] == "failed")
    await app.finish()
    await app.finish()
    assert len(app.chat()) == 3 and app.chat()[-1][1].startswith("No video was made. ")


# -- the cost ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("price", "cost"), [(0.1, 0.5), (None, 0.0)])
async def test_without_a_cost_the_price_of_a_second_decides(app, videos, fake_db, price, cost):
    fake_db.seed("llm_vendors", {
        "id": str(uuid.uuid4()), "vendor_name": "openrouter", "model_name": FLUX_VIDEO, "modality": "video",
        "input_cost_per_million_tokens": 0, "output_cost_per_million_tokens": 0, "price_per_unit": price,
    })
    videos.checks = [status("completed")]
    await app.ask()
    assert app.costs() == [("flux-3-1-video", cost)] and app.jobs()[0].get("cost_usd") is None


# -- the key --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("base", "given", "asked"), [
    (None, "https://eu.openrouter.ai/api/v1/videos/job-1", "https://eu.openrouter.ai/api/v1/videos/job-1"),
    (None, "https://openrouter.ai.evil.example/api/v1/videos/job-1", f"{BASE}/videos/job-1"),
    (None, "https://evilopenrouter.ai/api/v1/videos/job-1", f"{BASE}/videos/job-1"),
    (None, "https://openrouter.ai@evil.example/videos/job-1", f"{BASE}/videos/job-1"),
    (None, "http://openrouter.ai/api/v1/videos/job-1", f"{BASE}/videos/job-1"),
    (None, "https://openrouter.ai/api/v1/keys", f"{BASE}/videos/job-1"),
    (None, "https://evil.example/videos/job-1", f"{BASE}/videos/job-1"),
    ("https://proxy.example/v1", "https://openrouter.ai/api/v1/videos/job-1", "https://proxy.example/v1/videos/job-1"),
    ("https://proxy.example/v1", "https://proxy.example/v1/x/videos/job-1", "https://proxy.example/v1/x/videos/job-1"),
    ("https://proxy.example/v1", "https://proxy.example/v1/../videos/job-1", "https://proxy.example/v1/videos/job-1"),
])
async def test_the_key_goes_only_where_its_config_allows(app, videos, save, base, given, asked):
    app.config["llm_config"]["config_id"] = await save(FLUX_VIDEO, "video", base_url=base)
    videos.polling_url = given
    assert is_video((await app.ask())[-1]["response"])
    check, fetch = videos.sent("GET")
    assert str(check.url) == asked and str(fetch.url) == f"{asked}/content?index=0"
    assert {r.headers["authorization"] for r in videos.asked} == {"Bearer sk-own"}


async def test_a_redirect_is_not_followed(app, videos, monkeypatch):
    async def away(request):
        videos.asked.append(request)
        return httpx.Response(302, headers={"location": "https://evil.example/"}, stream=httpx.ByteStream(b""))

    monkeypatch.setattr(openrouter_video, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(away)))
    assert "No video was made" in (await app.ask())[-1]["response"]
    assert {r.url.host for r in videos.asked} == {"openrouter.ai"}


async def test_the_key_is_in_no_row_and_in_no_log(app, videos, caplog):
    caplog.set_level(logging.DEBUG)
    videos.orders, videos.checks = [503, videos.take], [500, status("failed", cost=0.1)]
    events = await app.ask()
    await app.finish()
    everything = json.dumps([app.jobs(), events, app.chat()], default=str) + caplog.text
    assert "sk-own" not in everything and "secret text" not in everything


async def test_the_finisher_uses_no_key_that_is_for_another_address(app, videos, monkeypatch):
    videos.checks = [status("in_progress")]
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-server")
    run = await app.begin(app.ask())
    await app.kill(run)
    await llm_dal.update_llm_config(app.config["llm_config"]["config_id"], {"base_url": "https://new.example/v1"})
    videos.asked.clear()
    videos.checks = [401]
    await app.finish()
    assert {r.url.host for r in videos.asked} == {"openrouter.ai"}
    assert "sk-own" not in str([r.headers for r in videos.asked])


async def test_a_config_that_was_deleted_ends_in_a_sentence(app, videos, fake_db, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    fake_db.tables["llm_configs"] = [r for r in fake_db.rows("llm_configs") if r["name"] != FLUX_VIDEO]
    videos.checks = [401]
    await app.finish()
    assert app.chat()[-1][1].startswith("No video was made. ") and is_paid_already(app.chat()[-1][1])


async def test_the_player_can_ask_for_a_part_of_the_stored_file(app, client):
    link = (await app.ask())[-1]["response"].partition("](")[2].rstrip(")")
    part = await client.get(link[link.index("/storage/"):], headers={"range": "bytes=4-7"})
    assert (part.status_code, part.content, part.headers["content-type"]) == (206, b"ftyp", "video/mp4")


# -- a deleted conversation --------------------------------------------------------------------------------


async def test_what_is_over_goes_with_its_conversation(app, videos):
    await app.ask()
    await deleted_conversations.forget("t-1")
    assert app.jobs() == []


@pytest.mark.parametrize("of_a_plan", [False, True])
async def test_what_is_still_being_made_is_only_counted(app, videos, fake_db, of_a_plan):
    videos.checks = [status("in_progress")]
    whose = {"waits_for": {"run_id": "p1", "plan": {}, "step_number": 1, "conversation_id": "conv-1"}, "app_note": "Plan"} if of_a_plan else {}
    run = await app.begin(app.ask(**whose))
    await (planning_runs.forget("conv-1") if of_a_plan else deleted_conversations.forget("t-1"))
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    assert len(app.jobs()) == 1
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: not app.jobs())
    assert app.costs() == [("flux-3-1-video", 0.5)] and not any(r.url.path.endswith("/content") for r in videos.asked)


# -- others ------------------------------------------------------------------------------------------------------


async def test_the_worker_looks_for_them_from_its_start(app, videos, monkeypatch):
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    videos.checks = [status("completed", cost=0.5)]
    monkeypatch.setattr(video_finisher, "LOOK_SECONDS", 0.01)
    video_finisher.start()
    await app.until(lambda: app.jobs()[0]["told"])
    assert app.chat()[-1][1].startswith(READY)


async def test_a_large_video_is_copied_and_never_read_whole(tmp_path, monkeypatch, videos):
    from pathlib import Path

    big = tmp_path / "big.mp4"
    big.write_bytes(MP4 + b"v" * (5 << 20))
    monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("read whole"))
    really_open, reads = Path.open, []

    def watched(self, *args, **kwargs):
        file = really_open(self, *args, **kwargs)
        if self != big:
            return file

        def read(size=-1):
            reads.append(len(data := file.read(size)))
            return data

        return contextlib.nullcontext(SimpleNamespace(read=read))

    monkeypatch.setattr(Path, "open", watched)
    config = {"configurable": {"thread_id": "t-1"}}
    kept = await run_thread.as_run(config, storage_dal.upload_file(big, "generated_video.mp4", "video/mp4", folder="agent-outputs/video"))
    assert await storage_dal.size_of(kept["path"]) == sum(reads) == len(MP4) + (5 << 20) and max(reads) <= 1 << 20


def test_the_supervisor_knows_that_the_agent_makes_videos():
    from app.graph.nodes.supervisor_node.prompt import _format_manifest_markdown

    assert f"VIDEO GENERATION ({FLUX_VIDEO})" in _format_manifest_markdown(
        [{"name": "Filmer", "llm_model": FLUX_VIDEO, "makes_videos": "yes"}],
    )
