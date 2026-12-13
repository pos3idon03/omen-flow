"""Only the approval itself continues a run that waits for a reviewer."""

import asyncio
import json
import uuid

import pytest
from langgraph.graph import END, START, StateGraph

from app.features.agents import deep_agent_orchestrator
from app.features.auth.context import AuthContext
from app.features.queue import worker
from app.features.workflow import agent_tester, pause_gate, routing_agent, workflow_executor
from app.graph.nodes import human_node
from app.graph.state import WorkflowState
from app.utils.errors import ReviewerRequiredError

WAITING = "This is waiting for a reviewer's approval. It will continue once they answer."
EVENT = {"type": "error", "message": WAITING, "code": "waiting_for_reviewer"}
SEND = ("send_mail", {"to": "a@example.com"})
DELETE = ("delete_record", {"id": "7"})


def user(monkeypatch, fake_db, role) -> None:
    """The one whose conversation it is."""
    ctx = AuthContext(unrestricted=False, user_id=str(uuid.uuid4()), platform_role=role)
    monkeypatch.setattr(AuthContext, "dev_unrestricted", classmethod(lambda cls: ctx))
    fake_db.seed("conversation_owners", {"thread_id": "t-1", "user_id": ctx.user_id})


def kept(fake_db) -> str:
    """Every row but those of the activity log and of the owners, which the first look at an older thread stores."""
    others = {k: v for k, v in fake_db.tables.items() if k not in ("logger_activity", "conversation_owners")}
    return json.dumps(others, default=str)


def events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def agent(run, fake_db, monkeypatch):
    """A standalone agent whose thread is the paused one."""
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "Mailer", "config": {}})

    async def node(config):
        return lambda state: {}

    async def compiled(node):
        return run.compiled

    monkeypatch.setattr(agent_tester, "create_agent_node", node)
    monkeypatch.setattr(agent_tester, "_compile_agent_graph", compiled)


# -- every way in ---------------------------------------------------------------------------------------------

ANSWER = {"workflow_id": "wf-1", "input": "yes"}
JSON_ROUTES = {
    "resume": ("/threads/t-1/resume", ANSWER),
    "runs/resume": ("/runs/resume", {**ANSWER, "thread_id": "t-1"}),
    "execute": ("/workflows/wf-1/execute", {"message": "yes", "thread_id": "t-1"}),
    "runs/start": ("/runs/start", {"workflow_id": "wf-1", "message": "yes", "thread_id": "t-1"}),
}
STREAM_ROUTES = {
    "resume": ("/threads/t-1/resume/stream", ANSWER),
    "chat": ("/chat/threads/t-1/resume/stream", ANSWER),
    "execute": ("/workflows/wf-1/execute/stream", {"message": "yes", "thread_id": "t-1"}),
    "agent": ("/agents/a-1/chat/stream", {"message": "yes", "thread_id": "t-1"}),
    "agent resume": ("/agents/a-1/chat/t-1/resume", {"decision": "approved"}),
}


@pytest.fixture
async def unchanged(run, fake_db, fake_redis, slack):
    """Pause the run, and check afterwards that nothing at all has changed."""
    await run.start(SEND, DELETE)
    before = await run.snapshot()
    rows = kept(fake_db)
    activity, sent = len(fake_db.rows("logger_activity")), len(slack.sent)
    yield
    assert await run.snapshot() == before and run.ran == []
    assert kept(fake_db) == rows
    assert len(fake_db.rows("logger_activity")) == activity and len(slack.sent) == sent
    assert fake_redis.jobs == []


@pytest.mark.parametrize("name", JSON_ROUTES)
@pytest.mark.parametrize("text", ["yes", "approved", "no", "please change the address"])
async def test_a_typed_answer_is_refused(unchanged, client, name, text):
    path, body = JSON_ROUTES[name]
    body = {k: text if v == "yes" else v for k, v in body.items()}
    r = await client.post(path, json=body)
    assert (r.status_code, r.json().get("detail")) == (409, WAITING)


@pytest.mark.parametrize("name", STREAM_ROUTES)
async def test_a_typed_answer_is_refused_in_a_stream(agent, unchanged, client, name):
    path, body = STREAM_ROUTES[name]
    r = await client.post(path, json=body)
    assert r.status_code == 200 and events(r)[-1] == EVENT


@pytest.mark.parametrize("role", ["Builder", "Admin", "SuperAdmin"])
async def test_no_role_may_skip_the_reviewer(unchanged, client, fake_db, monkeypatch, role):
    user(monkeypatch, fake_db, role)
    path, body = JSON_ROUTES["resume"]
    assert (await client.post(path, json=body)).status_code == 409


@pytest.mark.parametrize("job,args", [
    (worker.run_user_resume, ("r1", "wf-1", "t-1", "yes")), (worker.run_user_workflow, ("r1", "wf-1", "yes", "t-1")),
])
async def test_a_job_queued_just_before_the_pause_is_refused(unchanged, fake_redis, job, args):
    assert (await job({"job_try": 1}, *args))["status"] == "error"
    assert fake_redis.events("r1")[-1] == EVENT


@pytest.mark.parametrize("channel_type", ["slack", "telegram"])
async def test_a_bot_thread_answers_no_question_of_a_reviewer(run, fake_db, slack, slack_channel, monkeypatch, channel_type):
    """A question stored for the sender, while the run has moved on to a reviewer: the text is a new request."""
    await run.start(SEND, DELETE)
    before, approvals, sent = await run.snapshot(), json.dumps(fake_db.rows("approvals")), []

    async def send(channel, kind, text, payload, **k):
        sent.append(text)
        return True

    monkeypatch.setattr(routing_agent.channel_replier, "send_channel_message", send)
    fake_db.seed("pending_interrupts", {
        "channel_id": "chan-sl-1", "sender_key": "k", "workflow_id": "wf-1", "thread_id": "t-1", "resolved": False,
    })
    result = await routing_agent._answer_what_waits(slack_channel, "chan-sl-1", channel_type, "k", "yes", {}, {})
    assert result is None and sent == [] and fake_db.rows("pending_interrupts")[0]["resolved"] is True
    assert await run.snapshot() == before and run.ran == []
    assert json.dumps(fake_db.rows("approvals")) == approvals


# -- the checkpoint decides ----------------------------------------------------------------------------------------

async def test_a_missing_row_does_not_open_the_gate(run, fake_db, client):
    await run.start(SEND)
    fake_db.tables["approvals"].clear()
    path, body = JSON_ROUTES["resume"]
    assert (await client.post(path, json=body)).status_code == 409 and run.ran == []


async def test_naming_another_workflow_does_not_replace_the_pause(unchanged, run, monkeypatch, client):
    """A graph without the paused step sees no pause, but its run would overwrite it."""
    async def other(state):
        raise AssertionError("the other workflow ran")

    builder = StateGraph(WorkflowState)
    builder.add_node("other", other)
    builder.add_edge(START, "other")
    builder.add_edge("other", END)
    stranger = builder.compile(checkpointer=run.compiled.checkpointer)

    async def get_compiled(workflow_id):
        return stranger, {"id": workflow_id, "name": "Other", "nodes": []}

    monkeypatch.setattr(workflow_executor, "_get_or_compile", get_compiled)
    for name in ("execute", "runs/start", "resume"):
        path, body = JSON_ROUTES[name]
        assert (await client.post(path, json=body)).status_code == 409
    with pytest.raises(ReviewerRequiredError):  # also without the check at the door
        await pause_gate.typed_answer(stranger, workflow_executor._build_run_config("t-1", {}, "wf-2"), "yes")


async def test_an_unreadable_checkpoint_does_not_open_the_gate(run, monkeypatch, client, fake_redis):
    await run.start(SEND)
    before = await run.snapshot()

    async def down(*a, **k):
        raise ConnectionError("purple elephant")

    with monkeypatch.context() as m:
        m.setattr(pause_gate, "waiting_pauses", down)
        for name in ("runs/start", "runs/resume"):
            path, body = JSON_ROUTES[name]
            assert (await client.post(path, json=body)).status_code == 503
        with pytest.raises(ConnectionError):
            await workflow_executor.execute_workflow("wf-1", "yes", thread_id="t-1")
    assert await run.snapshot() == before and run.ran == [] and fake_redis.jobs == []


@pytest.mark.parametrize("stream", [False, True])
async def test_the_agent_gets_every_file_before_the_run_waits(run, monkeypatch, stream):
    """Files used to be given in groups when a node said so, and the pause of the first group dropped the others."""
    files = [{"original_name": f"{n}.txt", "file_type": "text", "extracted_text": f"text {n}"} for n in range(3)]
    node = {"node_type": "agent", "config": {"attachment_batch_size": 1}}

    async def compiled(_):
        return run.compiled, {"name": "Mailer", "nodes": [node]}

    monkeypatch.setattr(workflow_executor, "_get_or_compile", compiled)
    run.plan = [SEND]
    if stream:
        async for _ in workflow_executor.execute_workflow_stream("wf-1", "go", thread_id="t-1", attachments=files):
            pass
    else:
        await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-1", attachments=files)
    said = str((await run.state()).values["messages"])
    assert await run.pause_id() and all(f["original_name"] in said for f in files)


# -- who still gets through ---------------------------------------------------------------------------------------------

async def test_the_reviewer_still_gets_through(run, fake_db, client, work):
    await run.start(SEND)
    row = fake_db.rows("approvals")[0]
    assert (await client.post(f"/approvals/{row['id']}/resolve", json={"decision": "approved"})).status_code == 200
    await work()
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("configured,typed_works", [
    ("chat", True), ("trigger", True), ("email", True),  # "email" is not a channel we know
    ("approvals_page", False), ("slack", False), ("", False), (None, False),
])
async def test_which_settings_need_a_reviewer(run, monkeypatch, fake_db, configured, typed_works):
    node = await human_node.create_human_node({
        "node_name": "ask", "description": "Which one?", "notification_channel": configured,
    })
    builder = StateGraph(WorkflowState)
    builder.add_node("ask", node)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    run.compiled = builder.compile(checkpointer=run.compiled.checkpointer)
    out = await workflow_executor.execute_workflow("wf-1", "go", thread_id="t-5")
    assert out["interrupted"] and bool(fake_db.rows("approvals")) is not typed_works
    if typed_works:
        await workflow_executor.execute_workflow("wf-1", "the blue one", thread_id="t-5")
        run.thread_id = "t-5"
        assert (await run.state()).next == ()
    else:
        with pytest.raises(ReviewerRequiredError):
            await workflow_executor.resume_workflow("wf-1", "t-5", "the blue one")


@pytest.mark.parametrize("answers", [False, True])
@pytest.mark.parametrize("on_worker", [False, True])
async def test_a_deep_agent_never_continues_a_paused_thread(fake_db, fake_redis, monkeypatch, on_worker, answers):
    """Its steps start agents without naming a thread, so each step is a new one."""
    given = []

    async def agent(**kwargs):
        given.append(kwargs)
        yield f"data: {json.dumps({'type': 'done', 'response': 'Done.'})}\n\n"

    async def no_model():
        raise RuntimeError

    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", no_model)
    fake_db.seed("deep_agent_conversations", {"id": "conv-1", "user_id": "u", "status": "planning"})
    steps = [{"step_number": n, "agent_id": f"a-{n}", "agent_name": "Ann", "description": "go"} for n in (1, 2)]
    plan = {"plan": {"steps": steps}, "conversation_id": "conv-1", "user_id": "u", "original_intent": "go"}
    if answers:
        plan |= {"resume_from_step": 1, "user_answer": "yes"}
    do = deep_agent_orchestrator
    if on_worker:
        await (do.resume_execute_to_stream if answers else do.execute_plan_to_stream)(run_id="r1", **plan)
    else:
        _ = [e async for e in (do.stream_resume_execute if answers else do.stream_execute)(**plan)]
    assert [g["agent_id"] for g in given] == ["a-1", "a-2"] and all("thread_id" not in g for g in given)


async def test_typing_while_the_reviewer_clicks_changes_nothing(run, fake_db, slack, slack_channel, work):
    await run.start(SEND, DELETE)
    row = fake_db.rows("approvals")[0]

    async def typed():
        with pytest.raises(ReviewerRequiredError):
            await workflow_executor.resume_workflow("wf-1", "t-1", "no")

    await asyncio.gather(typed(), slack.click(slack_channel, f"{row['id']}|approved"), typed())
    await typed()  # answered, but the worker has not started yet
    await work()
    assert run.ran == ["guard_approved:send_mail"] and row["status"] == "approved"
    await typed()  # and now the next action has its own reviewer
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("value", [{}, {"notification_channel": ""}, {"notification_channel": None}, "text", None])
def test_a_pause_that_names_no_channel_waits_for_a_reviewer(value):
    """It gets an approval on the approvals page, so that is where it is answered."""
    assert pause_gate.channel_of(value) in pause_gate.REVIEWER_CHANNELS
