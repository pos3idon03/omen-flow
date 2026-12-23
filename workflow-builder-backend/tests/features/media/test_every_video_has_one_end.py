"""Whatever happens beside a video, its result is told once, at its own place, and nobody orders without end."""

import asyncio
import hashlib
import itertools
import logging
import os
import time
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.dal import chat_dal, llm_dal, local_files, video_job_dal
from app.features.channels import answer_sender, channel_replier
from app.features.queue import worker
from app.features.simulator import suite_runner
from app.features.workflow import (
    channel_liaison_flow, deleted_conversations, node_tester, pause_gate, run_origin, thread_lock, video_finisher, video_jobs,
)
from app.features.workflow.agent_text import is_failed_text
from app.features.workflow.run_event_stream import request_cancellation
from app.utils import errors
from app.utils.image_upload import is_paid_already, is_video
from app.utils.model_calls import Caller, node_of
from tests.features.media.openrouter_kit import FLUX_VIDEO
from tests.features.media.test_videos import (  # noqa: F401
    LATER, READY, WF, app, said_in_state, short_wait, turn, videos,
)
from tests.features.media.video_kit import MP4, status

FAILED = "No video was made. The AI provider could not make it. Change the request, or choose another model."
ORDERED = "A video that was already ordered will still be put here."


async def over(app) -> None:  # noqa: F811
    await app.until(lambda: app.jobs() and all(job["status"] in video_job_dal.OVER for job in app.jobs()))


def of(job: dict, **columns) -> dict:
    return {**job, "id": str(uuid.uuid4()), **columns}


# -- 1: sound -----------------------------------------------------------------------------


async def test_a_saved_choice_of_sound_does_not_end_in_an_error(app, videos):  # noqa: F811
    app.config["llm_config"]["media_options"] = {"generate_audio": False, "duration": 6}
    assert is_video((await app.ask())[-1]["response"])
    assert "generate_audio" not in videos.bodies[0] and videos.bodies[0]["duration"] == 6


# -- 2: an order that may have arrived --------------------------------------------------------


@pytest.mark.parametrize("answer", [402, 429])
async def test_no_money_or_no_time_now_is_no_answer_to_an_order_that_may_have_arrived(app, videos, answer):  # noqa: F811
    def lost(request):
        videos.take(request)
        return httpx.ReadTimeout("x")

    videos.orders = [lost, answer, answer, videos.take]
    assert is_video((await app.ask())[-1]["response"])
    assert len(videos.sent("POST")) == 4 and len(videos.made) == 1


# -- 3: equal failures ------------------------------------------------------------------------


@pytest.mark.parametrize("cost", [0, None])
async def test_two_late_failures_in_two_turns_of_an_agent_are_both_told(app, videos, short_wait, cost):  # noqa: F811
    for count in (1, 2):
        videos.checks = [status("in_progress")]
        await app.ask(f"Video {count}")
        videos.checks = [status("failed", cost=cost)]
        await over(app)
        if count == 2:
            break
        await app.finish()
    await app.finish()
    await app.finish()
    assert sum(text.startswith(FAILED) for _, text in app.chat()) == 2 and all(j["told"] for j in app.jobs())


async def test_two_late_failures_in_two_turns_of_a_workflow_are_both_told(app, videos, short_wait, turn, fake_db):  # noqa: F811
    await app.run("r0")
    videos.checks = [status("failed", cost=0)]
    await over(app)
    await app.finish()
    videos.checks = [status("in_progress")]
    await turn()
    await app.run("r1")
    videos.checks = [status("failed", cost=0)]
    await over(app)
    await app.finish()
    await app.finish()
    assert turn.row() == ("exchange", FAILED)
    assert [t["content"] for t in await said_in_state() if t["role"] == "assistant"] == [FAILED, FAILED]


async def test_a_late_failure_after_one_that_the_run_told(app, videos, monkeypatch):  # noqa: F811
    videos.checks = [status("failed", cost=0)]
    await app.run("r0")
    videos.checks = [status("in_progress")]
    monkeypatch.setenv("VIDEO_WAIT_SECONDS", "1")
    await app.run("r1")
    videos.checks = [status("failed", cost=0)]
    await over(app)
    await app.finish()
    await app.finish()
    assert [t["content"] for t in await said_in_state() if t["role"] == "assistant"] == [FAILED, FAILED]


@pytest.mark.parametrize("one", ["failed", "completed"])
async def test_two_late_videos_in_one_turn_are_told_each_once(app, videos, short_wait, turn, fake_db, one):  # noqa: F811
    await turn(message_type="exchange", response=f"{LATER}\n\n{LATER}")
    await app.ask("One", run_id="r1")
    await app.ask("Two", thread="t-2", run_id="r1")
    videos.checks = [status(one, cost=0)]
    await over(app)
    first, second = app.jobs()
    for job in (second, first, second, first):  # in the other order, and as if the worker was killed before it wrote ``told``
        job["told"], job["lease_until"] = False, video_jobs.as_text(video_jobs.now() - timedelta(seconds=1))
        await asyncio.gather(*await video_finisher.take_what_is_due())
        assert job["told"]
    text = turn.row()[1]
    assert LATER not in text
    if one == "failed":
        assert text == f"{FAILED}\n\n{FAILED}"
    else:
        assert text.count(READY) == 2 and all(text.count(j["storage_path"]) == 1 for j in (first, second))


async def test_a_plan_is_told_each_of_two_equal_failures(app, videos, short_wait, fake_db):  # noqa: F811
    for step in (1, 2):
        videos.checks = [status("in_progress")]
        whose = {"run_id": "p1", "plan": {}, "conversation_id": "conv-1", "step_number": step, "agent_name": "Filmer"}
        await app.ask(f"Step {step}", thread=f"ag-{step}", waits_for=whose, app_note="Plan")
    videos.checks = [status("failed", cost=0)]
    await over(app)
    await app.finish()
    await app.finish()
    assert [m["content"] for m in fake_db.rows("deep_agent_messages")] == [FAILED, FAILED]


async def test_a_failure_that_the_run_told_is_not_told_again(app, videos, turn):  # noqa: F811
    await turn()
    videos.checks = [status("failed", cost=0)]
    await app.run()
    before = turn.row()
    await app.finish()
    await app.finish()
    assert turn.row() == before and FAILED in before[1] and len(await said_in_state()) == 2


# -- 4: another key -------------------------------------------------------------------------------


async def new_key(app) -> None:  # noqa: F811
    await llm_dal.update_llm_config(app.config["llm_config"]["config_id"], {"api_key": "sk-new"})


async def test_an_order_is_never_sent_again_with_another_key(app, videos):  # noqa: F811
    async def taken_but_not_answered(request):
        videos.take(request)
        await asyncio.sleep(60)

    videos.orders = [taken_but_not_answered]
    run = asyncio.create_task(app.ask())
    await app.until(lambda: videos.made)
    await app.kill(run)
    assert app.jobs()[0]["key_fingerprint"] == hashlib.sha256(b"Bearer sk-own").hexdigest()[:16]
    await new_key(app)
    videos.orders = [videos.take]
    await app.finish()
    assert len(videos.sent("POST")) == 1 and app.jobs()[0]["status"] == "lost"
    assert app.chat()[-1][1] == "No video was made. " + errors.VIDEO_LATE


async def test_a_video_that_is_being_made_is_asked_for_with_another_key(app, videos):  # noqa: F811
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    await new_key(app)
    videos.checks = [401]
    await app.finish()
    assert "took the order, but does not give the video" in app.chat()[-1][1] and is_paid_already(app.chat()[-1][1])
    assert videos.sent("GET")[-1].headers["authorization"] == "Bearer sk-new"


# -- 5: how many may be open ---------------------------------------------------------------------------


TOO_MANY = "No video was made. {} videos are still being made. Please wait until one of them is ready, and then ask again."


def of_other_runs(app, count: int) -> list[dict]:  # noqa: F811
    """As the first job, each ordered by a run of its own."""
    first = app.jobs()[0]
    return [of(first, caller={**first["caller"], "run_id": uuid.uuid4().hex}) for _ in range(count)]


@pytest.mark.parametrize("user", ["u-1", None])
async def test_a_person_has_only_so_many_videos_at_work(app, videos, short_wait, fake_db, user):  # noqa: F811
    monkeyed = {"requester_user_id": user} if user else {}
    await app.ask(**monkeyed)
    one, two, ready = of_other_runs(app, 3)
    fake_db.rows("video_jobs").extend([one, two, {**ready, "status": "stored", "request": None, "storage_path": "x"}])
    text = (await app.ask("Another", **monkeyed))[-1]["response"]
    assert text == TOO_MANY.format(3)
    assert is_failed_text(text) and not is_paid_already(text) and len(videos.made) == 1 and len(app.jobs()) == 4
    fake_db.rows("video_jobs")[1] |= {"user_id": "u-2", "thread_id": "t-9"}
    await app.ask("Another", **monkeyed)
    assert len(videos.made) == 2


async def test_a_video_that_takes_too_long_keeps_nobody_from_another(app, videos, short_wait, fake_db):  # noqa: F811
    await app.ask(requester_user_id="u-1")
    fake_db.rows("video_jobs").extend(of_other_runs(app, 2))
    for job, minutes in zip(app.jobs(), (121, 119, 119), strict=True):
        job["created_at"] = video_jobs.as_text(video_jobs.now() - timedelta(minutes=minutes))
    await app.ask("Another", requester_user_id="u-1")
    assert len(videos.made) == 2
    assert (await app.ask("One more", requester_user_id="u-1"))[-1]["response"] == TOO_MANY.format(3)
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: app.jobs()[0]["status"] == "stored")


async def test_steps_of_one_run_at_the_same_time_do_not_count(app, videos, short_wait, turn, monkeypatch):  # noqa: F811
    await turn()
    await films(app, monkeypatch, 4, nothing, at_once=True)
    await app.run()
    await app.until(lambda: len(videos.made) == 4)


async def test_nor_do_the_steps_of_one_plan(app, videos, short_wait):  # noqa: F811
    async def step(number: int, plan_run: str = "p1") -> str:
        whose = {"run_id": plan_run, "plan": {}, "conversation_id": "conv-1", "step_number": number, "agent_name": "Filmer"}
        events = await app.ask(
            f"Step {number}", thread=f"ag-{plan_run}-{number}", waits_for=whose, app_note="Plan", requester_user_id="u-1",
        )
        return events[-1]["response"]

    assert [await step(number) for number in range(4)] == [LATER] * 4 and len(videos.made) == 4
    assert await step(1, "p2") == TOO_MANY.format(4)


SLACK = {"slack_channel": "C1", "slack_user_id": "U1", "ts": "1.1"}


@pytest.mark.parametrize(("kind", "ann", "again", "ben"), [
    # The same person in another thread of Slack, and two people of one group.
    ("slack", SLACK | {"thread_ts": "1.1"}, SLACK | {"thread_ts": "2.2"}, SLACK | {"thread_ts": "1.1", "slack_user_id": "U2"}),
    ("telegram", *({"chat_id": -5, "chat_type": "group", "from_id": who} for who in (1, 1, 2))),
])
async def test_a_sender_of_a_shared_bot_is_one_person(app, videos, short_wait, monkeypatch, kind, ann, again, ben):  # noqa: F811
    monkeypatch.setenv("VIDEO_OPEN_PER_USER", "1")

    async def quiet(*args, **kwargs):
        return True

    monkeypatch.setattr(channel_replier, "send_channel_message", quiet)
    monkeypatch.setattr(channel_replier, "send_channel_file", quiet)

    async def write(payload: dict, channel: str = "bot-1") -> int:
        """How many videos are ordered after this message."""
        sender = channel_replier.extract_sender_key(kind, payload)
        await channel_liaison_flow._execute_selected({"id": channel}, channel, kind, sender, WF, payload, None)
        return len(videos.made)

    assert [await write(ann), await write(again), await write(ben), await write(ann, "bot-2")] == [1, 1, 2, 3]
    assert len({job["thread_id"] for job in app.jobs()}) == 3 and not any(job["user_id"] for job in app.jobs())


async def test_the_number_is_a_setting_and_a_step_that_begins_again_passes(app, videos, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VIDEO_OPEN_PER_USER", "1")
    videos.checks = [status("in_progress")]

    async def step():
        with video_jobs.works_for({"thread_id": "t-9"}):
            return await video_jobs.OpenRouterVideoModel(
                FLUX_VIDEO, api_key="sk-own", api_base=None, config_id="", options=lambda: asyncio.sleep(0, {}),
            ).ainvoke([video_jobs_message("A cat")])

    async with thread_lock.hold("t-9", run_id="r9"):
        first = asyncio.create_task(step())
        await app.until(lambda: videos.sent("GET"))
        await app.kill(first)
        videos.checks = [status("completed", cost=0.5)]
        assert (await step()).additional_kwargs["video"]
    assert len(videos.made) == 1


def video_jobs_message(text: str):
    from langchain_core.messages import HumanMessage

    return HumanMessage(text)


# -- 7: a channel whose run was cut off ---------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    texts = []

    async def send(origin, text):
        texts.append(text)

    monkeypatch.setattr(run_origin, "send_late", send)
    return texts


async def nothing(state):
    return {}


async def fails(state):
    raise RuntimeError("x")


async def films(app, monkeypatch, count, last, at_once=False):  # noqa: F811
    """The workflow makes so many videos, and then comes ``last``."""
    from langgraph.graph import END, START, StateGraph

    from app.features.workflow import workflow_executor
    from app.graph.nodes.agent_node import create_agent_node
    from app.graph.state import WorkflowState

    graph = StateGraph(WorkflowState)
    names = [f"film{number}" for number in range(count)]
    for name in names:
        film = await create_agent_node({**app.config, "node_name": name})
        graph.add_node(name, node_of(Caller("node", name, name, "agent"), film))
    graph.add_node("then", last)
    if at_once:
        for name in names:
            graph.add_edge(START, name)
        graph.add_edge(names, "then")
    else:
        for before, after in itertools.pairwise([START, *names, "then"]):
            graph.add_edge(before, after)
    graph.add_edge("then", END)
    compiled = graph.compile(checkpointer=app.saver)

    async def get_compiled(workflow_id):
        return compiled, {"id": workflow_id, "name": "Films", "nodes": [], "pii_guard_config": None}

    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_compiled)
    return compiled


def from_a_channel(app) -> None:  # noqa: F811
    for job in app.jobs():
        job["caller"]["origin"] = {"thread_id": "t-1", "channel_id": "c"}


async def test_a_channel_gets_the_video_of_a_run_that_was_cut_off_after_it(app, videos, sent, monkeypatch):  # noqa: F811
    async def slow(state):
        await asyncio.sleep(60)

    compiled = await films(app, monkeypatch, 1, slow)
    run = asyncio.create_task(app.run())

    async def is_at_second():
        return (await compiled.aget_state({"configurable": {"thread_id": "t-1"}})).next == ("then",)

    async with asyncio.timeout(5):
        while not await is_at_second():
            await asyncio.sleep(0.005)
    from_a_channel(app)
    async with asyncio.timeout(5):
        await app.finish()
        assert sent == [], "it still runs"
        await app.kill(run)
    assert await pause_gate.has_steps_left("t-1")
    await app.finish()
    await app.finish()
    assert len(sent) == 1 and sent[0].startswith(READY)


async def test_a_run_that_came_to_its_end_has_told_it(app, videos, sent, monkeypatch):  # noqa: F811
    await films(app, monkeypatch, 1, nothing)
    await app.run()
    from_a_channel(app)
    assert not await pause_gate.has_steps_left("t-1")
    await app.finish()
    assert sent == [] and app.jobs()[0]["told"]


async def test_a_run_that_waits_for_an_approval_was_not_cut_off(app, videos, sent, monkeypatch):  # noqa: F811
    from langgraph.types import interrupt

    async def ask(state):
        interrupt({"type": "human", "prompt": "Good?"})
        return {}

    await films(app, monkeypatch, 1, ask)
    await app.run()
    from_a_channel(app)
    await app.finish()
    assert sent == [] and not app.jobs()[0]["told"], "the run goes on, and tells it"


async def look_at(*jobs: dict) -> None:
    """The finisher comes to these, in this order."""
    for job in jobs:
        job["lease_until"] = video_jobs.as_text(video_jobs.now() - timedelta(seconds=1))
        await asyncio.gather(*await video_finisher.take_what_is_due())


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("stopped", [False, True])
async def test_a_run_that_was_cut_off_after_two_videos_shows_both(app, videos, turn, monkeypatch, order, stopped):  # noqa: F811
    async def slow(state):
        await asyncio.sleep(60)

    await turn()
    compiled = await films(app, monkeypatch, 2, slow if stopped else fails)
    run = asyncio.create_task(app.run())
    if stopped:
        async with asyncio.timeout(5):
            while (await compiled.aget_state({"configurable": {"thread_id": "t-1"}})).next != ("then",):
                await asyncio.sleep(0.005)
        await request_cancellation("r1")
    await run
    assert turn.row()[0] == ("terminated" if stopped else "error")
    for job in app.jobs():
        job["lease_until"] = video_jobs.as_text(video_jobs.now() + timedelta(minutes=5))
    await look_at(*app.jobs()[::order])
    for job in app.jobs():
        job["told"] = False  # as if the worker was killed before it wrote that
    await look_at(*app.jobs())
    text = turn.row()[1]
    assert text.count(READY) == 2 and all(text.count(job["storage_path"]) == 1 and job["told"] for job in app.jobs())


@pytest.mark.parametrize("order", [1, -1])
async def test_one_in_time_and_one_late_are_each_shown_once(app, videos, short_wait, turn, monkeypatch, fake_db, order):  # noqa: F811
    await turn()
    videos.checks = [status("completed", cost=0.5), status("in_progress")]
    await films(app, monkeypatch, 2, nothing)
    await app.run()
    early, late = app.jobs()
    assert (early["status"], late["status"], turn.row()[0]) == ("stored", "making", "exchange")
    link = (await said_in_state())[1]["content"]
    fake_db.rows("chat_messages")[0]["response"] = f"{link}\n\n{LATER}"  # an answer with what both have said
    videos.checks = [status("completed", cost=0.5)]
    await over(app)
    for job in (early, late):
        job["lease_until"] = video_jobs.as_text(video_jobs.now() + timedelta(minutes=5))
    await look_at(*(early, late)[::order])
    early["told"] = late["told"] = False
    await look_at(late, early)
    text = turn.row()[1]
    assert all(text.count(job["storage_path"]) == 1 for job in (early, late)) and LATER not in text


# -- 8: the places of the finisher -------------------------------------------------------------------------------


async def test_slow_videos_do_not_keep_a_ready_one_from_being_told(app, videos, short_wait, fake_db):  # noqa: F811
    await app.ask()
    videos.checks = [status("completed", cost=0.5)]
    await over(app)
    ready = app.jobs()[0]
    videos.checks = [status("in_progress")]
    old = video_jobs.as_text(video_jobs.now() - timedelta(minutes=9))
    fake_db.rows("video_jobs").extend(
        of(ready, status="making", request={}, storage_path=None, provider_job_id="job-1", lease_until=old) for _ in range(30)
    )
    ready["lease_until"] = video_jobs.as_text(video_jobs.now() + timedelta(minutes=1))
    await video_finisher.take_what_is_due()
    assert len(video_finisher._at_work) == 20, "every place is taken"
    ready["lease_until"] = video_jobs.as_text(video_jobs.now() - timedelta(minutes=1))
    await video_finisher.take_what_is_due()
    await app.until(lambda: ready["told"])
    assert len(video_finisher._at_work) == 20


async def test_a_provider_that_is_down_does_not_fill_the_log(app, videos, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    videos.checks = [503] * 30 + [429] * 30 + [status("completed", cost=0.5)]
    videos.orders = [503] * 20 + [videos.take]
    await app.ask()
    lines = [r.getMessage() for r in caplog.records if r.name == video_jobs.__name__]
    assert len(videos.sent("GET")) > 60 and len(lines) <= 4, lines


# -- 9: tests have no conversation ------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["agent", "workflow", "step"])
async def test_nothing_is_written_for_a_test(app, videos, short_wait, fake_db, monkeypatch, way):  # noqa: F811
    async def manifest(workflow_id):
        return {
            "id": WF, "name": "Films",
            "nodes": [
                {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
                {"id": "n1", "node_type": "agent", "name": "Filmer", "workflow_id": WF, "config": app.config},
            ],
            "edges": [{"id": "e1", "source_id": "s", "target_id": "n1"}, {"id": "e2", "source_id": "n1", "target_id": "e"}],
        }

    monkeypatch.setattr("app.features.workflow.workflow_manager.get_manifest", manifest)
    if way == "step":
        fake_db.seed("nodes", {"id": "n1", "node_type": "agent", "name": "Filmer", "config": app.config})
        said = [line async for line in node_tester.run_agent_node_test_stream("n1", "A cat")][-1]
    else:
        said = str(await (suite_runner._invoke_agent_dry_run("a-1", "A cat") if way == "agent"
                          else suite_runner._invoke_workflow_dry_run(WF, "A cat")))
    assert "no conversation to put it in later" in said and LATER not in said
    videos.checks = [status("completed", cost=0.5)]
    await over(app)
    thread = app.jobs()[0]["thread_id"]
    before = await said_in_state(thread)
    await app.finish()
    assert app.jobs()[0]["told"] and app.chat() == [] and await said_in_state(thread) == before


@pytest.mark.parametrize("way", ["agent", "workflow", "step"])
async def test_the_videos_of_a_test_count_for_whoever_tests(app, videos, short_wait, fake_db, monkeypatch, client, way):  # noqa: F811
    async def manifest(workflow_id):
        return {
            "id": WF, "name": "Films",
            "nodes": [
                {"id": "s", "node_type": "start"}, {"id": "e", "node_type": "end"},
                {"id": "n1", "node_type": "agent", "name": "Filmer", "workflow_id": WF, "config": app.config},
            ],
            "edges": [{"id": "e1", "source_id": "s", "target_id": "n1"}, {"id": "e2", "source_id": "n1", "target_id": "e"}],
        }

    states, works_for = [], video_jobs.works_for

    def seen(state):
        states.append(state)
        return works_for(state)

    monkeypatch.setattr(video_jobs, "works_for", seen)
    monkeypatch.setattr("app.features.workflow.workflow_manager.get_manifest", manifest)
    monkeypatch.setenv("VIDEO_OPEN_PER_USER", "1")
    fake_db.seed("nodes", {"id": "n1", "node_type": "agent", "name": "Filmer", "config": app.config})
    fake_db.seed("simulator_test_suites", {
        "id": "s-1", "name": "S", "entity_type": way, "entity_id": "a-1" if way == "agent" else WF,
        "scenarios": [{"input_message": "A cat"}], "evaluators": [], "settings": {"run_static_analysis": False},
    })
    url, body = (f"/workflows/{WF}/nodes/n1/test/stream", {"message": "A cat"}) if way == "step" else ("/simulator/suites/s-1/run", {})
    said = (await client.post(url, json=body)).text + str(fake_db.tables.get("simulator_runs"))
    assert "no conversation to put it in later" in said
    [job] = app.jobs()
    said = (await client.post(url, json=body)).text + str(fake_db.tables.get("simulator_runs"))
    assert job["user_id"] and "A video is still being made" in said and len(videos.made) == 1
    assert (await app.ask("Another", requester_user_id=job["user_id"]))[-1]["response"].startswith("No video was made. A video is")
    assert [bool(state.get("requester_user_id")) for state in states] == [False, False, True], "the test gets none of their files, accounts and approvals"
    before = (app.chat(), await said_in_state(job["thread_id"]), fake_db.rows("conversation_owners"))
    videos.checks = [status("completed", cost=0.5)]
    await over(app)
    await app.finish()
    assert (app.chat(), await said_in_state(job["thread_id"]), fake_db.rows("conversation_owners")) == before and app.jobs()[0]["told"]


# -- 10: a turn that is gone ---------------------------------------------------------------------------------------------


async def test_the_video_of_a_deleted_turn_is_not_stored_or_told(app, videos, short_wait, turn, fake_db):  # noqa: F811
    await turn()
    await app.run()
    fake_db.tables["chat_messages"] = []
    videos.checks = [status("completed", cost=0.5)]
    await app.until(lambda: not app.jobs())
    assert app.costs() == [("flux-3-1-video", 0.5)] and (await said_in_state())[-1]["content"] == LATER


async def test_a_database_that_does_not_answer_deletes_nothing(app, videos, short_wait, turn, monkeypatch):  # noqa: F811
    await turn()
    await app.run()

    async def down(*args):
        raise RuntimeError("secret")

    with monkeypatch.context() as during:
        during.setattr(chat_dal, "get_message", down)
        videos.checks = [status("completed", cost=0.5)]
        await app.until(lambda: app.costs())
        await app.finish()
        assert len(app.jobs()) == 1 and not app.jobs()[0]["told"]
    await app.finish()
    assert turn.row()[1].startswith(READY) and app.costs() == [("flux-3-1-video", 0.5)]


@pytest.mark.parametrize("breaks", [False, True])
@pytest.mark.parametrize("way", ["agent", "workflow"])
async def test_what_is_written_during_the_deletion_goes_too(app, videos, short_wait, fake_db, monkeypatch, way, breaks):  # noqa: F811
    await (app.ask() if way == "agent" else app.run())
    videos.checks = [status("completed", cost=0.5)]
    await over(app)
    write = video_finisher._text_for

    async def deleted_meanwhile(job):
        text = await write(job)
        await deleted_conversations.forget("t-1")
        return text

    monkeypatch.setattr(video_finisher, "_text_for", deleted_meanwhile)
    if breaks:
        async def down(*args):
            raise RuntimeError("x")

        monkeypatch.setattr(video_finisher, "_to_row", down)
    await app.finish(1)
    assert app.jobs() == [] and app.chat() == [] and await pause_gate.state_of("t-1") == {}


# -- 11: old ones --------------------------------------------------------------------------------------------------------------


async def test_old_ones_that_are_over_are_removed(app, videos, fake_db):  # noqa: F811
    await app.ask()
    await app.finish()
    told = app.jobs()[0]
    long_ago = video_jobs.as_text(video_jobs.now() - run_origin.KEEP - timedelta(hours=1))
    at_work = of(told, created_at=long_ago, told=False, status="making", request={}, provider_job_id="j")
    fake_db.rows("video_jobs").extend([of(told, created_at=long_ago), of(told, created_at=long_ago, told=False), at_work])
    await run_origin.remove_old_origins()
    assert [j["id"] for j in app.jobs()] == [told["id"], at_work["id"]], "nobody may have answered the question it waits for"


# -- 12: files on their way ------------------------------------------------------------------------------------------------------


async def test_only_three_videos_are_fetched_at_once(app, videos, short_wait, monkeypatch):  # noqa: F811
    monkeypatch.setattr(video_jobs, "_fetching", asyncio.Semaphore(3))
    monkeypatch.setenv("VIDEO_OPEN_PER_USER", "9")
    now, most = 0, 0

    async def slow(request):
        nonlocal now, most
        now, most = now + 1, max(most, now + 1)
        await asyncio.sleep(0.02)
        now -= 1
        return MP4

    videos.fetches = [slow]
    videos.checks = [status("completed", cost=0.5)]
    await asyncio.gather(*(app.ask(f"Cat {i}", thread=f"t-{i}") for i in range(7)))
    await over(app)
    assert most == 3 and {j["status"] for j in app.jobs()} == {"stored"}


async def test_a_disk_that_fills_up_ends_the_download(app, videos, monkeypatch):  # noqa: F811
    free = iter([1 << 40, 1 << 40])
    monkeypatch.setattr(local_files.shutil, "disk_usage", lambda folder: SimpleNamespace(free=next(free, 1 << 29)))
    videos.fetches = [b"\x00\x00\x00\x18ftypisom" + b"v" * (4 << 20)]
    text = (await app.ask())[-1]["response"]
    assert text == errors.VIDEO_NOT_STORED and list(videos.folder.glob("omen-video-*")) == []


async def test_the_worker_removes_what_a_killed_one_left(app, videos, monkeypatch):  # noqa: F811
    old, new, other = (videos.folder / name for name in ("omen-video-a.mp4", "omen-video-b.mp4", "other.mp4"))
    for file in (old, new, other):
        file.write_bytes(b"x")
    for file in (old, other):
        os.utime(file, (time.time() - 7200,) * 2)
    video_finisher.start()
    assert (old.exists(), new.exists(), other.exists()) == (False, True, True)


# -- 13: after Stop -----------------------------------------------------------------------------------------------------------------


async def test_a_stop_says_that_the_video_still_comes(app, videos, turn):  # noqa: F811
    await turn()
    videos.checks = [status("in_progress")]
    run = await app.begin(app.run())
    await request_cancellation("r1")
    await run
    assert turn.row()[0] == "terminated" and turn.row()[1].endswith(f" {ORDERED}")


async def test_a_stop_says_it_once_when_it_is_saved_again(app, videos, turn, monkeypatch):  # noqa: F811
    await turn()
    videos.checks = [status("in_progress")]
    run, update, broken = await app.begin(app.run()), chat_dal.update_message, [True]

    async def fails_once(*args, **kwargs):
        if broken:
            broken.pop()
            raise RuntimeError("idle connection")
        return await update(*args, **kwargs)

    monkeypatch.setattr(chat_dal, "update_message", fails_once)
    await request_cancellation("r1")
    await run
    assert not broken and turn.row()[1].count(ORDERED) == 1


async def test_a_stop_without_a_video_does_not(app, videos, turn):  # noqa: F811
    await turn()
    videos.orders = [httpx.ConnectError("x")]
    run = asyncio.create_task(app.run())
    video_jobs.ORDER_WAITS = (0.2,) * 50  # put back by the fixture
    await app.until(lambda: videos.asked)
    await request_cancellation("r1")
    await run
    assert turn.row()[0] == "terminated" and ORDERED not in turn.row()[1]


# -- 14: odd answers of the provider ---------------------------------------------------------------------------------------------------


async def test_an_address_that_nobody_can_ask_at(app, videos, save):  # noqa: F811
    videos.polling_url = "https://openrouter.ai/api/v1/\x01/videos/job-1"
    assert is_video((await app.ask())[-1]["response"])
    app.config["llm_config"]["config_id"] = await save(FLUX_VIDEO, "video", base_url="https://proxy.example:99x/v1")
    assert (await app.ask())[-1]["response"].startswith("No video was made. ")


async def test_an_old_video_is_given_up_without_another_question(app, videos):  # noqa: F811
    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    app.jobs()[0]["created_at"] = video_jobs.as_text(video_jobs.now() - timedelta(hours=25))
    videos.asked.clear()
    await app.finish()
    assert app.jobs()[0]["status"] == "lost" and videos.asked == []


async def test_a_cost_that_the_table_cannot_hold_is_not_known(app, videos):  # noqa: F811
    videos.checks = [status("completed", cost=1_000_000)]
    assert is_video((await app.ask())[-1]["response"])
    assert app.jobs()[0]["cost_usd"] is None


# -- 15: the worker ----------------------------------------------------------------------------------------------------------------------


async def test_the_worker_starts_the_finisher(app, videos, monkeypatch, fake_redis):  # noqa: F811
    from app.dal.database import db_manager
    from app.features.queue import redis_pool

    videos.checks = [status("in_progress")]
    run = await app.begin(app.ask())
    await app.kill(run)
    videos.checks = [status("completed", cost=0.5)]
    monkeypatch.setattr(video_finisher, "LOOK_SECONDS", 0.01)

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(db_manager, "connect", nothing)
    monkeypatch.setattr(redis_pool.redis_manager, "connect", nothing)
    monkeypatch.setattr(redis_pool, "outlive_lost_connections", lambda pool: None)
    monkeypatch.setattr(worker, "_free_jobs_of_a_killed_worker", nothing)
    monkeypatch.setattr(pause_gate, "check_library", nothing)
    await worker.startup({"redis": None})
    await app.until(lambda: app.jobs()[0]["told"])


def test_the_settings_are_told():
    readme = (Path(__file__).parents[4] / "deploy/README.md").read_text()
    assert "`VIDEO_WAIT_SECONDS` (default 1200)" in readme and "`VIDEO_OPEN_PER_USER` (default 3)" in readme


# -- 16: one list of sentences --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "failed", "paid"), [
    (errors.NO_IMAGE + "x", True, False), (errors.NO_IMAGE + errors.IMAGE_LATE, True, True),
    (errors.NO_IMAGE + errors.IMAGE_UNUSABLE, True, True), (f"Here.\n\n{errors.IMAGE_NOT_STORED}", False, True),
    (errors.NO_VIDEO + "x", True, False), (errors.NO_VIDEO + errors.VIDEO_LATE, True, True),
    (errors.NO_VIDEO + errors.VIDEO_UNUSABLE, True, True), (errors.VIDEO_NOT_STORED, True, True), (errors.VIDEO_LATER, True, True),
    (errors.VIDEO_NOT_IN_TEST, True, True), ("[Generated video](https://a.example/storage/v1/object/sign/a/b.mp4?token=t)", False, True),
    ("Here is a cat.", False, False),
])
def test_what_is_no_answer_and_what_may_be_paid(text, failed, paid):
    assert (is_failed_text(text), is_paid_already(text)) == (failed, paid)


def test_every_video_and_image_is_a_file_of_its_own():
    for kind in ("image", "video"):
        paths = [f"agent-outputs/t-1/{kind}/{digit * 32}_generated.mp4" for digit in "ab"]
        assert len({answer_sender.key_of(path) for path in paths}) == 2
