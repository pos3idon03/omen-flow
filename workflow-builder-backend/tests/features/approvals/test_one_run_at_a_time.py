"""A conversation has at most one run, whichever process works on it."""

import asyncio
import inspect
import time

import pytest
from arq import Retry
from langgraph.graph import END, START, StateGraph

from app.features.queue import worker
from app.features.workflow import agent_tester, thread_lock, workflow_executor
from app.graph.state import WorkflowState
from app.utils.errors import RunLockLostError, RunLockUnavailableError, ThreadBusyError
from tests.features.approvals.test_stopped_runs import BUSY, SEND, Gate, collect, reached, type_execute, type_job

KEY = "thread_run:t-1"


@pytest.fixture
def store(fake_redis):
    return fake_redis.redis


def other_process(store, seconds: float = 60) -> None:
    """Another process holds the thread."""
    store.store[KEY], store.expiry[KEY] = b"someone else", time.time() + seconds


async def test_the_holder_is_alone_and_frees_the_thread(store):
    async with thread_lock.hold("t-1"):
        assert 0 < store.expiry[KEY] - time.time() <= thread_lock.HOLD_SECONDS
        with pytest.raises(ThreadBusyError):
            async with thread_lock.hold("t-1"):
                raise AssertionError("two runs")
        async with thread_lock.hold("t-2"):
            pass
    assert KEY not in store.store
    async with thread_lock.hold("t-1"):
        pass


async def test_a_living_run_keeps_the_thread(store, monkeypatch):
    monkeypatch.setattr(thread_lock, "RENEW_SECONDS", 0.01)
    async with thread_lock.hold("t-1"):
        store.expiry[KEY] = time.time() + 1
        await asyncio.sleep(0.1)
        assert store.expiry[KEY] - time.time() > thread_lock.HOLD_SECONDS - 5


async def test_a_crashed_run_blocks_for_a_minute_at_most(store):
    assert thread_lock.HOLD_SECONDS <= 60 and thread_lock.RENEW_SECONDS * 3 < thread_lock.HOLD_SECONDS
    other_process(store)
    with pytest.raises(ThreadBusyError):
        async with thread_lock.hold("t-1"):
            pass
    store.expiry[KEY] = time.time() - 1
    async with thread_lock.hold("t-1"):
        pass


async def test_only_the_owner_releases(store):
    async with thread_lock.hold("t-1"):
        other_process(store)
    assert store.store[KEY] == b"someone else"


@pytest.mark.parametrize("how", ["taken", "redis gone"])
async def test_a_run_that_lost_the_thread_is_stopped(run, store, monkeypatch, how):
    """It must not go on next to the run that has the thread now."""
    monkeypatch.setattr(thread_lock, "RENEW_SECONDS", 0.01)
    if how == "redis gone":
        monkeypatch.setattr(thread_lock, "HOLD_SECONDS", 0.2)
    run.plan, run.before["boss"] = [SEND], Gate()
    first = asyncio.create_task(type_execute("go"))
    await reached(run.before["boss"])
    if how == "taken":
        other_process(store)
    else:
        async def down(*a, **k):
            raise ConnectionError("purple elephant")

        monkeypatch.setattr(store, "get", down)
    done, _ = await asyncio.wait({first}, timeout=2)
    assert done, "it went on"
    with pytest.raises(Exception) as caught:
        await first
    assert RunLockLostError().message in str(caught.value)
    run.before["boss"].go.set()
    await asyncio.sleep(0.02)
    assert not (await run.state()).interrupts and run.ran == []


async def test_without_redis_nothing_runs(run, store, client, monkeypatch):
    async def down(*a, **k):
        raise ConnectionError("purple elephant")

    monkeypatch.setattr(store, "set", down)
    run.plan = [SEND]
    with pytest.raises(RunLockUnavailableError):
        await type_execute("go")
    body = {"message": "go", "thread_id": "t-1"}
    r = await client.post("/workflows/wf-1/execute", json=body)
    assert r.status_code == 503 and "elephant" not in r.text
    monkeypatch.setattr(thread_lock.redis_manager, "_redis", None)
    assert (await client.post("/workflows/wf-1/execute", json=body)).status_code == 503
    assert run.texts == []


async def test_the_routes_say_the_run_is_still_working(run, store, client, fake_redis):
    other_process(store)
    answer = {"workflow_id": "wf-1", "input": "approved"}
    start = {"message": "approved", "thread_id": "t-1"}
    for path, body in (
        ("/workflows/wf-1/execute", start), ("/runs/start", {**start, "workflow_id": "wf-1"}),
        ("/threads/t-1/resume", answer), ("/runs/resume", {**answer, "thread_id": "t-1"}),
    ):
        r = await client.post(path, json=body)
        assert (r.status_code, r.json()["detail"]) == (409, BUSY), path
    assert fake_redis.jobs == [] and run.texts == []


@pytest.mark.parametrize("stop", ["stop button", "client gone"])
async def test_cancelling_frees_the_thread(run, store, stop):
    run.plan, run.before["boss"] = [SEND], Gate()
    task = asyncio.create_task(collect(workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")))
    await reached(run.before["boss"])
    if stop == "stop button":
        await workflow_executor.terminate_workflow("t-1")
    else:
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert KEY not in store.store
    run.before.clear()
    assert (await type_execute("again"))["interrupted"]


async def test_a_reader_that_leaves_between_two_events_frees_the_thread(run, store):
    run.plan = [SEND]
    stream = workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")
    await anext(stream)
    assert KEY in store.store
    await stream.aclose()
    assert KEY not in store.store


async def test_a_worker_shutdown_frees_the_thread(run, store):
    run.plan, run.before["agent"] = [SEND], Gate()
    job = asyncio.create_task(type_job("go"))
    await reached(run.before["agent"])
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)
    assert KEY not in store.store


async def test_the_next_message_may_follow_the_last_event_at_once(run, store, fake_redis):
    """The app sends it as soon as it sees ``done`` or ``interrupt``."""
    held = []
    async for event in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1"):
        if '"done"' in event:
            held.append(KEY in store.store)
    run.plan = [SEND]
    async for event in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-2"):
        if '"interrupt"' in event:
            held.append("thread_run:t-2" in store.store)
    assert held == [False, False]


async def test_a_finishing_run_leaves_the_next_one_alone(run, store):
    """The first stream is read to its last event, but not to its end, when the next message comes."""
    first = workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")
    async for event in first:
        if '"done"' in event:
            break
    run.before["agent"] = Gate()
    second = asyncio.create_task(collect(workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")))
    await reached(run.before["agent"])
    await first.aclose()
    assert KEY in store.store
    assert (await workflow_executor.terminate_workflow("t-1"))["terminated"]
    await asyncio.gather(second, return_exceptions=True)
    assert KEY not in store.store


@pytest.mark.parametrize("trouble", ["busy", "redis down"])
async def test_an_approved_resume_waits_for_the_thread(run, fake_db, store, work, slack, slack_channel, monkeypatch, trouble):
    await run.start(SEND)
    row = fake_db.rows("approvals")[0]
    await slack.click(slack_channel, f"{row['id']}|approved")
    with monkeypatch.context() as m:
        if trouble == "busy":
            other_process(store)
        else:
            async def down(*a, **k):
                raise ConnectionError("purple elephant")

            m.setattr(store, "set", down)
        with pytest.raises(Retry) as caught:
            await work()
    assert caught.value.defer_score == worker.RESUME_RETRY_SECONDS * 1000
    assert run.ran == [] and row["status"] == "approved" and "resume_started_at" not in row["metadata"]
    store.store.pop(KEY, None)
    await work(job_try=2, again=True)
    assert run.ran == ["guard_approved:send_mail"]


def test_an_approved_resume_may_wait_as_long_as_a_run_can_last():
    [job] = [f for f in worker.WorkerSettings.functions if getattr(f, "name", "") == "run_user_resume"]
    assert job.max_tries * worker.RESUME_RETRY_SECONDS > job.timeout_s


async def test_a_bot_question_stays_open_while_the_run_works(run, fake_db, store, slack_channel, monkeypatch):
    from app.features.workflow import routing_agent

    sent = []

    async def send(channel, kind, key, text, payload, **k):
        sent.append(text)
        return True

    monkeypatch.setattr(routing_agent.channel_replier, "send_channel_message", send)
    fake_db.seed("pending_interrupts", {
        "channel_id": "chan-sl-1", "sender_key": "k", "workflow_id": "wf-1", "thread_id": "t-1", "resolved": False,
    })
    other_process(store)
    result = await routing_agent._try_resume_interrupt(slack_channel, "chan-sl-1", "slack", "k", "yes", {}, {})
    assert sent == [BUSY] and result["status"] == "refused"
    assert fake_db.rows("pending_interrupts")[0]["resolved"] is False


async def test_a_graph_cannot_run_without_its_thread(run):
    """The shared place every run goes through, so a new way in is safe by default."""
    config = workflow_executor._build_run_config("t-1", {}, "wf-1")
    with pytest.raises(RuntimeError):
        await workflow_executor._run_graph(run.compiled, {"messages": []}, config)
    async with thread_lock.hold("t-1") as held:
        pass
    with pytest.raises(RuntimeError):  # nor with a hold that has ended
        async for _ in held.steps(run.compiled.astream({"messages": []}, config)):
            raise AssertionError("it ran")
    for module in (workflow_executor, agent_tester):
        source = inspect.getsource(module)
        runs = source.count("compiled.astream(") + source.count("compiled.astream_events(")
        assert runs and runs == source.count("held.steps(")
        assert ".ainvoke(" not in source


async def test_an_agent_chat_holds_the_thread_too(run, fake_db, store, monkeypatch):
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": {}})
    builder, gate = StateGraph(WorkflowState), Gate()

    async def step(state):
        await gate()
        return {}

    builder.add_node("agent", step)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    compiled = builder.compile(checkpointer=run.compiled.checkpointer)

    async def node(config):
        return None

    async def graph(node, **kwargs):
        return compiled

    async def nothing(*a, **k):
        return ""

    monkeypatch.setattr(agent_tester, "create_agent_node", node)
    monkeypatch.setattr(agent_tester, "_compile_agent_graph", graph)
    monkeypatch.setattr(agent_tester, "_retrieve_agent_memories_safe", nothing)
    monkeypatch.setattr(agent_tester, "_retrieve_soul_context_safe", nothing)
    first = asyncio.create_task(collect(agent_tester.run_standalone_agent_stream("a-1", "go", "t-1")))
    await reached(gate)
    second = await collect(agent_tester.run_standalone_agent_stream("a-1", "approved", "t-1"))
    assert second == [{"type": "error", "message": BUSY}]
    gate.go.set()
    await first
    assert KEY not in store.store


# -- a Redis that does not answer ---------------------------------------------------------------------------------------

async def silent(*args, **kwargs):
    """A connection that stays open and never answers, as with a paused Redis."""
    await asyncio.Event().wait()


@pytest.fixture
def impatient(monkeypatch):
    monkeypatch.setattr(thread_lock, "CALL_SECONDS", 0.05, raising=False)


async def test_a_silent_redis_stops_the_run_before_its_hold_ends(run, store, monkeypatch, impatient):
    monkeypatch.setattr(thread_lock, "RENEW_SECONDS", 0.05)
    monkeypatch.setattr(thread_lock, "HOLD_SECONDS", 0.6)
    run.plan, run.before["boss"] = [SEND], Gate()
    first = asyncio.create_task(type_execute("go"))
    await reached(run.before["boss"])
    with monkeypatch.context() as m:
        m.setattr(store, "get", silent)  # every script of the lock reads the key first
        done, _ = await asyncio.wait({first}, timeout=2)
        assert done, "it went on"
    assert store.expiry[KEY] > time.time(), "the hold had ended before the run did"
    assert RunLockLostError().message in str(first.exception())
    run.before["boss"].go.set()
    await asyncio.sleep(0.02)
    assert not (await run.state()).interrupts and run.ran == []


def test_the_real_times_leave_room_to_stop():
    """The last renewal that may fail, and its wait, end well before the hold does."""
    assert thread_lock.CALL_SECONDS <= 5
    assert thread_lock.HOLD_SECONDS >= 2 * (thread_lock.RENEW_SECONDS + thread_lock.CALL_SECONDS) + 10


async def test_a_silent_redis_does_not_keep_a_finished_run(run, store, monkeypatch, impatient):
    async with asyncio.timeout(1):
        async with thread_lock.hold("t-1"):
            monkeypatch.setattr(store, "get", silent)
    monkeypatch.undo()
    assert thread_lock._held == {}


async def test_a_silent_redis_refuses_a_new_run(store, monkeypatch, impatient):
    monkeypatch.setattr(store, "set", silent)
    monkeypatch.setattr(store, "exists", silent)
    async with asyncio.timeout(1):
        with pytest.raises(RunLockUnavailableError):
            async with thread_lock.hold("t-1"):
                raise AssertionError("it ran")
        with pytest.raises(RunLockUnavailableError):
            await thread_lock.ensure_free("t-1")


@pytest.mark.parametrize("how", ["cancelled", "no answer"])
async def test_an_unfinished_take_leaves_no_key(store, monkeypatch, impatient, how):
    """Redis stored the key, but this process never learned it."""
    real, stored = store.set, asyncio.Event()

    async def slow(*args, **kwargs):
        await real(*args, **kwargs)
        stored.set()
        await asyncio.Event().wait() if how == "no answer" else await asyncio.sleep(0.02)
        return True

    monkeypatch.setattr(store, "set", slow)

    async def take():
        async with thread_lock.hold("t-1"):
            raise AssertionError("it ran")

    task = asyncio.create_task(take())
    await asyncio.wait_for(stored.wait(), 1)
    assert KEY in store.store
    if how == "cancelled":
        task.cancel()
    await asyncio.wait({task}, timeout=1)
    await asyncio.sleep(0.05)
    assert task.done() and KEY not in store.store and thread_lock._held == {}


async def test_losing_the_thread_stops_steps_while_an_event_is_being_sent(store, monkeypatch):
    """Other steps of the graph work on while the caller is busy with the last event."""
    monkeypatch.setattr(thread_lock, "RENEW_SECONDS", 0.01)
    ended, sending, busy = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def graph():
        try:
            yield 1
            yield 2
        finally:
            ended.set()

    async def caller():
        async with thread_lock.hold("t-1") as held:
            async for _ in held.steps(graph()):
                sending.set()
                await busy.wait()

    task = asyncio.create_task(caller())
    await asyncio.wait_for(sending.wait(), 1)
    other_process(store)
    await asyncio.wait_for(ended.wait(), 1)
    busy.set()
    with pytest.raises(RunLockLostError):
        await task
