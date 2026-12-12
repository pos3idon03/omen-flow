"""Stop, a worker shutdown and a lost reader end a run at once, and no question or answer is lost with it."""

import asyncio
import gc
import json

import pytest
from langgraph.graph import END, START, StateGraph

from app.dal import approval_dal
from app.features.agents import deep_agent_orchestrator
from app.features.approvals import approval_manager, approval_resume
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.workflow import agent_tester, run_event_stream, thread_lock, workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.graph.state import WorkflowState
from app.utils.errors import ReviewerRequiredError
from tests.features.approvals.test_stopped_runs import SEND, Gate, collect, reached, type_execute, type_job, type_stream

KEY = "thread_run:t-1"


@pytest.fixture
def rows(fake_db):
    return lambda: fake_db.rows("approvals")


@pytest.fixture
def events(fake_redis):
    return lambda run_id="r1": [e["type"] for e in fake_redis.events(run_id)]


def job(job_try: int = 1, text: str = "go"):
    return worker.run_user_workflow({"job_try": job_try}, "r1", "wf-1", text, "t-1")


def slow(monkeypatch, where, name: str) -> Gate:
    """``where.name`` waits for the gate, once, and then does its work."""
    gate, real = Gate(), getattr(where, name)

    async def wait(*args, **kwargs):
        if not gate.reached.is_set():
            await gate()
        return await real(*args, **kwargs)

    monkeypatch.setattr(where, name, wait)
    return gate


async def ended(task: asyncio.Task):
    """The result, within two seconds. It only looks: ``wait_for`` would end the task by cancelling it."""
    done, _ = await asyncio.wait({task}, timeout=2)
    assert done, "still running"
    return task.result()


async def shut_down(task: asyncio.Task) -> None:
    """What arq does to its jobs: it cancels each once, and runs it again if that comes back."""
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await ended(task)


# -- Stop ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("step", ["agent", "boss"])
async def test_stop_ends_the_step_and_the_next_message_is_accepted(run, rows, events, client, step):
    run.plan, run.before[step] = [SEND], Gate()
    gate, errors = run.before[step], []
    asyncio.get_running_loop().set_exception_handler(lambda loop, context: errors.append(context["message"]))
    task = asyncio.create_task(job())
    await reached(gate)
    assert (await client.post("/runs/r1/terminate")).json()["terminated"]
    assert (await ended(task))["status"] == "terminated"  # the step itself never ends
    run.before.clear()
    run.texts.clear()
    assert (await type_execute("something else"))["interrupted"]
    assert run.texts[0] == "something else" and len(rows()) == 1
    assert events().count("terminated") == 1 and events()[-1] == "terminated"
    del task
    gc.collect()
    await asyncio.sleep(0.02)
    assert errors == []


async def test_stop_while_an_event_is_sent_closes_the_graph_once(run, monkeypatch):
    """The graph waits between two events then, with another step at work."""
    run.plan, gate, errors = [SEND], Gate(), []
    asyncio.get_running_loop().set_exception_handler(lambda loop, context: errors.append(context["message"]))
    real, graph = activity_manager.log_event, []

    async def log(**fields):
        if fields.get("event_type") == "stream_chunk":
            await gate()
        await real(**fields)

    steps = thread_lock.Hold.steps

    def watched(self, events):
        graph.append(events)
        return steps(self, events)

    monkeypatch.setattr(activity_manager, "log_event", log)
    monkeypatch.setattr(thread_lock.Hold, "steps", watched)
    task = asyncio.create_task(job())
    await reached(gate)
    await request_cancellation("r1")
    assert (await ended(task))["status"] == "terminated"
    assert graph[0].ag_frame is None, "the graph is still open"
    del task
    gc.collect()
    await asyncio.sleep(0.02)
    assert errors == []


async def test_work_that_ends_just_as_it_is_stopped_keeps_its_result(fake_redis):
    began = asyncio.Event()

    async def work():
        began.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return "done"

    task = asyncio.create_task(run_event_stream.run_until_stopped("r1", work()))
    await began.wait()
    await request_cancellation("r1")
    assert await ended(task) == "done"


async def test_stop_works_while_the_run_is_being_prepared(run, events, monkeypatch):
    gate = slow(monkeypatch, workflow_executor, "retrieve_soul_context")
    task = asyncio.create_task(job())
    await reached(gate)
    await request_cancellation("r1")
    assert (await ended(task))["status"] == "terminated"
    await type_execute("again")
    assert run.texts == ["again"] and events()[-1] == "terminated"


async def test_stop_before_the_job_began_runs_nothing(run, events):
    await request_cancellation("r1")
    assert (await job())["status"] == "terminated"
    assert run.texts == [] and events() == ["terminated"]


async def test_a_question_that_was_asked_stays_after_stop(run, rows, events, monkeypatch):
    run.plan, gate = [SEND], slow(monkeypatch, approval_manager, "create_approval")
    task = asyncio.create_task(job())
    await reached(gate)
    await request_cancellation("r1")
    await asyncio.sleep(0.7)
    gate.go.set()
    assert (await ended(task))["status"] == "interrupted"
    assert [r["status"] for r in rows()] == ["pending"]
    assert events()[-1] == "interrupt" and "terminated" not in events()


async def test_stop_before_an_approved_answer_is_taken_asks_again(run, rows, work, slack, slack_channel, monkeypatch):
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    gate = slow(monkeypatch, approval_resume, "mark_started")
    task = asyncio.create_task(work())
    await reached(gate)
    await request_cancellation(approval_resume.run_id_of(rows()[0]))
    await ended(task)
    assert [r["status"] for r in rows()] == ["approved", "pending"] and run.ran == []
    assert await approval_resume.requeue_lost_resumes() == 0
    await slack.click(slack_channel, f"{rows()[1]['id']}|rejected")
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


# -- Stop for a plan of agents ---------------------------------------------------------------------------------------------

PLAN = {"steps": [{"step_number": n, "agent_id": "a-1", "agent_name": "A", "description": f"do {n}"} for n in (1, 2)]}


@pytest.fixture
def plan(run, fake_db, monkeypatch):
    """A plan of two steps whose agent, a real graph, waits at a gate. Returns the gate and what ran."""
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": {}})
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "executing"})
    gate, ran, builder = Gate(), [], StateGraph(WorkflowState)

    async def step(state):
        ran.append(state["messages"][-1].content)
        await gate()
        return {}

    builder.add_node("agent", step)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    compiled = builder.compile(checkpointer=run.compiled.checkpointer)

    async def give(*args, **kwargs):
        return compiled

    async def nothing(*args, **kwargs):
        return ""

    async def no_model():
        raise RuntimeError("none")

    monkeypatch.setattr(agent_tester, "create_agent_node", nothing)
    monkeypatch.setattr(agent_tester, "_compile_agent_graph", give)
    monkeypatch.setattr(agent_tester, "_retrieve_agent_memories_safe", nothing)
    monkeypatch.setattr(agent_tester, "_retrieve_soul_context_safe", nothing)
    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    return gate, ran


@pytest.mark.parametrize("resumed", [False, True])
async def test_stop_ends_the_running_step_of_a_plan(plan, client, fake_db, fake_redis, events, resumed):
    gate, ran = plan
    args = ("r2", PLAN, "conv-1", "u", "intent")
    start = worker.run_deep_agent_resume({}, *args, 1, "yes") if resumed else worker.run_deep_agent_execute({}, *args)
    task = asyncio.create_task(start)
    await reached(gate)
    assert (await client.post("/deep-agent/runs/r2/terminate")).json()["terminated"]
    assert (await ended(task))["status"] == "terminated"
    assert len(ran) == 1 and events("r2") == ["step_start", "terminated"]
    assert not [k for k in fake_redis.redis.store if k.startswith("thread_run:")]
    assert fake_db.rows("deep_agent_conversations")[0]["status"] == "failed"
    assert fake_db.rows("logger_activity")[-1]["event_type"] == "workflow_terminated"


async def test_a_shutdown_ends_a_plan_and_the_retry_repeats_no_step(plan, fake_db, fake_redis, events):
    gate, ran = plan
    args = ("r2", PLAN, "conv-1", "u", "intent")
    task = asyncio.create_task(worker.run_deep_agent_execute({"job_try": 1}, *args))
    await reached(gate)
    await shut_down(task)
    assert len(ran) == 1 and events("r2") == ["step_start"]
    gate.go.set()
    for expected in ("restarted", "already_finished"):
        assert await worker.run_deep_agent_execute({"job_try": 2}, *args) == {"status": expected}
    assert len(ran) == 1 and events("r2") == ["step_start", "error"]
    assert fake_redis.events("r2")[-1]["content"] == worker.RESTARTED_MESSAGE
    assert fake_db.rows("deep_agent_conversations")[0]["status"] == "failed"


async def test_a_plan_that_had_not_begun_runs_on_the_retry(plan):
    gate, ran = plan
    gate.go.set()
    result = await worker.run_deep_agent_execute({"job_try": 2}, "r2", PLAN, "conv-1", "u", "intent")
    assert result["status"] == "completed" and len(ran) == 2


@pytest.mark.parametrize("resumed", [False, True])
async def test_a_plan_that_takes_too_long_says_so(plan, fake_db, fake_redis, monkeypatch, resumed):
    monkeypatch.setattr(worker, "_DEEP_AGENT_LIMIT", 0.1)
    args = ("r2", PLAN, "conv-1", "u", "intent")
    start = worker.run_deep_agent_resume({}, *args, 1, "yes") if resumed else worker.run_deep_agent_execute({}, *args)
    assert (await ended(asyncio.create_task(start)))["status"] == "error"
    assert len(plan[1]) == 1 and fake_redis.events("r2")[-1] == {"type": "error", "content": worker.TOO_LONG_MESSAGE}
    assert fake_db.rows("deep_agent_conversations")[0]["status"] == "failed"


# -- a worker shutdown ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("step", ["agent", "boss"])
async def test_a_first_run_cut_off_by_a_shutdown_repeats_nothing(run, rows, fake_db, fake_redis, events, step):
    run.plan, run.before[step] = [SEND], Gate()
    task = asyncio.create_task(job())
    await reached(run.before[step])
    await shut_down(task)
    assert KEY not in fake_redis.redis.store
    assert not {"terminated", "error"} & set(events()), "the app was told before the retry decided"
    run.before.clear()
    assert await job(job_try=2) == {"status": "restarted"}
    assert run.texts == ["go"] and run.ran == [] and rows() == []
    assert fake_redis.events("r1")[-1] == {"type": "error", "message": worker.RESTARTED_MESSAGE}
    last = fake_db.rows("logger_activity")[-1]
    assert (last["event_type"], last["thread_id"]) == ("workflow_error", "t-1")


async def test_a_new_conversation_cut_off_by_a_shutdown_is_recorded_on_its_thread(run, fake_db, fake_redis):
    run.before["agent"] = Gate()
    start = worker.run_user_workflow({"job_try": 1}, "r1", "wf-1", "go")
    task = asyncio.create_task(start)
    await reached(run.before["agent"])
    await shut_down(task)
    await worker.run_user_workflow({"job_try": 2}, "r1", "wf-1", "go")
    assert run.texts == ["go"]
    told = fake_redis.events("r1")[0]["thread_id"]
    assert fake_db.rows("logger_activity")[-1]["thread_id"] == told


async def test_a_first_run_that_had_not_begun_still_runs(run, rows, events, monkeypatch):
    run.plan, gate = [SEND], slow(monkeypatch, workflow_executor, "retrieve_soul_context")
    task = asyncio.create_task(job())
    await reached(gate)
    await shut_down(task)
    assert run.texts == []
    assert (await job(job_try=2))["status"] == "interrupted"
    assert run.texts == ["go"] and len(rows()) == 1 and events()[-1] == "interrupt"


async def test_a_shutdown_while_the_run_asks_keeps_the_question(run, rows, events, monkeypatch):
    run.plan, gate = [SEND], slow(monkeypatch, approval_manager, "create_approval")
    task = asyncio.create_task(job())
    await reached(gate)
    task.cancel()
    await asyncio.sleep(0.02)
    gate.go.set()
    with pytest.raises(asyncio.CancelledError):
        await ended(task)
    assert (await job(job_try=2))["status"] == "already_finished"
    assert [r["status"] for r in rows()] == ["pending"] and run.texts == ["go"]
    assert events()[-1] == "interrupt" and "error" not in events()


@pytest.mark.parametrize("where", ["after the mark", "as the graph loads"])
async def test_a_shutdown_before_an_approved_answer_is_taken_asks_again(run, rows, work, slack, slack_channel, monkeypatch, where):
    """The approval says the run began, so neither the sweep nor the retry may use its answer."""
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    real, gates = approval_resume.mark_started, []

    async def mark(approval_id):
        await real(approval_id)
        if where == "after the mark" and not gates:
            gates.append(Gate())
            await gates[0]()
        elif not gates:
            gates.append(slow(monkeypatch, run.compiled.checkpointer, "aget_tuple"))

    monkeypatch.setattr(approval_resume, "mark_started", mark)
    task = asyncio.create_task(work())
    while not gates:
        await asyncio.sleep(0)
    await reached(gates[0])
    await shut_down(task)
    assert (await work(job_try=2, again=True))[0]["status"] in ("restarted", "already_finished")
    assert [r["status"] for r in rows()] == ["approved", "pending"] and run.ran == []
    await slack.click(slack_channel, f"{rows()[1]['id']}|approved")
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_shutdown_without_a_database_is_still_a_shutdown(run, rows, work, slack, slack_channel, monkeypatch):
    """Another error in its place would tell arq that the job is done."""
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    run.before["act"] = Gate()
    task = asyncio.create_task(work())
    await reached(run.before["act"])

    async def down(*args):
        raise ConnectionError("purple elephant")

    with monkeypatch.context() as m:
        m.setattr(approval_dal, "list_for_thread", down)
        await shut_down(task)
    assert [r["status"] for r in rows()] == ["approved"]
    await work(job_try=2, again=True)
    assert [r["status"] for r in rows()] == ["approved", "pending"] and run.ran == []


@pytest.mark.parametrize("way", ["shutdown", "stop"])
async def test_an_approved_action_that_was_cut_off_is_asked_for_again(run, rows, work, slack, slack_channel, events, way):
    """LangGraph stores the answer with the step's result, so this step has neither. Nothing repeats by itself."""
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    run.before["act"] = Gate()
    task, run_id = asyncio.create_task(work()), approval_resume.run_id_of(rows()[0])
    await reached(run.before["act"])
    if way == "stop":
        await request_cancellation(run_id)
        assert (await ended(task))[0]["status"] == "interrupted"
    else:
        await shut_down(task)
        assert await work(job_try=2, again=True) == [{"status": "already_finished"}]
    assert [r["status"] for r in rows()] == ["approved", "pending"] and run.ran == []
    assert events(run_id)[-1] == "interrupt"  # the app shows that it waits for the reviewer again
    run.before.clear()
    await slack.click(slack_channel, f"{rows()[1]['id']}|approved")
    await work()
    assert run.ran == ["guard_approved:send_mail"]


async def test_a_repeated_step_that_is_cut_off_asks_nothing(run, rows, work, slack, slack_channel, events):
    """After a failure the answer is stored, so its question is answered and must not come back."""
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    run.fail_once = True
    await work()
    run.before["act"] = Gate()
    task = asyncio.create_task(job(text="again"))
    await reached(run.before["act"])
    await request_cancellation("r1")
    assert (await ended(task))["status"] == "terminated"
    assert events()[-1] == "terminated" and [r["status"] for r in rows()] == ["approved"]


async def test_a_shutdown_after_an_approved_action_repeats_nothing(run, rows, work, slack, slack_channel):
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    run.before["agent"] = Gate()  # the step after the action
    task = asyncio.create_task(work())
    await reached(run.before["agent"])
    await shut_down(task)
    assert await work(job_try=2, again=True) == [{"status": "restarted"}]
    assert [r["status"] for r in rows()] == ["approved"] and run.ran == ["guard_approved:send_mail"]


async def test_a_run_that_takes_too_long_says_so_and_loses_no_answer(run, rows, work, slack, slack_channel, fake_redis, monkeypatch):
    """arq ends such a job without a retry, so our own limit must come first."""
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.1, raising=False)
    await run.start(SEND)
    await slack.click(slack_channel, f"{rows()[0]['id']}|approved")
    gate = slow(monkeypatch, approval_resume, "mark_started")
    assert (await ended(asyncio.create_task(work())))[0]["status"] == "error"
    assert gate.reached.is_set()
    run_id = approval_resume.run_id_of(rows()[0])
    assert fake_redis.events(run_id)[-1] == {"type": "error", "message": worker.TOO_LONG_MESSAGE}
    assert [r["status"] for r in rows()] == ["approved", "pending"]


def test_our_limits_end_a_job_before_arq_does():
    limits = {f.name: f.timeout_s for f in worker.WorkerSettings.functions if hasattr(f, "name")}
    assert worker._RUN_LIMIT < limits["run_user_workflow"] and worker._RUN_LIMIT < limits["run_user_resume"]
    assert worker._DEEP_AGENT_LIMIT < limits["run_deep_agent_execute"]
    assert worker._DEEP_AGENT_LIMIT < limits["run_deep_agent_resume"]


# -- between the question and its approval -------------------------------------------------------------------------------------

@pytest.mark.parametrize("where,name", [(workflow_executor, "_check_interrupt"), (approval_manager, "create_approval")])
@pytest.mark.parametrize("send", [type_stream, type_execute, type_job])
async def test_a_run_cut_off_while_it_asks_still_gets_its_approval(run, rows, fake_redis, slack_api, monkeypatch, where, name, send):
    run.plan, gate = [SEND], slow(monkeypatch, where, name)
    task = asyncio.create_task(send("go"))
    await reached(gate)
    task.cancel()
    await asyncio.sleep(0.02)
    assert rows() or KEY in fake_redis.redis.store, "the thread was free before the approval was stored"
    gate.go.set()
    await asyncio.wait({task}, timeout=2)
    assert [r["status"] for r in rows()] == ["pending"] and len(slack_api.posts) == 1
    assert KEY not in fake_redis.redis.store


async def test_a_reader_that_leaves_at_the_last_step_still_leaves_an_approval(run, rows):
    """The question is stored before the reader has the event that comes with it."""
    run.plan = [SEND]
    stream = workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1")
    async for event in stream:
        if event.startswith("data: ") and json.loads(event[6:]).get("node") == "__interrupt__":
            break
    await stream.aclose()
    assert (await run.state()).interrupts and [r["status"] for r in rows()] == ["pending"]


async def test_a_trigger_run_stores_the_approval_before_it_lets_go(run, rows, fake_redis, monkeypatch):
    run.plan, held, real = [SEND], [], approval_manager.create_approval

    async def create(**kwargs):
        held.append(f"thread_run:{kwargs['thread_id']}" in fake_redis.redis.store)
        return await real(**kwargs)

    monkeypatch.setattr(approval_manager, "create_approval", create)
    out = await workflow_executor.execute_from_trigger("wf-1", "slack", {"text": "go"})
    assert out["interrupted"] and held == [True] and len(rows()) == 1
    assert thread_lock._held == {}


@pytest.mark.parametrize("send", [type_execute, type_stream, type_job])
async def test_the_gate_repairs_a_question_without_an_approval(run, rows, slack_api, client, send):
    run.plan = [SEND]
    user = "7a5b0f0e-3c53-4c8e-9a59-0d6b6f1f0c11"
    await workflow_executor.execute_workflow("wf-1", "please send it", thread_id="t-1", requester_user_id=user)
    [first], posts = [dict(r) for r in rows()], len(slack_api.posts)
    rows().clear()  # the process was killed just before it stored this
    before = await run.snapshot()
    for _ in range(2):
        try:
            await send("approved")
        except ReviewerRequiredError:
            pass
    assert run.ran == [] and await run.snapshot() == before
    [again] = rows()
    same = ("workflow_id", "workflow_name", "thread_id", "status", "title", "description", "interrupt_data", "requested_by")
    assert {k: again[k] for k in same} == {k: first[k] for k in same}
    assert again["metadata"]["original_input"]["query"] == "please send it"
    assert len(slack_api.posts) == posts + 1


async def test_the_routes_repair_it_too(run, rows, client, fake_redis):
    await run.start(SEND)
    rows().clear()
    r = await client.post("/runs/start", json={"workflow_id": "wf-1", "message": "hi", "thread_id": "t-1"})
    assert r.status_code == 409 and [x["status"] for x in rows()] == ["pending"]
    assert KEY not in fake_redis.redis.store


@pytest.mark.parametrize("progress,count", [
    ({}, 1), ({"resume_queued_at": "x"}, 1),  # the sweep still brings this answer to the run
    ({"resume_queued_at": "x", "resume_started_at": "x"}, 2), ({"resume_given_up_at": "x"}, 2),
])
async def test_an_answer_on_its_way_is_not_asked_for_again(run, rows, progress, count):
    await run.start(SEND)
    rows()[0].update(status="approved", metadata={**rows()[0]["metadata"], **progress})
    with pytest.raises(ReviewerRequiredError):
        await type_execute("hello")
    assert len(rows()) == count and rows()[-1]["status"] == ("pending" if count == 2 else "approved")


async def test_an_approval_from_before_pauses_were_recorded_is_asked_again(run, rows):
    await run.start(SEND)
    pause = rows()[0]["interrupt_data"].pop("interrupt_id")
    rows()[0].update(status="approved", metadata={"resume_started_at": "x"})
    with pytest.raises(ReviewerRequiredError):
        await type_execute("hello")
    assert [r["status"] for r in rows()] == ["approved", "pending"]
    assert rows()[1]["interrupt_data"]["interrupt_id"] == pause


async def test_a_thread_at_work_is_not_repaired_from_outside(run, rows, fake_redis):
    """Its own run is about to store the approval, or to use the answer."""
    await run.start(SEND)
    rows().clear()
    async with thread_lock.hold("t-1"):
        with pytest.raises(ReviewerRequiredError):
            await type_execute("hello")
    assert rows() == []


async def test_the_agent_stream_passes_a_cancel_on(plan):
    gate, _ = plan
    task = asyncio.create_task(collect(agent_tester.run_standalone_agent_stream("a-1", "go", "t-1")))
    await reached(gate)
    await shut_down(task)
