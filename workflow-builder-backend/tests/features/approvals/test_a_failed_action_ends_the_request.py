"""When a step fails after its approved action, nothing goes on from there: no other question of that moment counts."""

import asyncio

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from app.features.approvals import approval_resume
from app.features.queue import worker
from app.features.scheduler import scheduler_loop
from app.features.workflow import pause_gate, reviewer_questions, workflow_executor
from app.graph.nodes.agent_node.reviewed_calls import answer_call
from app.graph.nodes.agent_node.tool_execution import build_guard_data
from app.graph.state import WorkflowState
from app.utils.errors import NoQuestionError, WorkflowExecutionError
from tests.features.approvals.agent_kit import asks, call
from tests.features.approvals.conftest import IN_SLACK
from tests.features.approvals.test_a_stopped_run_never_acts import MAIL, PARTLY, for_the_sender, starts_normally, typed
from tests.features.approvals.test_agent_approvals import chat  # noqa: F401
from tests.features.approvals.test_nobody_asked import first_pass, statuses  # noqa: F401
from tests.features.approvals.test_plans_ask import plan, three_steps  # noqa: F401
from tests.features.approvals.test_stop_and_shutdown import Gate, job, reached, shut_down
from tests.features.approvals.test_typed_text_after_a_crash import RAN, crash, send_text  # noqa: F401

TOOLS = ("send_mail", "delete_record")


@pytest.fixture
def two(run):
    """A run whose two steps ask at the same moment. Those in ``two.fails`` fail once their action has run."""
    run.fails, run.during = set(), None

    async def act(state):
        tool = state["query_parts"]["tool"]

        async def work(call):
            run.ran.append(tool)
            if run.during:
                await run.during()

        guard = build_guard_data(tool, {}, "mailer", IN_SLACK, tool)
        await answer_call({"name": tool, "args": {}, "id": tool}, guard, interrupt(guard), work)
        if tool in run.fails:
            raise RuntimeError("purple elephant")

    builder = StateGraph(WorkflowState)
    builder.add_node("act", act)
    builder.add_conditional_edges(
        START, lambda s: [Send("act", {**s, "query_parts": {"tool": t}}) for t in TOOLS], ["act"],
    )
    builder.add_edge("act", END)
    run.compiled = builder.compile(checkpointer=run.compiled.checkpointer)
    return run


async def notes_in(run) -> list[str]:
    return [m.content for m in (await run.state()).values["messages"] if PARTLY in m.content]


def asked_for(rows, tool: str) -> dict:
    return next(r for r in rows("pending") if r["interrupt_data"]["tool_name"] == tool)


async def ask_the_other(run) -> None:
    """The approval of the question that still waits, as older versions stored it."""
    [pause] = await pause_gate.open_pauses("t-1")
    await reviewer_questions.dispatch_approval(
        reviewer_questions.describe_pause(pause.id, pause.value), "t-1", "wf-1",
        requested_by=None, workflow_name="Mailer", user_message="go",
    )


# -- at once ---------------------------------------------------------------------------------------------------------------


async def test_nobody_is_asked_about_the_other_one(two, rows, answer, fake_redis, slack):
    await two.start()
    [first] = rows("pending")
    two.fails.add(first["interrupt_data"]["tool_name"])
    result, row = await answer()
    assert result["status"] == "error" and statuses(rows) == ["approved"] and len(slack.sent) == 1
    assert not (await two.state()).interrupts and len(await notes_in(two)) == 1
    last = fake_redis.events(approval_resume.run_id_of(row))[-1]
    assert last["type"] == "error" and PARTLY in last["message"] and first["interrupt_data"]["tool_name"] in last["message"]
    await scheduler_loop.repair_cycle()
    assert statuses(rows) == ["approved"] and len(two.ran) == 1


async def test_the_second_one_fails(two, rows, answer):
    """The first has ended well, so it is not repeated either."""
    await two.start()
    two.fails.add(next(t for t in TOOLS if t != rows("pending")[0]["interrupt_data"]["tool_name"]))
    assert (await answer())[0]["status"] == "interrupted"
    assert (await answer())[0]["status"] == "error"
    assert sorted(two.ran) == sorted(TOOLS) and statuses(rows) == ["approved", "approved"]
    assert not (await two.state()).interrupts


async def test_a_rejected_one_that_failed_leaves_the_other_question_open(two, rows, answer):
    """It is known that nothing has run, so both answers still count."""
    await two.start()
    two.fails.add(first := rows("pending")[0]["interrupt_data"]["tool_name"])
    assert (await answer("rejected"))[0]["status"] == "error"
    two.fails.clear()
    assert len(rows("pending")) == 1
    await answer()
    assert two.ran == [t for t in TOOLS if t != first]


# -- an answer that comes all the same --------------------------------------------------------------------------------------------


@pytest.fixture
async def other_waits(two, rows, answer, cut_off):
    """One action ran and failed, nothing was ended, and the other one has an approval that can be answered."""
    await two.start()
    two.fails.add(rows("pending")[0]["interrupt_data"]["tool_name"])
    again = cut_off()
    await answer()
    again()
    two.fails.clear()
    await ask_the_other(two)
    return rows("pending")[0]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
@pytest.mark.parametrize("where", ["page", "slack"])
async def test_the_answer_is_refused_and_says_why(two, rows, work, client, slack, slack_channel, slack_api, other_waits, where, decision):
    if where == "page":
        reply = await client.post(f"/approvals/{other_waits['id']}/resolve", json={"decision": decision})
        assert reply.status_code == 409 and PARTLY in reply.json()["detail"]
    else:
        await slack.click(slack_channel, f"{other_waits['id']}|{decision}")
        assert PARTLY in str(slack_api.responses)
    assert await work() == [] and len(two.ran) == 1 and statuses(rows) == ["approved", "superseded"]
    assert not (await two.state()).interrupts and len(await notes_in(two)) == 1


async def test_typed_text_closes_it_too(two, rows, other_waits):
    with pytest.raises(NoQuestionError, match=PARTLY):
        await workflow_executor.resume_workflow("wf-1", "t-1", "no, stop")
    assert len(two.ran) == 1 and statuses(rows) == ["approved", "superseded"]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_the_worker_refuses_it_too(two, rows, work, fake_redis, slack_api, other_waits, decision):
    """Its answer was stored while the checkpoint could not be read."""
    other_waits.update(status=decision, metadata={**other_waits["metadata"], "resolved_via": "slack"})
    await approval_resume.queue_resume(other_waits)
    assert (await work())[0]["status"] == "out_of_date" and len(two.ran) == 1
    assert statuses(rows) == ["approved", "superseded"] and not (await two.state()).interrupts
    last = fake_redis.events(approval_resume.run_id_of(other_waits))[-1]
    assert last["type"] == "error" and PARTLY in last["message"]
    assert any(PARTLY in str(post) for post in slack_api.posts + slack_api.responses)


# -- a worker that is killed --------------------------------------------------------------------------------------------------------


async def killed_at_work(two, answer) -> None:
    """The worker is shut down while the approved action runs."""
    two.during = gate = Gate()
    task = asyncio.create_task(answer())
    await reached(gate)
    await shut_down(task)
    two.during = None


async def test_killed_while_the_action_ran(two, rows, work, answer, fake_redis):
    """LangGraph has stored the answer, so the request ends."""
    await two.start()
    await killed_at_work(two, answer)
    await work(job_try=2, again=True)
    assert statuses(rows) == ["approved"] and not (await two.state()).interrupts and len(two.ran) == 1
    last = fake_redis.events(approval_resume.run_id_of(rows()[0]))[-1]
    assert last["type"] == "error" and PARTLY in last["message"]


async def test_killed_before_the_answer_was_stored(two, rows, work, answer, cut_off):
    """Then the reviewer decides about the same action again, and reads why."""
    await two.start()
    first = rows("pending")[0]["interrupt_data"]["tool_name"]
    again = cut_off()
    await killed_at_work(two, answer)
    store = two.compiled.checkpointer
    for key, writes in store.writes.items():
        store.writes[key] = {k: w for k, w in writes.items() if w[1] != "__resume__"}
    again()
    await work(job_try=2, again=True)
    [again] = rows("pending")
    assert again["interrupt_data"]["tool_name"] == first and "partly done" in again["description"]
    await answer("rejected")
    assert two.ran == [first] and rows("pending")[0]["interrupt_data"]["tool_name"] != first
    await answer()
    assert sorted(two.ran) == sorted(TOOLS)


@pytest.mark.parametrize("who", ["job", "scheduler"])
async def test_killed_after_the_step_failed(two, rows, work, answer, cut_off, who):
    await two.start()
    two.fails.add(rows("pending")[0]["interrupt_data"]["tool_name"])
    again = cut_off()
    await answer()
    again()
    await (work(job_try=2, again=True) if who == "job" else scheduler_loop.repair_cycle())
    assert statuses(rows) == ["approved"] and len(two.ran) == 1
    assert not (await two.state()).interrupts and len(await notes_in(two)) == 1


# -- who reads the note ---------------------------------------------------------------------------------------------------------------


async def test_the_chat_of_an_agent_has_the_note(chat, team, answer, fake_db, fake_redis, crash):  # noqa: F811
    team.says(asks(call("send_mail", "c1", **MAIL)))
    await chat()
    result, row = await answer()
    assert result["status"] == "error" and len(team.ran) == 1
    saved = [r["content"] for r in fake_db.rows("agent_chat_history") if PARTLY in r["content"]]
    assert len(saved) == 1 and "send_mail" in saved[0]
    assert PARTLY in fake_redis.events(approval_resume.run_id_of(row))[-1]["message"]


async def test_the_plan_says_it(plan, team, answer, crash):  # noqa: F811
    three_steps(team, "Fine.")
    await plan()
    await answer()
    assert plan.status() == "failed" and PARTLY in str(plan.events()[-1]) and await plan.go_on() == []


# -- nothing goes on by itself ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["execute", "stream", "job", "resume", "resume stream", "resume job"])
async def test_what_the_sender_approved_runs_once(run, monkeypatch, fake_redis, way):
    """Its step fails, and the run would go on from the checkpoint by itself."""
    for_the_sender(monkeypatch)
    run.plan = [("send_mail", MAIL)]
    await job()
    run.fail_late = True
    app = {"app": pause_gate.AppAnswer(await run.pause_id())}
    if way in ("execute", "resume"):
        go = getattr(workflow_executor, f"{way}_workflow")
        args = ("wf-1", "yes", "t-1") if way == "execute" else ("wf-1", "t-1", "yes")
        with pytest.raises(WorkflowExecutionError) as failed:
            await go(*args, **app)
        said = failed.value.message
    elif way in ("stream", "resume stream"):
        go = getattr(workflow_executor, "execute_workflow_stream" if way == "stream" else "resume_workflow_stream")
        args = ("wf-1", "yes", "t-1") if way == "stream" else ("wf-1", "t-1", "yes")
        said = [e async for e in go(*args, **app)][-1]
    else:
        assert (await typed("execute" if way == "job" else "resume"))["status"] == "error"
        said = fake_redis.events("r2")[-1]["message"]
    assert run.ran == RAN and PARTLY in said
    assert not (await run.state()).interrupts and len(await notes_in(run)) == 1
    run.ran.clear()
    await starts_normally(run)
    assert run.ran == []


@pytest.mark.parametrize("way", ["execute", "stream"])
async def test_a_run_without_an_approved_action_still_goes_on_by_itself(run, rows, fake_redis, way):
    run.plan, run.fail_early = [("send_mail", MAIL)], True
    await send_text(way, fake_redis, "go")
    assert statuses(rows) == ["pending"] and not run.fail_early


async def test_an_action_that_took_too_long_says_so(two, rows, answer, monkeypatch, fake_redis):
    two.during = Gate()
    await two.start()
    monkeypatch.setattr(worker, "_RUN_LIMIT", 0.2)
    result, row = await answer()
    assert result["status"] == "error" and statuses(rows) == ["approved"] and not (await two.state()).interrupts
    last = fake_redis.events(approval_resume.run_id_of(row))[-1]
    assert last["type"] == "error" and "took too long" in last["message"] and PARTLY in last["message"]
