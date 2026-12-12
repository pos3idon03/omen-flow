"""A run that stopped before it asked anything: typed text must never answer the coming question."""

import ast
import asyncio
import json
import pathlib

import pytest
from langgraph.graph import END, START, StateGraph

from app.features.queue import worker
from app.features.workflow import workflow_executor
from app.features.workflow.run_event_stream import request_cancellation
from app.graph.nodes import human_node
from app.graph.state import WorkflowState

SEND = ("send_mail", {"to": "a@example.com"})
NO_QUESTION = "There is no question waiting for an answer. Send a new message to continue."
BUSY = "This conversation is still working on your last message."


class Gate:
    """Holds a step open until the test lets it go."""

    def __init__(self) -> None:
        self.reached, self.go = asyncio.Event(), asyncio.Event()

    async def __call__(self) -> None:
        self.reached.set()
        await self.go.wait()


async def reached(gate: Gate) -> None:
    async with asyncio.timeout(5):
        await gate.reached.wait()


async def collect(stream) -> list[dict]:
    return [json.loads(e[6:]) async for e in stream if e.startswith("data: ")]


async def stop_by_step_limit(run, monkeypatch) -> None:
    """The run ends at its step limit, after the agent chose the action and before the guard."""
    with monkeypatch.context() as m:
        real = workflow_executor._build_run_config
        m.setattr(workflow_executor, "_build_run_config", lambda *a: {**real(*a), "recursion_limit": 1})
        await run.start(SEND)
    state = await run.state()
    assert state.next == ("boss",) and not state.interrupts


async def stop_by_button(run, monkeypatch) -> None:
    """Stop is pressed while the step before the question is still working."""
    run.plan, run.before["boss"] = [SEND], Gate()
    stream = asyncio.create_task(collect(
        workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1"),
    ))
    await reached(run.before["boss"])
    assert (await workflow_executor.terminate_workflow("t-1"))["terminated"]
    await asyncio.gather(stream, return_exceptions=True)
    run.before.pop("boss").go.set()
    await asyncio.sleep(0.05)
    state = await run.state()
    assert state.next == ("boss",) and not state.interrupts, "the stopped step went on"


STOPS = {"step limit": stop_by_step_limit, "stop button": stop_by_button}


async def type_execute(text):
    return await workflow_executor.execute_workflow("wf-1", text, thread_id="t-1")


async def type_stream(text):
    return await collect(workflow_executor.execute_workflow_stream("wf-1", text, thread_id="t-1"))


async def type_job(text):
    return await worker.run_user_workflow({"job_try": 1}, "r1", "wf-1", text, "t-1")


@pytest.mark.parametrize("stop", STOPS)
@pytest.mark.parametrize("send", [type_execute, type_stream, type_job])
async def test_typed_text_after_a_stop_is_a_new_request(run, fake_db, monkeypatch, stop, send):
    await STOPS[stop](run, monkeypatch)
    run.texts.clear()
    await send("approved")
    assert run.ran == [] and run.texts[0] == "approved"  # not an answer, and not dropped either
    assert (await run.state()).interrupts and [a["status"] for a in fake_db.rows("approvals")] == ["pending"]


@pytest.mark.parametrize("stop", STOPS)
async def test_resume_routes_refuse_a_stopped_run(run, fake_db, fake_redis, client, monkeypatch, stop):
    await STOPS[stop](run, monkeypatch)
    before = await run.snapshot()
    body = {"workflow_id": "wf-1", "input": "approved"}
    for path, extra in (("/threads/t-1/resume", {}), ("/runs/resume", {"thread_id": "t-1"})):
        r = await client.post(path, json={**body, **extra})
        assert (r.status_code, r.json().get("detail")) == (409, NO_QUESTION)
    for path in ("/threads/t-1/resume/stream", "/chat/threads/t-1/resume/stream"):
        r = await client.post(path, json=body)
        assert [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")] == [
            {"type": "error", "message": NO_QUESTION},
        ]
    assert await run.snapshot() == before and run.ran == [] and fake_redis.jobs == []


async def test_a_finished_run_has_no_question_either(run, client):
    await run.start()
    r = await client.post("/threads/t-1/resume", json={"workflow_id": "wf-1", "input": "approved"})
    assert (r.status_code, r.json()["detail"]) == (409, NO_QUESTION)


async def test_a_run_at_its_step_limit_does_not_claim_to_ask(run, fake_db, monkeypatch):
    real = workflow_executor._build_run_config
    monkeypatch.setattr(workflow_executor, "_build_run_config", lambda *a: {**real(*a), "recursion_limit": 1})
    out = await run.start(SEND)
    assert "interrupted" not in out and "maximum complexity" in out["response"]
    assert fake_db.rows("approvals") == []


@pytest.mark.parametrize("second", [type_execute, type_stream, type_job])
async def test_a_second_request_never_answers_for_the_reviewer(run, fake_db, fake_redis, second):
    run.plan, run.before["agent"] = [SEND], Gate()
    first = asyncio.create_task(type_execute("go"))
    await reached(run.before["agent"])
    gate = run.before.pop("agent")
    try:
        out = await second("approved")
    except Exception as exc:
        out = [{"message": getattr(exc, "message", repr(exc))}]
    if second is type_job:
        out = fake_redis.events("r1")
    gate.go.set()
    await first
    assert run.ran == [] and run.texts == ["go"]
    assert isinstance(out, list) and out[-1] == {**out[-1], "message": BUSY}
    assert [a["status"] for a in fake_db.rows("approvals")] == ["pending"]


async def test_stop_while_a_human_step_writes_its_question(run, fake_db, monkeypatch):
    """The same with the real human step, as it was reported."""
    gate = Gate()
    ask = await human_node.create_human_node({
        "node_name": "ask", "description": "Send it?", "notification_channel": "approvals_page",
    })

    async def slow(state):
        if not gate.go.is_set():
            await gate()
        return await ask(state)

    async def act(state):
        run.ran.append(state["messages"][-1].content)
        return {}

    builder = StateGraph(WorkflowState)
    builder.add_node("ask", slow)
    builder.add_node("act", act)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", "act")
    builder.add_edge("act", END)
    run.compiled = builder.compile(checkpointer=run.compiled.checkpointer)
    stream = asyncio.create_task(type_stream("go"))
    await reached(gate)
    await workflow_executor.terminate_workflow("t-1")
    await asyncio.gather(stream, return_exceptions=True)
    gate.go.set()
    await asyncio.sleep(0.05)
    out = await type_execute("approved")
    assert out["interrupted"] and run.ran == []
    assert [a["status"] for a in fake_db.rows("approvals")] == ["pending"]


async def test_stop_in_the_worker_just_as_the_run_asks_keeps_the_question(run, fake_db, fake_redis):
    """The run is over at that moment: without its approval nobody could ever answer."""
    run.plan = [SEND]

    async def stop():
        await request_cancellation("r1")

    run.before["boss"] = stop
    assert (await type_job("go"))["status"] in ("interrupted", "terminated")
    waiting = bool((await run.state()).interrupts)
    assert waiting == bool(fake_db.rows("approvals"))


async def test_a_stream_that_recovers_still_asks_the_reviewer(run, fake_db):
    run.plan, run.fail_early = [SEND], True
    events = await type_stream("go")
    assert events[-1]["type"] == "interrupt" and len(fake_db.rows("approvals")) == 1


def test_no_resume_is_built_without_a_pause_id():
    """Only the gate builds resume commands, and each names its pause: ``resume={<id>: value}``."""
    app = pathlib.Path(workflow_executor.__file__).parents[2]
    users, resumes = set(), []
    for path in app.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module == "langgraph.types":
                users |= {path.name for a in node.names if a.name == "Command"}
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "Command":
                assert not node.args and all(k.arg for k in node.keywords), "a hidden argument could be a resume"
                resumes += [(path.name, k.value) for k in node.keywords if k.arg == "resume"]
    assert users == {"pause_gate.py"} and resumes
    for name, value in resumes:
        assert name == "pause_gate.py" and isinstance(value, ast.Dict)
        assert value.keys and all(isinstance(k, (ast.Name, ast.Attribute)) for k in value.keys)
