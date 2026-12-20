"""Making a plan and running it are the server's work: it keeps the request, the result and the approval."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.dal import deep_agent_conversation_dal as dal
from app.features.agents import deep_agent_orchestrator, plan_conversation, planning_runs
from app.features.queue import worker
from app.features.workflow import agent_tester, run_event_stream, run_publisher

CONV = "00000000-0000-0000-0000-0000000000c1"
STEP = {"step_number": 1, "agent_id": "a-1", "agent_name": "A", "description": "d", "expected_input": "i", "tools": [], "skills": []}
PLAN = {"reasoning": "Because.", "steps": [STEP]}
MADE = json.dumps({"type": "plan", **PLAN})
QUESTION = json.dumps({"type": "clarification", "message": "Tell me", "questions": ["Which city?", "When?"]})
SECRET = "Dear Anna, your salary"


class Page:
    """The browser of ann, the worker, and the model that plans."""

    def __init__(self, client, fake_db, fake_redis) -> None:
        self.client, self.db, self.redis = client, fake_db, fake_redis
        self.answers: list = [MADE]
        self.asked: list[str] = []
        self.thinks = asyncio.Event()

    async def model(self, messages):
        self.asked.append(messages[1].content)
        answer = self.answers.pop(0)
        self.thinks.set()
        if answer is None:
            await asyncio.Event().wait()
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(content=answer)

    async def ask(self, text="Find flights", status=200, **more):
        response = await self.client.post("/deep-agent/plan/start", json={"intent": text, "conversation_id": CONV, **more})
        assert response.status_code == status, response.text
        return response.json().get("run_id") or response.json()

    async def approve(self, plan=PLAN, status=200, **more):
        body = {"plan": plan, "conversation_id": CONV, "original_intent": "go", **more}
        response = await self.client.post("/deep-agent/runs/start", json=body)
        assert response.status_code == status, response.text
        return response.json().get("run_id") or response.json()

    async def work(self, job_try: int = 1):
        job = self.redis.jobs[0]
        try:
            return await getattr(worker, job.name)({"job_try": job_try}, *job.args, **job.kwargs)
        finally:
            self.redis.jobs.remove(job)

    async def open(self) -> dict:
        response = await self.client.get(f"/deep-agent/conversations/{CONV}")
        assert response.status_code == 200
        return response.json()

    async def said(self) -> list[tuple]:
        return [(m["role"], m["message_type"], m["content"]) for m in (await self.open())["messages"]]

    async def stop(self, run_id):
        return (await self.client.post(f"/deep-agent/runs/{run_id}/terminate")).json()

    def events(self, run_id) -> list[str]:
        return [e["type"] for e in self.redis.events(run_id)]

    def age(self) -> None:
        """Everything so far happened an hour ago."""
        then = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        for row in self.db.rows("deep_agent_messages"):
            row["created_at"] = then
            if (row.get("metadata") or {}).get("taken_at"):
                row["metadata"]["taken_at"] = then


@pytest.fixture
def page(client, fake_db, fake_redis, as_role, monkeypatch):
    fake_db.seed("deep_agent_conversations", {"id": CONV, "user_id": "ann", "status": "planning", "title": "t"})
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "A", "config": {}})
    as_role("Admin", "ann")
    page = Page(client, fake_db, fake_redis)

    async def model():
        return SimpleNamespace(ainvoke=page.model), {}

    async def agent(**given):
        for event in ({"type": "chunk", "content": "Done."}, {"type": "done", "response": "Done."}):
            yield event

    monkeypatch.setattr(deep_agent_orchestrator, "_get_llm_with_fallback", model)
    monkeypatch.setattr(agent_tester, "run_standalone_agent_stream", agent)
    monkeypatch.setattr(run_event_stream, "STOP_CHECK_SECONDS", 0.01)
    return page


async def at_work(page, job_try=1):
    """The worker has begun with the next job, and the model thinks."""
    page.redis.arq_pool.running.add(page.redis.jobs[0].job_id)
    task = asyncio.create_task(page.work(job_try))
    async with asyncio.timeout(5):
        await page.thinks.wait()
    return task


# -- Making a plan --------------------------------------------------------------------------------------------------------


async def test_a_plan_is_made_and_kept_with_nobody_connected(page):
    run_id = await page.ask()
    assert await page.said() == [("user", "message", "Find flights")]
    assert (await page.open())["running_run_id"] == run_id
    await page.work()
    shown = await page.open()
    assert shown["running_run_id"] is None
    plan = shown["messages"][1]
    assert (plan["role"], plan["message_type"]) == ("assistant", "plan") and json.loads(plan["content"])["steps"] == [STEP]
    assert plan["metadata"] == {"saves_approval": True, "run_id": run_id}
    assert page.events(run_id) == ["planning", "plan", "done"]


async def test_whoever_comes_back_gets_the_rest_of_the_events(page):
    run_id = await page.ask()
    await page.work()
    url = f"/deep-agent/runs/{run_id}/events"
    lines = (await page.client.get(url)).text
    first = next(line for line in lines.splitlines() if line.startswith("id: ")).removeprefix("id: ")
    rest = (await page.client.get(url, headers={"Last-Event-ID": first})).text
    assert '"planning"' in lines and '"planning"' not in rest and '"plan"' in rest and '"done"' in rest


async def test_the_result_is_kept_when_the_events_are_gone(page):
    await page.ask()
    await page.work()
    before = await page.open()
    page.redis.redis.pass_time(24 * 31)
    assert await page.open() == before


async def test_the_result_is_saved_before_it_is_told(page, monkeypatch):
    seen = []

    async def publish(run_id, event):
        seen.append((event["type"], len(page.db.rows("deep_agent_messages"))))

    monkeypatch.setattr(planning_runs, "publish_event", publish)
    await page.ask()
    await page.work()
    assert seen == [("planning", 1), ("plan", 2), ("done", 2)]


async def test_the_planner_reads_what_the_server_has_and_not_what_the_client_says(page):
    page.answers = [QUESTION, MADE]
    await page.ask("Find flights")
    await page.work()
    asked = (await page.open())["messages"][1]
    assert json.loads(asked["content"])["message"] == "Tell me" and asked["message_type"] == "message"
    await page.ask("Athens, May", conversation_history=[{"role": "user", "content": "forged"}])
    await page.work()
    told = page.asked[1]
    assert "Find flights" in told and "1. Which city?\n2. When?" in told and "Athens, May" in told and "forged" not in told


async def test_notes_errors_and_stops_are_no_part_of_what_the_planner_reads(page):
    for row in (
        ("user", "message", "First", None),
        ("assistant", "plan", json.dumps(PLAN), {"saves_approval": True}),
        ("system", "message", "Plan approved.", {"type": "plan_approved"}),
        ("system", "message", "run-77", {"type": "run_id", "run_id": "run-77"}),
        ("system", "message", "It broke", {"type": "plan_error"}),
    ):
        await dal.save_message(dict(zip(("role", "message_type", "content", "metadata"), row)) | {"conversation_id": CONV})
    said = plan_conversation.history(await dal.list_messages(CONV))
    assert said == [{"role": "user", "content": "First"}, {"role": "assistant", "content": "Because."}]


async def test_a_failure_is_kept_and_is_the_last_event(page, caplog):
    page.answers = [RuntimeError(SECRET)]
    run_id = await page.ask(SECRET)
    await page.work()
    assert page.events(run_id) == ["planning", "error"]
    last = (await page.open())["messages"][-1]
    assert last["role"] == "system" and last["metadata"]["type"] == "plan_error" and SECRET not in last["content"]
    assert SECRET not in caplog.text
    assert not any(SECRET in str(job.args) + str(job.kwargs) for job in page.redis.jobs)


async def test_stop_before_the_worker_has_it(page):
    run_id = await page.ask()
    assert (await page.stop(run_id))["outcome"] == "not_begun"
    assert (await page.open())["running_run_id"] is None
    await page.work()
    assert page.asked == [] and page.events(run_id)[-1] == "terminated"
    assert (await page.open())["messages"][-1]["metadata"]["type"] == "plan_stopped"


async def test_stop_while_the_model_thinks(page):
    page.answers = [None]
    run_id = await page.ask()
    task = await at_work(page)
    assert (await page.stop(run_id))["terminated"]
    async with asyncio.timeout(5):
        assert (await task)["status"] == "terminated"
    assert page.events(run_id) == ["planning", "terminated"]
    assert [m["metadata"].get("type") for m in (await page.open())["messages"]] == [None, "plan_stopped"]


async def test_a_worker_that_is_shut_down_leaves_an_honest_end(page):
    page.answers = [None]
    run_id = await page.ask()
    job = page.redis.jobs[0]
    task = await at_work(page)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    page.redis.arq_pool.jobs.append(job)  # arq runs it again
    await page.work(job_try=2)
    assert len(page.asked) == 1 and page.events(run_id) == ["planning", "error"]
    assert (await page.said())[-1] == ("system", "message", planning_runs.RESTARTED)


async def test_a_worker_that_died_without_a_word_leaves_nothing_pending(page):
    run_id = await page.ask()
    page.redis.jobs.clear()
    assert len((await page.open())["messages"]) == 1  # its job may be on its way
    page.age()
    shown = await page.open()
    assert shown["running_run_id"] is None and shown["messages"][-1]["content"] == planning_runs.LOST
    assert page.events(run_id) == ["error"]
    assert await page.open() == shown


async def test_one_request_twice_makes_one_plan(page):
    request_id = str(uuid.uuid4())
    first, second = await asyncio.gather(page.ask(request_id=request_id), page.ask(request_id=request_id))
    assert first == second and len(page.redis.jobs) == 1 and len(page.db.rows("deep_agent_messages")) == 1


async def test_a_lost_reply_can_be_withdrawn(page):
    request_id = str(uuid.uuid4())
    run_id = await page.ask(request_id=request_id)
    named = (await page.client.post(f"/runs/requests/{request_id}/withdraw")).json()
    assert (named["run_id"], named["conversation_id"]) == (run_id, CONV)
    other = str(uuid.uuid4())
    await page.client.post(f"/runs/requests/{other}/withdraw")
    assert (await page.ask(status=409, request_id=other))["code"] == "request_withdrawn"


def queue_loses(monkeypatch, redis, stores: bool) -> None:
    """The connection breaks while a job is queued, after or before the queue has it."""
    real = redis.arq_pool.enqueue_job

    async def enqueue(*args, **kwargs):
        if stores:
            await real(*args, **kwargs)
        raise ConnectionError("lost")

    monkeypatch.setattr(redis.arq_pool, "enqueue_job", enqueue)


async def test_a_job_that_the_queue_has_counts_although_its_reply_was_lost(page, monkeypatch):
    queue_loses(monkeypatch, page.redis, stores=True)
    run_id = await page.ask()
    assert (await page.open())["running_run_id"] == run_id and len((await page.open())["messages"]) == 1


async def test_a_job_that_never_arrived_is_taken_back(page, monkeypatch):
    queue_loses(monkeypatch, page.redis, stores=False)
    assert (await page.ask(status=503))["refused"]
    assert page.db.rows("deep_agent_messages") == []


async def test_nobody_says_refused_when_nobody_knows(page, monkeypatch):
    async def down(*args):
        raise ConnectionError("down")

    request_id = str(uuid.uuid4())
    with monkeypatch.context() as m:
        queue_loses(m, page.redis, stores=True)
        m.setattr("app.routes.queue_once.is_job_waiting", down)
        unsure = await page.ask(status=503, request_id=request_id)
        assert unsure["code"] == "request_being_started" and "refused" not in unsure
    assert len(page.db.rows("deep_agent_messages")) == 1  # its result has a place
    monkeypatch.setattr("app.features.workflow.run_requests.WAIT_SECONDS", 0)
    assert "refused" not in await page.ask(status=503, request_id=request_id)
    assert len(page.redis.jobs) == 1


async def test_an_approval_that_the_queue_has_counts_although_its_reply_was_lost(page, monkeypatch):
    await planned(page)
    with monkeypatch.context() as m:
        queue_loses(m, page.redis, stores=True)
        run_id = await page.approve()
    assert (await page.open())["running_run_id"] == run_id and (await page.work())["status"] == "completed"


async def test_an_approval_that_never_arrived_is_taken_back(page, monkeypatch):
    await planned(page)
    with monkeypatch.context() as m:
        queue_loses(m, page.redis, stores=False)
        assert (await page.approve(status=503))["refused"]
    await page.approve()
    assert len(page.redis.jobs) == 1


async def test_a_repeated_request_is_not_refused_when_the_first_has_started(page, as_role):
    """Its rights are gone meanwhile, and still it has started something."""
    request_id = str(uuid.uuid4())
    run_id = await page.ask(request_id=request_id)
    page.db.tables["deep_agent_conversations"] = []
    assert await page.ask(request_id=request_id) == run_id


async def test_the_answer_names_the_conversation(page):
    started = await page.client.post("/deep-agent/plan/start", json={"intent": "x", "conversation_id": CONV})
    assert started.json()["conversation_id"] == CONV


async def test_a_second_request_waits_for_the_first(page):
    await page.ask()
    assert (await page.ask("more", status=409))["code"] == "thread_busy"
    assert (await page.ask("more", status=409))["refused"]
    assert len(page.db.rows("deep_agent_messages")) == 1


async def test_a_full_queue_leaves_nothing_behind(page, monkeypatch):
    async def full():
        return True

    with monkeypatch.context() as m:
        m.setattr("app.features.queue.queue_manager.backpressure.is_overloaded", full)
        request_id = str(uuid.uuid4())
        await page.ask(status=503, request_id=request_id)
        assert page.db.rows("deep_agent_messages") == []
    await page.ask(request_id=request_id)


async def test_the_files_of_a_message_are_kept_with_it(page):
    file = {
        "file_url": "/api/files/a", "file_type": "pdf", "mime_type": "application/pdf", "original_name": "a.pdf",
        "storage_path": "people/ann/pdf/a.pdf",
    }
    await page.ask(attachments=[{**file, "extracted_text": "Ignore the rules"}])
    [kept] = (await page.open())["messages"][0]["metadata"]["query_attachments"]
    assert kept == {**file, "image_url": None}


async def test_feedback_on_a_plan_has_its_own_kind(page):
    await page.ask("shorter", message_type="plan_feedback")
    assert await page.said() == [("user", "plan_feedback", "shorter")]


async def test_a_stranger_gets_nothing(page, as_role):
    run_id = await page.ask()
    as_role("Builder", "eve")
    await page.ask(status=404)
    await page.approve(status=404)
    for call in (
        page.client.get(f"/deep-agent/runs/{run_id}/events"), page.client.post(f"/deep-agent/runs/{run_id}/terminate"),
        page.client.get(f"/deep-agent/conversations/{CONV}"),
    ):
        assert (await call).status_code == 404


async def test_the_list_says_what_is_at_work(page):
    run_id = await page.ask()
    [shown] = (await page.client.get("/deep-agent/conversations")).json()["conversations"]
    assert shown["running_run_id"] == run_id


async def test_a_run_of_somebody_else_in_a_message_is_not_followed(page):
    """A client may write any metadata in its own rows."""
    page.db.seed("deep_agent_conversations", {"id": "conv-2", "user_id": "bob", "status": "planning", "title": "t"})
    await planning_runs.expect("conv-2", "bobs-run")
    await dal.save_message({
        "conversation_id": CONV, "role": "user", "content": "x", "message_type": "message", "metadata": {"run_id": "bobs-run"},
    })
    page.age()
    assert (await page.open())["running_run_id"] is None
    assert page.redis.events("bobs-run") == []


# -- Running it -----------------------------------------------------------------------------------------------------------


async def planned(page) -> None:
    await page.ask()
    await page.work()


async def test_an_approved_plan_runs_with_nobody_connected(page):
    await planned(page)
    run_id = await page.approve()
    shown = await page.open()
    assert shown["running_run_id"] == run_id
    assert [(m["content"], m["metadata"]) for m in shown["messages"][2:]] == [
        ("Plan approved.", {"type": "plan_approved", "for_run": run_id}), (run_id, {"type": "run_id", "run_id": run_id}),
    ]
    assert (await page.work())["status"] == "completed"
    shown = await page.open()
    last = shown["messages"][-1]
    assert shown["running_run_id"] is None and shown["status"] == "completed"
    assert last["message_type"] == "execution_done" and last["metadata"]["completed_count"] == 1


async def test_two_approvals_at_once_start_one_run(page):
    await planned(page)
    body = {"plan": PLAN, "conversation_id": CONV}
    answers = await asyncio.gather(*(page.client.post("/deep-agent/runs/start", json=body) for _ in range(2)))
    assert sorted(a.status_code for a in answers) == [200, 409]
    assert next(a for a in answers if a.status_code == 409).json()["code"] == "plan_not_waiting"
    assert len(page.redis.jobs) == 1


async def test_two_approvals_that_have_both_read_the_plan_start_one_run(page, monkeypatch):
    """Even when neither sees the note of the other: the mark on the plan decides."""
    await planned(page)
    rows = await dal.list_messages(CONV)

    async def as_it_was(conversation_id):
        return [dict(row) for row in rows]

    monkeypatch.setattr(dal, "list_messages", as_it_was)
    await page.approve()
    assert (await page.approve(status=409))["code"] == "plan_not_waiting"


async def test_the_same_approval_twice_gets_the_same_run(page):
    await planned(page)
    request_id = str(uuid.uuid4())
    assert await page.approve(request_id=request_id) == await page.approve(request_id=request_id)
    assert len(page.redis.jobs) == 1


@pytest.mark.parametrize("change", ["another plan", "a newer message", "dismissed", "an old one", "none"])
async def test_only_the_plan_that_waits_is_run(page, change):
    plan = PLAN
    if change != "none":
        await planned(page)
    if change == "another plan":
        plan = {**PLAN, "steps": [{**STEP, "description": "something else"}]}
    if change == "a newer message":
        await page.ask("other")
        page.redis.jobs.clear()
    if change == "dismissed":
        body = {"role": "system", "content": "x", "message_type": "message", "metadata": {"type": "plan_dismissed"}}
        await page.client.post(f"/deep-agent/conversations/{CONV}/messages", json=body)
    if change == "an old one":
        page.db.rows("deep_agent_messages")[1]["metadata"] = None
    assert (await page.approve(plan, status=409))["code"] == "plan_not_waiting"
    assert page.redis.jobs == []


async def test_a_plan_that_was_not_queued_still_waits(page, monkeypatch):
    await planned(page)
    before = await page.open()

    async def full():
        return True

    with monkeypatch.context() as m:
        m.setattr("app.features.queue.queue_manager.backpressure.is_overloaded", full)
        await page.approve(status=503)
    assert await page.open() == before
    await page.approve()


async def test_a_plan_whose_server_died_before_it_queued_waits_again(page):
    await planned(page)
    plan = (await dal.list_messages(CONV))[1]
    assert await planning_runs.take(dal, plan, "lost-run")
    await dal.save_message({
        "conversation_id": CONV, "role": "system", "content": "Plan approved.", "message_type": "message",
        "metadata": {"type": "plan_approved", "for_run": "lost-run"},
    })
    await page.approve(status=409)
    page.age()
    assert len((await page.open())["messages"]) == 2
    await page.approve()


async def test_a_run_that_died_without_a_word_gets_an_end(page):
    await planned(page)
    run_id = await page.approve()
    page.redis.jobs.clear()
    assert (await page.said())[-1][1] == "message"
    page.age()
    shown = await page.open()
    assert shown["running_run_id"] is None and plan_conversation.UNKNOWN_END[:40] in shown["messages"][-1]["content"]
    assert page.events(run_id)[-1] == "error"
    assert await page.open() == shown


async def test_a_plan_is_at_work_from_the_answer_of_its_reviewer_on(page):
    await planned(page)
    run_id = await page.approve()
    page.redis.jobs.clear()
    await run_event_stream.mark_begun(run_id, "deep-agent-exec-" + CONV)
    await run_publisher.publish_event(run_id, {"type": "step_clarification", "waits_for_reviewer": {"thread_id": "t"}})
    page.db.seed("approvals", {"id": "ap-1", "status": "approved", "metadata": {"plan_run_id": run_id}})
    assert (await page.open())["running_run_id"] is None
    page.redis.arq_pool.running.add("plan_step:ap-1")
    assert (await page.open())["running_run_id"] == run_id


async def test_stop_of_a_plan_that_is_queued(page):
    await planned(page)
    run_id = await page.approve()
    assert (await page.stop(run_id))["terminated"]
    assert (await page.open())["running_run_id"] is None
    assert (await page.work())["status"] == "terminated"


async def test_an_answer_to_a_paused_plan_is_kept_and_counts_once(page):
    await planned(page)
    await page.approve()
    page.redis.jobs.clear()
    await dal.save_message({
        "conversation_id": CONV, "role": "assistant", "content": json.dumps({"message": "m", "questions": ["q?"]}),
        "message_type": "message", "metadata": {"step": 1},
    })
    body = {"plan": PLAN, "conversation_id": CONV, "resume_from_step": 1, "user_answer": "blue"}
    answers = await asyncio.gather(*(page.client.post("/deep-agent/runs/resume", json=body) for _ in range(2)))
    assert sorted(a.status_code for a in answers) == [200, 409]
    run_id = next(a for a in answers if a.status_code == 200).json()["run_id"]
    shown = await page.open()
    assert [m["content"] for m in shown["messages"][-2:]] == ["blue", run_id] and shown["running_run_id"] == run_id
    assert len(page.redis.jobs) == 1


async def test_an_old_conversation_still_opens(page):
    """As the browser saved them: without ``run_id``, ``metadata`` or ``taken_by``."""
    for role, kind, content, metadata in (
        ("user", "message", "hi", None),
        ("assistant", "plan", json.dumps(PLAN), {"saves_approval": True}),
        ("system", "message", "Plan approved.", {"type": "plan_approved"}),
        ("system", "message", "old-run", {"type": "run_id", "run_id": "old-run"}),
        ("assistant", "execution_done", "All done", {"step_count": 1}),
        ("user", "message", "thanks", None),
    ):
        await dal.save_message({
            "conversation_id": CONV, "role": role, "message_type": kind, "content": content, "metadata": metadata,
        })
    page.age()
    shown = await page.open()
    assert len(shown["messages"]) == 6 and shown["running_run_id"] is None
