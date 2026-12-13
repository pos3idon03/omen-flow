"""A run and a conversation belong to the person who started them. Nobody else but an administrator finds them."""

import asyncio
import json
import uuid

import pytest

from app.features.approvals import approval_manager
from app.features.auth import ownership
from app.features.observability import activity_manager
from app.features.queue import worker
from app.features.workflow import (
    agent_tester, chat_router, pause_gate, run_event_stream, stop, workflow_executor,
)
from app.routes import agents, deep_agent

WF = "00000000-0000-0000-0000-0000000000f1"
AGENT = "00000000-0000-0000-0000-0000000000a1"
CONV = "00000000-0000-0000-0000-0000000000c1"
PLAN = {"steps": [{"step_number": 1, "agent_id": AGENT, "agent_name": "A", "description": "d", "expected_input": "i"}]}
ON_PLAN = {"plan": PLAN, "conversation_id": CONV, "original_intent": "go"}
RESUME_PLAN = {**ON_PLAN, "resume_from_step": 1, "user_answer": "blue"}

START = [
    (f"/workflows/{WF}/execute", {"message": "hi"}),
    (f"/workflows/{WF}/execute/stream", {"message": "hi"}),
    ("/runs/start", {"workflow_id": WF, "message": "hi"}),
    (f"/agents/{AGENT}/chat/stream", {"message": "hi"}),
    ("/chat/route", {"message": "hi"}),
    ("/chat/route/stream", {"message": "hi"}),
]
USE = [
    ("POST", "/threads/{}/resume", {"workflow_id": WF, "input": "blue"}),
    ("POST", "/threads/{}/resume/stream", {"workflow_id": WF, "input": "blue"}),
    ("POST", "/threads/{}/terminate", None),
    ("GET", "/threads/{}/history", None),
    ("POST", "/chat/threads/{}/resume/stream", {"workflow_id": WF, "input": "blue"}),
    ("POST", "/runs/resume", {"workflow_id": WF, "input": "blue", "thread_id": "{}"}),
    ("POST", f"/agents/{AGENT}/chat/{{}}/resume", {"decision": "approved"}),
    ("GET", f"/agents/{AGENT}/chat/{{}}/history", None),
    ("DELETE", f"/agents/{AGENT}/chat/{{}}", None),
    ("GET", "/evaluations/{}", None),
]
PLANS = [
    ("POST", "/deep-agent/execute/stream", ON_PLAN),
    ("POST", "/deep-agent/execute/resume/stream", RESUME_PLAN),
    ("POST", "/deep-agent/runs/start", ON_PLAN),
    ("POST", "/deep-agent/runs/resume", RESUME_PLAN),
    ("POST", "/deep-agent/plan/stream", {"intent": "go", "conversation_id": CONV}),
    ("GET", f"/deep-agent/conversations/{CONV}", None),
    ("PATCH", f"/deep-agent/conversations/{CONV}", {"title": "new"}),
    ("POST", f"/deep-agent/conversations/{CONV}/messages", {"role": "user", "content": "x"}),
    ("DELETE", f"/deep-agent/conversations/{CONV}", None),
    ("POST", f"/threads/deep-agent-exec-{CONV}/terminate", None),
]
NOT_THEIRS = {"detail": "Conversation not found", "code": "conversation_not_found"}
RUN_ROUTES = ["/runs/{}", "/deep-agent/runs/{}"]


@pytest.fixture
def began(fake_db, fake_redis, monkeypatch):
    """The names and arguments of what the routes started. Nothing of it runs."""
    started: list[tuple[str, dict]] = []
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "Mailer", "config": {}})

    def answers(name, owner, result=None):
        async def call(*args, **kwargs):
            started.append((name, kwargs))
            return result or {
                "thread_id": kwargs["thread_id"], "workflow_id": WF, "response": "ok", "node_outputs": [],
                "steps_executed": 1,
            }

        monkeypatch.setattr(owner, name, call)

    def streams(name, owner):
        async def call(**kwargs):
            started.append((name, kwargs))
            yield "data: {}\n\n"

        monkeypatch.setattr(owner, name, call)

    for name in ("execute_workflow", "resume_workflow"):
        answers(name, workflow_executor)
    answers("route_and_execute", chat_router)
    for name in ("execute_workflow_stream", "resume_workflow_stream"):
        streams(name, workflow_executor)
    for name in ("route_and_execute_stream", "resume_and_stream"):
        streams(name, chat_router)
    for name in ("run_standalone_agent_stream", "resume_standalone_agent_stream"):
        streams(name, agents)
    for name in ("stream_plan", "stream_execute", "stream_resume_execute"):
        streams(name, deep_agent)

    for name in ("stop_thread", "stop_run", "stop_plan"):
        async def stopped(id, name=name):
            started.append((name, {"id": id}))
            return stop.Outcome.ENDED

        monkeypatch.setattr(stop, name, stopped)

    async def no_question(*args, **kwargs):
        return None

    monkeypatch.setattr(pause_gate, "ensure_question", no_question)
    return started


def fill(path: str, body: dict | None, thread: str) -> tuple[str, dict | None]:
    return path.format(thread), body and {k: thread if v == "{}" else v for k, v in body.items()}


def own(fake_db, thread: str, user: str | None) -> None:
    fake_db.seed("conversation_owners", {"thread_id": thread, "user_id": user})


def owners(fake_db) -> dict:
    return {r["thread_id"]: r["user_id"] for r in fake_db.rows("conversation_owners")}


# ---------------------------------------------------------------------------
# Beginning a conversation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path,body", START)
async def test_a_conversation_belongs_to_who_starts_it(client, fake_db, fake_redis, began, as_role, path, body):
    as_role("Builder", "ann")
    assert (await client.post(path, json=body)).status_code == 200
    [(thread, owner)] = owners(fake_db).items()
    assert owner == "ann"
    used = [k["thread_id"] for _, k in began] or [j.args[3] for j in fake_redis.jobs]
    assert used == [thread]


@pytest.mark.parametrize("path,body", START)
async def test_a_thread_that_the_client_names_is_claimed_and_kept(client, fake_db, began, as_role, path, body):
    as_role("Builder", "ann")
    body = {**body, "thread_id": "t-1"}
    for _ in range(2):
        assert (await client.post(path, json=body)).status_code == 200
    assert owners(fake_db) == {"t-1": "ann"}


@pytest.mark.parametrize("path,body", START)
@pytest.mark.parametrize("owner", ["ann", None])
async def test_nothing_starts_on_the_thread_of_somebody_else(
    client, fake_db, fake_redis, began, as_role, path, body, owner,
):
    own(fake_db, "t-1", owner)
    as_role("Builder", "bob")
    response = await client.post(path, json={**body, "thread_id": "t-1"})
    assert response.status_code == 404 and response.json() == NOT_THEIRS
    assert began == [] and fake_redis.jobs == []
    assert owners(fake_db) == {"t-1": owner}


async def test_two_people_never_both_get_a_thread(fake_db, fake_redis, monkeypatch):
    """Both find it free. The table lets only the first one write."""
    from app.features.auth.context import AuthContext

    owner_of, both_looked = ownership.owner_of, asyncio.Barrier(2)

    async def slow(thread_id):
        found = await owner_of(thread_id)
        if found is None:
            await both_looked.wait()
        return found

    async def claim(user):
        try:
            return await ownership.claim("t-1", AuthContext(unrestricted=False, user_id=user, platform_role="Builder"))
        except ownership.ConversationNotFoundError:
            return None

    monkeypatch.setattr(ownership, "owner_of", slow)
    assert await asyncio.gather(claim("ann"), claim("bob")) in (["ann", None], [None, "bob"])


async def test_an_admin_who_writes_in_a_conversation_does_not_take_it(client, fake_db, began, as_role):
    own(fake_db, "t-1", "ann")
    as_role("Admin", "boss")
    path, body = START[0]
    assert (await client.post(path, json={**body, "thread_id": "t-1"})).status_code == 200
    assert owners(fake_db) == {"t-1": "ann"}


@pytest.mark.parametrize("thread", ["documents-t-1", "plan-run-r1", "plan-pause-x", f"deep-agent-exec-{CONV}"])
async def test_records_of_the_app_are_no_conversations(client, fake_db, began, as_role, thread):
    as_role("Builder", "bob")
    response = await client.post(f"/workflows/{WF}/execute", json={"message": "hi", "thread_id": thread})
    assert response.status_code == 404 and began == []


# ---------------------------------------------------------------------------
# Using one
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,path,body", USE)
async def test_others_get_the_answer_for_an_id_that_does_not_exist(
    client, fake_db, fake_redis, began, as_role, method, path, body,
):
    own(fake_db, "theirs", "ann")
    own(fake_db, "nobodys", None)
    fake_db.seed("agent_chat_history", {"agent_id": AGENT, "thread_id": "theirs", "role": "user", "content": "secret"})
    fake_db.seed("evaluations", {"thread_id": "theirs", "status": "completed", "overall_score": 1})
    as_role("Builder", "bob")
    seen = []
    for thread in ("theirs", "nobodys", "not-there"):
        url, sent = fill(path, body, thread)
        response = await client.request(method, url, json=sent)
        seen.append((response.status_code, response.json()))
    assert seen[0][0] == 404 and seen[0] == seen[1] == seen[2]
    assert began == [] and fake_redis.jobs == []
    assert len(fake_db.rows("agent_chat_history")) == 1


@pytest.mark.parametrize("method,path,body", USE[:-1])
@pytest.mark.parametrize("role,user", [("Builder", "ann"), ("Admin", "boss"), ("SuperAdmin", "boss")])
async def test_the_owner_and_administrators_may(client, fake_db, began, as_role, method, path, body, role, user):
    own(fake_db, "t-1", "ann")
    as_role(role, user)
    url, sent = fill(path, body, "t-1")
    assert (await client.request(method, url, json=sent)).status_code in (200, 204)


async def test_the_list_of_an_agents_chats_has_only_the_own_ones(client, fake_db, began, as_role):
    own(fake_db, "t-ann", "ann")
    own(fake_db, "t-bob", "bob")
    for thread in ("t-ann", "t-bob", "t-old"):
        fake_db.seed("agent_chat_history", {"agent_id": AGENT, "thread_id": thread, "role": "user", "content": "x"})

    async def listed():
        threads = (await client.get(f"/agents/{AGENT}/chat/threads")).json()["threads"]
        return sorted(t["thread_id"] for t in threads)

    as_role("Viewer", "ann")
    assert await listed() == ["t-ann"]
    as_role("Admin", "boss")
    assert await listed() == ["t-ann", "t-bob", "t-old"]


# ---------------------------------------------------------------------------
# Conversations from before owners were stored
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state,history,owner", [
    ({"requester_user_id": "ann"}, False, "ann"), ({"requester_user_id": ""}, False, None), ({}, True, None),
])
async def test_an_older_conversation_belongs_to_who_its_run_acts_for(
    client, fake_db, began, as_role, monkeypatch, state, history, owner,
):
    async def state_of(thread_id):
        return state if thread_id == "t-old" else {}

    monkeypatch.setattr(pause_gate, "state_of", state_of)
    if history:
        fake_db.seed("agent_chat_history", {"agent_id": AGENT, "thread_id": "t-old", "role": "user", "content": "x"})
    as_role("Builder", "bob")
    assert (await client.post(START[0][0], json={"message": "hi", "thread_id": "t-old"})).status_code == 404
    as_role("Builder", "ann")
    expected = 200 if owner == "ann" else 404
    assert (await client.post("/threads/t-old/terminate")).status_code == expected
    assert owners(fake_db) == {"t-old": owner}


async def test_nothing_is_given_away_while_the_store_is_down(client, fake_db, began, as_role, monkeypatch):
    async def down():
        return True

    monkeypatch.setattr(ownership, "is_store_down", down)
    as_role("Builder", "bob")
    response = await client.post(f"/workflows/{WF}/execute", json={"message": "hi", "thread_id": "t-old"})
    assert response.status_code == 503 and began == [] and owners(fake_db) == {}


# ---------------------------------------------------------------------------
# Plans
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,path,body", PLANS)
async def test_others_do_not_find_a_plan(client, fake_db, fake_redis, began, as_role, method, path, body):
    as_role("Builder", "bob")
    missing = await client.request(method, path, json=body)
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann", "title": "old"})
    theirs = await client.request(method, path, json=body)
    assert missing.status_code == theirs.status_code == 404
    assert missing.json() == theirs.json() == NOT_THEIRS
    assert began == [] and fake_redis.jobs == [] and fake_db.rows("deep_agent_messages") == []
    assert [c["title"] for c in fake_db.rows("deep_agent_conversations")] == ["old"]


@pytest.mark.parametrize("method,path,body", PLANS)
@pytest.mark.parametrize("role,user", [("Builder", "ann"), ("Admin", "boss")])
async def test_the_owner_and_administrators_use_a_plan(
    client, fake_db, fake_redis, began, as_role, method, path, body, role, user,
):
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann", "title": "old"})
    as_role(role, user)
    assert (await client.request(method, path, json=body)).status_code in (200, 201, 204)
    acts_for = [k["user_id"] for _, k in began if "user_id" in k] + [j.args[3] for j in fake_redis.jobs]
    if path.startswith("/deep-agent/plan"):
        assert acts_for == [user]  # the agents that may be planned with are those of who asks
    else:
        assert set(acts_for) <= {"ann"}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


@pytest.fixture
async def run_of_ann(client, fake_db, fake_redis, began, as_role):
    as_role("Builder", "ann")
    run_id = (await client.post("/runs/start", json={"workflow_id": WF, "message": "hi"})).json()["run_id"]
    await run_event_stream.publish_event(run_id, {"type": "done", "response": "secret"})
    return run_id


@pytest.fixture
def events(monkeypatch):
    """Redis' blocking read, which the fake does not have: what is there, then one idle cycle."""

    async def subscribe(run_id, last_event_id="0", **_):
        from app.features.queue.redis_pool import redis_manager

        yield "", {"type": run_event_stream.KEEPALIVE_EVENT_TYPE}
        for entry_id, fields in redis_manager.redis.streams.get(f"run:{run_id}", []):
            yield entry_id, json.loads(fields["data"])

    monkeypatch.setattr(run_event_stream, "subscribe_events", subscribe)


@pytest.mark.parametrize("base", RUN_ROUTES)
async def test_others_do_not_find_a_run(client, began, as_role, run_of_ann, events, base):
    as_role("Builder", "bob")
    for method, what in (("GET", "events"), ("GET", "status"), ("POST", "terminate")):
        response = await client.request(method, f"{base.format(run_of_ann)}/{what}")
        assert response.status_code == 404 and response.json() == {"detail": "Run not found", "code": "run_not_found"}, what
    assert [name for name, _ in began if name.startswith("stop")] == []


@pytest.mark.parametrize("base", RUN_ROUTES)
@pytest.mark.parametrize("role,user", [("Builder", "ann"), ("Admin", "boss")])
async def test_the_owner_and_administrators_follow_a_run(client, as_role, run_of_ann, events, base, role, user):
    as_role(role, user)
    assert (await client.get(f"{base.format(run_of_ann)}/status")).json()["status"] == "done"
    assert "secret" in (await client.get(f"{base.format(run_of_ann)}/events")).text
    assert (await client.post(f"{base.format(run_of_ann)}/terminate")).json()["outcome"] == "over"


@pytest.mark.parametrize("base", RUN_ROUTES)
async def test_a_run_without_an_owner_record_looks_expired(client, fake_redis, began, as_role, events, base):
    """Whoever asks: its stream may still be there, and nobody can tell whose it is."""
    await run_event_stream.publish_event("r-old", {"type": "done", "response": "secret"})
    as_role("Builder", "bob")
    assert (await client.get(f"{base.format('r-old')}/status")).json()["status"] == "pending"
    response = await client.get(f"{base.format('r-old')}/events")
    assert response.status_code == 200 and "secret" not in response.text
    assert (await client.post(f"{base.format('r-old')}/terminate")).status_code == 404


async def test_the_stop_of_a_run_without_a_record_asks_its_conversation(client, fake_db, fake_redis, began, as_role):
    own(fake_db, "t-1", "ann")
    await run_event_stream.mark_begun("r-old", "t-1")
    as_role("Builder", "bob")
    assert (await client.post("/runs/r-old/terminate")).status_code == 404
    as_role("Builder", "ann")
    assert (await client.post("/runs/r-old/terminate")).json()["outcome"] == "ended"


def test_the_owner_of_a_run_is_kept_as_long_as_anything_about_it():
    assert run_event_stream.RUN_OWNER_TTL_SECONDS >= max(
        run_event_stream.BEGUN_TTL_SECONDS, run_event_stream.PLANS_TTL_SECONDS, run_event_stream.RUN_TTL_SECONDS,
    )


async def test_a_run_that_an_admin_starts_belongs_to_the_owner_of_the_conversation(
    client, fake_db, fake_redis, began, as_role,
):
    own(fake_db, "t-1", "ann")
    as_role("Admin", "boss")
    run_id = (await client.post("/runs/start", json={
        "workflow_id": WF, "message": "hi", "thread_id": "t-1",
    })).json()["run_id"]
    as_role("Viewer", "ann")
    assert (await client.get(f"/runs/{run_id}/status")).status_code == 200


async def test_the_run_after_an_approval_belongs_to_the_owner_of_the_conversation(
    client, fake_db, fake_redis, began, as_role, events,
):
    """Its id is that of the approval, which the reviewer knows too."""
    own(fake_db, "t-1", "ann")
    approval = str(uuid.uuid4())
    fake_db.seed("approvals", {"id": approval, "thread_id": "t-1", "workflow_id": WF, "status": "pending"})
    run_id = approval.replace("-", "")
    as_role("Builder", "bob")
    assert (await client.get(f"/runs/{run_id}/status")).status_code == 404
    await run_event_stream.publish_event(run_id, {"type": "done", "response": "secret"})
    assert (await client.get(f"/runs/{run_id}/events")).status_code == 404
    as_role("Viewer", "ann")
    assert "secret" in (await client.get(f"/runs/{run_id}/events")).text


async def test_a_reviewer_may_still_answer_for_somebody_else(client, fake_db, fake_redis, as_role, monkeypatch):
    own(fake_db, "t-1", "ann")
    approval = str(uuid.uuid4())
    fake_db.seed("approvals", {"id": approval, "thread_id": "t-1", "workflow_id": WF, "status": "pending"})
    answered = []

    async def resolve(approval_id, decision, *args, **kwargs):
        answered.append((approval_id, decision))
        return {**fake_db.rows("approvals")[0], "status": decision}

    monkeypatch.setattr(approval_manager, "resolve_approval", resolve)
    as_role("Builder", "bob")
    response = await client.post(f"/approvals/{approval}/resolve", json={"decision": "approved"})
    assert response.status_code == 200 and answered == [(approval, "approved")]


# ---------------------------------------------------------------------------
# Runs that nobody started in the app
# ---------------------------------------------------------------------------


async def test_a_scheduled_run_belongs_to_nobody(fake_db, fake_redis, monkeypatch):
    async def execute(workflow_id, message, **kwargs):
        return {"status": "completed", "thread_id": kwargs["thread_id"]}

    monkeypatch.setattr(workflow_executor, "execute_workflow", execute)
    result = await worker.run_scheduled_workflow({"job_id": "j1"}, WF, "s1", "go", created_by="ann")
    assert owners(fake_db) == {result["thread_id"]: None}


@pytest.mark.parametrize("user", ["ann", None])
async def test_a_channel_run_belongs_to_the_owner_of_the_bot(fake_db, fake_redis, monkeypatch, user):
    from app.features.workflow import channel_liaison_flow

    async def execute(*args, **kwargs):
        assert owners(fake_db) == {kwargs["thread_id"]: user}  # before anything of it runs
        return {"thread_id": kwargs["thread_id"], "response": "ok", "agent_response": "ok"}

    monkeypatch.setattr(workflow_executor, "execute_from_trigger", execute)
    channel = {"id": "c1", "channel_type": "telegram", "user_id": user, "config": {}}
    await channel_liaison_flow._execute_selected(channel, "c1", "telegram", "", WF, {}, None)
    assert list(owners(fake_db).values()) == [user]


async def test_the_step_of_a_plan_belongs_to_the_owner_of_the_plan(fake_db, fake_redis, monkeypatch):
    fake_db.seed("standalone_agents", {"id": AGENT, "name": "Mailer", "config": {}})

    async def events(*args, **kwargs):
        yield "data: {}\n\n"

    monkeypatch.setattr(agent_tester, "_run_agent_stream", events)
    assert [e async for e in agent_tester.run_standalone_agent_stream(AGENT, "go", requester_user_id="ann")]
    assert list(owners(fake_db).values()) == ["ann"]


# ---------------------------------------------------------------------------
# Monitoring
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role,status", [("Viewer", 403), ("Builder", 200)])
async def test_only_builders_force_a_run_to_stop(client, fake_db, fake_redis, as_role, monkeypatch, role, status):
    async def force(thread_id):
        return {"stopped": True, "thread_id": thread_id, "in_memory_cancelled": True, "message": "", "outcome": "ended"}

    monkeypatch.setattr(activity_manager, "force_stop_run", force)
    as_role(role)
    assert (await client.post("/observability/live-runs/t-1/force-stop")).status_code == status
