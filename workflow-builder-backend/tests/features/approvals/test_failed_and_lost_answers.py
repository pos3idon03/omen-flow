"""What happens to a reviewer's answer when a step, the database or the queue fails."""

from datetime import UTC, datetime, timedelta

import pytest
from arq import Retry

from app.dal import approval_dal
from app.features.approvals import approval_formatter, approval_resume
from app.features.workflow import pause_gate, reviewer_questions, workflow_executor
from app.graph.nodes.agent_node.tool_execution import check_tool_failure_escalation
from app.graph.nodes.human_node import _extract_conversation_context
from app.utils.errors import ReviewerRequiredError
from langchain_core.messages import AIMessage, ToolMessage

SEND = ("send_mail", {"to": "a@example.com"})
DELETE = ("delete_record", {"id": "7"})


@pytest.fixture
def rows(fake_db):
    return lambda: fake_db.rows("approvals")


async def answer(slack, slack_channel, row, decision="approved") -> None:
    await slack.click(slack_channel, f"{row['id']}|{decision}")


# -- 2. was the answer kept? ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("nested", [False, True])
async def test_a_step_that_failed_before_asking_asks_again(run, rows, work, slack, slack_channel, nested):
    """The answer was never taken, so the reviewer's next answer is the one that counts."""
    if nested:
        run.nest()
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])
    run.fail_early = True
    assert (await work())[0]["status"] == "error"
    assert [r["status"] for r in rows()] == ["approved", "pending"]
    with pytest.raises(ReviewerRequiredError):
        await workflow_executor.execute_workflow("wf-1", "approved", thread_id="t-1")
    await answer(slack, slack_channel, rows()[1], "rejected")
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("way", ["execute", "resume", "stream", "job"])
async def test_a_kept_rejection_is_used_again_and_the_text_is_not(run, rows, work, slack, slack_channel, fake_redis, nested, way):
    if nested:
        run.nest()
    await run.start(SEND, DELETE)
    await answer(slack, slack_channel, rows()[0], "rejected")
    run.fail_once = True
    assert (await work())[0]["status"] == "error"
    assert [r["status"] for r in rows()] == ["rejected"] and run.ran == []

    if way == "execute":
        said = (await workflow_executor.execute_workflow("wf-1", "no, stop", thread_id="t-1"))["response"]
    elif way == "resume":
        said = (await workflow_executor.resume_workflow("wf-1", "t-1", "no, stop"))["response"]
    elif way == "stream":
        said = "".join([e async for e in workflow_executor.resume_workflow_stream("wf-1", "t-1", "no, stop")])
    else:
        from app.features.queue import worker

        await worker.run_user_resume({"job_try": 1}, "r9", "wf-1", "t-1", "no, stop")
        said = str(fake_redis.events("r9"))
    assert run.ran == ["guard_rejected:send_mail"]  # the reviewer's answer, not "no, stop"
    assert pause_gate.RETRIED_MESSAGE in said and "will continue once they answer" not in said
    assert [r["status"] for r in rows()] == ["rejected", "pending"]  # the next action has its own reviewer


async def test_the_retry_route_is_open(run, rows, work, slack, slack_channel, client, fake_redis):
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0], "rejected")
    run.fail_once = True
    await work()
    r = await client.post("/runs/resume", json={"workflow_id": "wf-1", "input": "again", "thread_id": "t-1"})
    assert r.status_code == 200
    await work()
    assert run.ran == ["guard_rejected:send_mail"]


@pytest.mark.parametrize("nested", [False, True])
async def test_an_answer_kept_by_a_killed_worker_is_not_asked_for_again(run, rows, work, slack, slack_channel, nested):
    """A killed worker stores no error, only the answer."""
    if nested:
        run.nest()
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])
    run.fail_once = True
    await work()
    store = run.compiled.checkpointer
    for key, writes in store.writes.items():
        store.writes[key] = {k: w for k, w in writes.items() if w[1] != "__error__"}
    await reviewer_questions.ask_reviewer_again(rows()[0]["id"])
    assert [r["status"] for r in rows()] == ["approved"]


async def test_a_replaced_answer_is_not_queued_again(run, rows, work, slack, slack_channel, fake_redis, monkeypatch):
    """The run could not be prepared, the reviewer was asked again, and the first job's result has expired."""
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])

    async def broken(workflow_id):
        raise RuntimeError("purple elephant")

    with monkeypatch.context() as m:
        m.setattr(workflow_executor, "_get_or_compile", broken)
        await work()
    assert [r["status"] for r in rows()] == ["approved", "pending"]
    fake_redis.jobs.clear()
    rows()[0]["resolved_at"] = ago(hours=2)
    assert await approval_resume.requeue_lost_resumes() == 0 and fake_redis.jobs == []


async def test_a_step_started_with_send_is_recognised(run, fake_db):
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, Send, interrupt

    from app.graph.state import WorkflowState

    async def ask(state):
        interrupt({"prompt": "one"})
        raise RuntimeError("purple elephant")

    builder = StateGraph(WorkflowState)
    builder.add_node("ask", ask)
    builder.add_conditional_edges(START, lambda s: [Send("ask", s)], ["ask"])
    builder.add_edge("ask", END)
    graph = builder.compile(checkpointer=run.compiled.checkpointer)
    config = {"configurable": {"thread_id": "t-7"}}
    await graph.ainvoke({"messages": []}, config)
    [pause] = (await pause_gate.waiting_pauses(graph.checkpointer, "t-7")).values()
    assert not pause.answered
    with pytest.raises(RuntimeError):
        await graph.ainvoke(Command(resume={pause.id: "yes"}), config)
    [pause] = (await pause_gate.waiting_pauses(graph.checkpointer, "t-7")).values()
    assert pause.answered


async def test_a_second_question_of_one_step_is_not_taken_for_answered(run, rows, work, client):
    """The answer to the first question is stored next to the second, which still waits."""
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    from app.graph.state import WorkflowState

    async def twice(state):
        run.ran.append(interrupt({"prompt": "one"}))
        run.ran.append(interrupt({"prompt": "two"}))
        return {}

    builder = StateGraph(WorkflowState)
    builder.add_node("twice", twice)
    builder.add_edge(START, "twice")
    builder.add_edge("twice", END)
    run.compiled = builder.compile(checkpointer=run.compiled.checkpointer)
    await run.start()
    r = await client.post(f"/approvals/{rows()[0]['id']}/resolve", json={"decision": "approved"})
    assert r.status_code == 200
    await work()
    [pause] = (await pause_gate.waiting_pauses(run.compiled.checkpointer, "t-1")).values()
    assert pause.value == {"prompt": "two"} and not pause.answered
    with pytest.raises(ReviewerRequiredError):
        await workflow_executor.execute_workflow("wf-1", "approved", thread_id="t-1")


# -- 4. the start is recorded, or nothing runs --------------------------------------------------------------------------

@pytest.mark.parametrize("broken", ["change", "get_approval"])
@pytest.mark.parametrize("job_try", [1, 2])
async def test_nothing_runs_until_the_start_is_stored(run, rows, work, slack, slack_channel, monkeypatch, broken, job_try):
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])

    async def down(*a):
        raise ConnectionError("purple elephant")

    before = await run.snapshot()
    with monkeypatch.context() as m:
        m.setattr(approval_dal, broken, down)
        with pytest.raises(Retry):
            await work(job_try=job_try)
    assert run.ran == [] and await run.snapshot() == before and len(rows()) == 1
    await work(job_try=job_try + 1, again=True)
    assert run.ran == ["guard_approved:send_mail"]


# -- 6. answers whose job was lost -------------------------------------------------------------------------------------------

def ago(**delta) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


async def test_a_queued_answer_whose_job_is_gone_is_queued_again(run, rows, work, slack, slack_channel, fake_redis, caplog):
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])
    rows()[0]["resolved_at"] = ago(minutes=5)
    assert rows()[0]["metadata"]["resume_queued_at"]
    fake_redis.jobs.clear()  # Redis was emptied
    assert await approval_resume.requeue_lost_resumes() == 1
    assert rows()[0]["id"] in caplog.text and "lost" in caplog.text.lower()
    await work()
    assert run.ran == ["guard_approved:send_mail"]


@pytest.mark.parametrize("where", ["waiting", "running", "finished", "unknown"])
async def test_a_job_that_may_still_exist_is_left_alone(run, rows, slack, slack_channel, fake_redis, monkeypatch, where):
    await run.start(SEND)
    await answer(slack, slack_channel, rows()[0])
    rows()[0]["resolved_at"] = ago(minutes=5)
    pool, job_id = fake_redis.arq_pool, fake_redis.jobs[0].job_id
    if where != "waiting":
        pool.jobs.clear()
    if where == "running":
        pool.running.add(job_id)
    if where == "finished":
        pool.results.add(job_id)
    if where == "unknown":
        async def down(*a):
            raise ConnectionError("purple elephant")

        monkeypatch.setattr(pool, "exists", down)
    jobs = len(pool.jobs)
    assert await approval_resume.requeue_lost_resumes() == 0 and len(pool.jobs) == jobs


async def test_waiting_jobs_do_not_hide_a_lost_one(run, rows, fake_db, fake_redis, monkeypatch):
    monkeypatch.setattr(approval_resume, "REQUEUE_BATCH", 2)
    await run.start(SEND)
    base = {**rows()[0], "status": "approved", "metadata": {"resume_queued_at": "x"}}
    rows().clear()
    for n in range(5):
        fake_db.seed("approvals", {**base, "id": f"a{n}", "resolved_at": ago(minutes=30 - n)})
        if n < 4:
            fake_redis.arq_pool.results.add(f"approval_resume:a{n}")
    assert await approval_resume.requeue_lost_resumes() == 1
    assert [j.job_id for j in fake_redis.jobs if j.name == "run_user_resume"] == ["approval_resume:a4"]


@pytest.mark.parametrize("metadata", [{}, {"resume_queued_at": "x"}])
async def test_an_answer_older_than_a_day_is_logged_once(run, rows, fake_redis, caplog, metadata):
    await run.start(SEND)
    rows()[0].update(status="approved", resolved_at=ago(days=2), metadata=metadata)
    assert await approval_resume.requeue_lost_resumes() == 0 and fake_redis.jobs == []
    assert rows()[0]["id"] in caplog.text
    caplog.clear()
    await approval_resume.requeue_lost_resumes()
    assert rows()[0]["id"] not in caplog.text and rows()[0]["status"] == "approved"


# -- 7. what the reviewer reads ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "passwd", "PWD", "db_pwd", "passphrase", "private_key", "privateKey", "AWS_ACCESS_KEY", "access-key", "Cookie", "set-cookie",
])
def test_more_names_are_masked(name):
    assert approval_formatter.mask_secrets({name: "s1", "key_points": "x"}) == {name: "••••", "key_points": "x"}


def agent_says(text):
    return AIMessage(content=text, additional_kwargs={"agent": "writer"})


def test_a_cut_review_text_says_so():
    whole = _extract_conversation_context({"messages": [agent_says("one"), agent_says("two")]})
    assert whole == "one\n\n---\n\ntwo"
    long = _extract_conversation_context({"messages": [agent_says("x" * 20000)]})
    assert long.endswith("(shortened)") and len(long) < 10100
    older = _extract_conversation_context({"messages": [agent_says("the first part"), agent_says("y" * 10000)]})
    assert older.startswith("… (shortened)") and older.endswith("y")


def test_a_cut_tool_error_says_so():
    def prompt(text):
        result = ToolMessage(content=text, name="t", tool_call_id="1", additional_kwargs={"is_permanent": True})
        return check_tool_failure_escalation([result], {"t": 50}, "n")["prompt"]

    assert prompt("e" * 900).endswith("(shortened)") and prompt("e" * 400).endswith("e")


# -- 3. the library is the one this was written for -------------------------------------------------------------------------------------

async def test_the_library_is_checked_at_startup(monkeypatch):
    await pause_gate.check_library()
    for name, value in (
        ("STRICT_RESUME", {"__another_name": True}),
        ("read_task_statuses", lambda writes: {}),
        ("_interrupt_id", lambda ns, n: "x"),
        ("_CHECKPOINTER", "gone"),
        ("_GIVEN", "gone"),
    ):
        with monkeypatch.context() as m:
            m.setattr(pause_gate, name, value)
            with pytest.raises(RuntimeError, match="LangGraph"):
                await pause_gate.check_library()


async def test_neither_program_starts_with_another_library(monkeypatch):
    from app import main
    from app.features.queue import worker

    async def wrong():
        raise RuntimeError("LangGraph is not the expected one")

    async def connected():
        raise AssertionError("it started anyway")

    monkeypatch.setattr(pause_gate, "check_library", wrong)
    monkeypatch.setattr(main.db_manager, "connect", connected)
    with pytest.raises(RuntimeError, match="LangGraph"):
        async with main.lifespan(main.app):
            pass
    with pytest.raises(RuntimeError, match="LangGraph"):
        await worker.startup({})


def test_the_library_versions_are_pinned():
    import pathlib

    text = (pathlib.Path(workflow_executor.__file__).parents[3] / "requirements.txt").read_text()
    assert "\nlanggraph==1.3.3" in text and "\nlanggraph-checkpoint-postgres>=3.0.0,<4" in text
